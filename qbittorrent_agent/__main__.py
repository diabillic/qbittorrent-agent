"""Entry point: python -m qbittorrent_agent [check]

Every CHECK_MINUTES: removes finished torrents (with their files) whose ratio reached MAX_RATIO or that
were added MAX_AGE_DAYS ago, and posts each removal. Once a day at REPORT_HOUR: posts every torrent with
its ratio, when it was added and when it goes. `check` prints what the rules say without removing or
sending anything.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime

from . import health
from .bus import Approvals, BusTool, Runtime, schema, serve_mcp
from .config import Config
from .findings import Finding
from .notice import ICONS, Message, Outbox, Section
from .qbit import QBit, QBitError
from .report import age, build, fate, reason, size, when
from .rules import DAY, clean, finished, judge
from .state import State

log = logging.getLogger("qbittorrent_agent")

TICK = 60
LOOP_WITHIN = 600  # a tick reads the list at most twice and removes a few torrents
AUTHOR = "qBittorrent agent"
AVATAR = ICONS.format("qbittorrent")


class Agent:
    def __init__(self, cfg: Config, state: State, outbox: Outbox, qbit: QBit, runtime: Runtime | None = None):
        self.cfg, self.state, self.outbox, self.qbit = cfg, state, outbox, qbit
        self.runtime = runtime or Runtime("qbittorrent")
        self.lock = threading.RLock()  # the loop and the bus share the state

    @property
    def run_state(self) -> dict:
        return self.state["run"]

    # --- Telling people. Messages are saved first, so a Discord outage can't lose one. ---

    def say(self, title: str, level: str, sections: list[Section]) -> None:
        self.state["pending"].setdefault("messages", []).append(
            {"title": title, "level": level,
             "sections": [{"heading": s.heading, "lines": s.lines, "note": s.note, "bullets": s.bullets} for s in sections]})
        self.state.save()

    def flush(self) -> None:
        queue = self.state["pending"].get("messages", [])
        while queue:
            m = queue[0]
            if not self.outbox.send(Message(m["title"], m["level"], [Section(**s) for s in m["sections"]], AUTHOR)):
                return
            queue.pop(0)
            self.state.save()

    def problem(self, key: str, title: str, lines: list[str]) -> None:
        """Said once, while the problem stays the same."""
        known = self.state["problems"]
        if known.get(key) != title:
            known[key] = title
            self.say(f"❌ {title}", "error", [Section("", lines, bullets=False)])

    def clear(self, key: str) -> None:
        title = self.state["problems"].pop(key, None)
        if title:
            self.say(f"✅ Resolved: {title}", "ok", [])

    def record_findings(self) -> None:
        findings = [Finding(k, v, "error") for k, v in self.state["problems"].items()]
        findings += [Finding(f"remove:{h}", w, "warning") for h, w in self.state["warned"].items()]
        self.runtime.record(findings, None)

    # --- The removal check ---

    def entry(self, t: dict, why: str, now: float) -> dict:
        return {"name": clean(t.get("name", "")), "reason": why, "ratio": round(float(t.get("ratio") or 0), 2),
                "added_on": float(t.get("added_on") or 0), "size": int(t.get("size") or 0),
                "uploaded": int(t.get("uploaded") or 0), "at": now}

    def confirm(self, torrents: list[dict]) -> None:
        """Removals sent earlier and now gone from the list are announced."""
        listed = {t.get("hash") for t in torrents}
        deleting = self.run_state.setdefault("deleting", {})
        for h, rec in list(deleting.items()):
            if h in listed:
                continue
            del deleting[h]
            self.state["removed"][h] = rec
            self.state["warned"].pop(h, None)
            added = f"{when(rec['added_on'])} ({age(rec['added_on'], rec['at'])} ago)" if rec["added_on"] else "unknown"
            self.say(f"🗑️ Removed {rec['name']}", "info", [Section("", [
                f"Reason: {reason(rec['reason'], self.cfg)}",
                f"Ratio {rec['ratio']:.2f} · uploaded {size(rec['uploaded'])}",
                f"Added {added}",
                f"Freed {size(rec['size'])}"], bullets=False)])

    def warn(self, t: dict, why: str) -> None:
        """Once per torrent; the removal is tried again every check."""
        h = t.get("hash")
        if h in self.state["warned"]:
            return
        name = clean(t.get("name", ""))
        self.state["warned"][h] = f"Couldn't remove {name}: {why}"
        self.say(f"⚠️ Couldn't remove {name}", "warning", [Section("", [
            why, f"The agent tries again every {self.cfg.check_minutes} minutes."], bullets=False)])

    def check(self, now: float) -> list[dict] | None:
        with self.lock:
            try:
                return self._check(now)
            finally:
                self.run_state["checked"] = now
                self.state.save()
                self.record_findings()
                self.flush()

    def _check(self, now: float) -> list[dict] | None:
        try:
            torrents = self.qbit.torrents()
        except QBitError as exc:
            self.problem("qbit", "Can't read qBittorrent, so nothing was removed", [str(exc)])
            return None
        self.clear("qbit")
        self.confirm(torrents)
        deleting = self.run_state.setdefault("deleting", {})
        deleting.clear()  # still listed: tried again below if still due
        due = [(t, v) for t in torrents if (v := judge(t, now, self.cfg)).action == "remove"]
        if self.cfg.remove and due:
            for t, v in due:
                try:
                    self.qbit.delete([t["hash"]])
                except QBitError as exc:
                    self.warn(t, f"qBittorrent refused the removal: {exc}")
                    continue
                deleting[t["hash"]] = self.entry(t, v.reason, now)
                log.info("Removing %s (%s)", clean(t.get("name", "")), v.reason)
            self.state.save()
            try:
                torrents = self.qbit.torrents()
            except QBitError as exc:  # confirmed at the next check
                log.warning("Can't confirm the removals yet: %s", exc)
                return torrents
            self.confirm(torrents)
            by_hash = {t.get("hash"): t for t in torrents}
            for h in deleting:
                self.warn(by_hash[h], "it's still listed in qBittorrent after the removal")
        listed = {t.get("hash") for t in torrents}
        for h in [h for h in self.state["warned"] if h not in listed]:
            del self.state["warned"][h]
        return torrents

    # --- The daily report ---

    def report(self, now: float) -> None:
        with self.lock:
            try:
                torrents = self.qbit.torrents()
            except QBitError as exc:
                log.warning("No torrent list for the report: %s", exc)
                torrents = None
            removed = list(self.state["removed"].values())
            msg = build(torrents, removed, self.cfg, now)
            self.say(msg.title, msg.level, msg.sections)
            self.state["removed"].clear()
            self.state["report"].update(at=now, title=msg.title)
            self.state.save()
            self.flush()

    # --- Scheduling ---

    def asked_to_run(self) -> bool:
        """`touch run-now` in the state folder, or the bus's agent_run_check: a check and a report now."""
        if self.runtime.wake.is_set():
            self.runtime.wake.clear()
            return True
        try:
            os.unlink(self.cfg.run_now_path)
            return True
        except OSError:
            return False

    def start(self, now: float) -> None:
        """A new deployment sends its first report at the next REPORT_HOUR."""
        local = datetime.fromtimestamp(now)
        if "ran" not in self.run_state and local.hour >= self.cfg.report_hour:
            self.run_state["ran"] = local.date().isoformat()
            self.state.save()

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.flush()
        asked = self.asked_to_run()
        if asked or now - float(self.run_state.get("checked") or 0) >= self.cfg.check_minutes * 60:
            self.check(now)
        local = datetime.fromtimestamp(now)
        today = local.date().isoformat()
        due = local.hour >= self.cfg.report_hour and self.run_state.get("ran") != today
        if asked or due:
            if due:
                self.run_state["ran"] = today
                self.state.save()
            self.report(now)

    def run(self) -> None:
        self.start(time.time())
        while True:
            health.beat("loop", LOOP_WITHIN)
            try:
                self.tick()
            except Exception:  # keep the daemon alive; the next tick may succeed
                log.exception("Tick failed")
            self.runtime.wake.wait(TICK)

    # --- Bus tools ---

    def status(self) -> dict:
        now = time.time()
        rows = []
        for t in sorted(self.qbit.torrents(), key=lambda t: float(t.get("added_on") or 0)):
            v = judge(t, now, self.cfg)
            added = float(t.get("added_on") or 0)
            rows.append({
                "name": clean(t.get("name", "")), "state": str(t.get("state", "")),
                "finished": finished(t), "progress": round(float(t.get("progress") or 0) * 100, 1),
                "ratio": round(float(t.get("ratio") or 0), 2),
                "added": datetime.fromtimestamp(added).date().isoformat() if added else None,
                "age_days": round((now - added) / DAY, 1) if added else None,
                "size": size(t.get("size")), "uploaded": size(t.get("uploaded")),
                "tags": clean(t.get("tags", "")), "fate": fate(t, v, self.cfg)})
        return {"torrents": rows,
                "settings": {"max_ratio": self.cfg.max_ratio, "max_age_days": self.cfg.max_age_days,
                             "keep_tags": self.cfg.keep_tags, "remove": self.cfg.remove,
                             "check_minutes": self.cfg.check_minutes},
                "removed_since_report": [{**r, "reason": reason(r["reason"], self.cfg), "size": size(r["size"]),
                                          "uploaded": size(r["uploaded"])}
                                         for r in self.state["removed"].values()]}

    def tools(self) -> list[BusTool]:
        # A check can remove torrents, so agent_run_check goes through the approval policy.
        return self.runtime.common_tools(check_is_destructive=True) + [
            BusTool("qbit_status", "qBittorrent: every torrent with its state, ratio, date added, age, size and "
                    "what will happen to it (removed at the ratio limit or the age limit, kept by tag), the "
                    "removal settings, and the torrents removed since the last daily report.", schema(),
                    self.status),
        ]


def show(cfg: Config, qbit: QBit) -> None:
    """Changes nothing: each torrent and what the rules say about it now."""
    now = time.time()
    for t in sorted(qbit.torrents(), key=lambda t: float(t.get("added_on") or 0)):
        v = judge(t, now, cfg)
        print(f"{clean(t.get('name', '')):<60} {t.get('state', ''):<12} ratio {float(t.get('ratio') or 0):.2f}  "
              f"{v.action:<10} {fate(t, v, cfg)}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    cfg = Config.from_env()
    qbit = QBit(cfg.qbit_url, cfg.qbit_username, cfg.qbit_password)
    if sys.argv[1:] == ["check"]:
        show(cfg, qbit)
        return
    health.reset()
    runtime = Runtime("qbittorrent", revision=_revision())
    agent = Agent(cfg, State(cfg.state_path), Outbox(cfg.notify_urls, avatar=AVATAR), qbit, runtime)
    if cfg.bus_token and cfg.bus_port:
        approvals = Approvals("qbittorrent", cfg.approval_notify_urls, mode=cfg.approval_mode)
        serve_mcp("0.0.0.0", cfg.bus_port, cfg.bus_token, agent.tools(), "qbittorrent-agent", approvals)
        health.endpoint("agent bus", f"http://127.0.0.1:{cfg.bus_port}/health")
    log.info("Starting: check every %d min, report at %02d:00, ratio %g, age %g days, remove=%s, bus=%s",
             cfg.check_minutes, cfg.report_hour, cfg.max_ratio, cfg.max_age_days, cfg.remove, bool(cfg.bus_token))
    agent.run()


def _revision() -> str:
    try:
        with open(os.path.join(os.path.dirname(__file__), "..", "REVISION"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return "dev"


if __name__ == "__main__":
    main()
