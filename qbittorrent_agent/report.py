"""How torrents are written in messages, and the daily report."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .notice import Message, Section
from .rules import Verdict, clean, finished, judge, tags

DAY = 86400


def size(n: float | int | None) -> str:
    """1024-based, the way qBittorrent shows sizes."""
    value = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(value) < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%b %d")


def age(added: float, now: float) -> str:
    return f"{max(0, int((now - added) // DAY))} d"


def ratio(x: float) -> str:
    """A ratio limit as written: 1.0, 1.5, 2.25."""
    s = f"{x:g}"
    return s if "." in s or "e" in s else s + ".0"


def reason(why: str, cfg: Any) -> str:
    if why == "ratio":
        return f"ratio reached {ratio(cfg.max_ratio)}"
    return f"{cfg.max_age_days:g} days since it was added"


def fate(t: dict, v: Verdict, cfg: Any) -> str:
    """What will happen to a torrent, in words ("" when no rule applies)."""
    if v.action == "keep":
        tag = next(x for x in tags(t) if x in cfg.keep_tags)
        return f"kept: tagged {tag}"
    if v.action == "remove":
        return f"being removed: {reason(v.reason, cfg)}" if cfg.remove else "would be removed now (REMOVE is off)"
    if v.action in ("unfinished", "overdue"):
        return "not finished: never removed before it finishes"
    if cfg.max_ratio > 0 and v.due is not None:
        return f"removed {when(v.due)} unless it reaches {ratio(cfg.max_ratio)} first"
    if cfg.max_ratio > 0:
        return f"removed when it reaches ratio {ratio(cfg.max_ratio)}"
    if v.due is not None:
        return f"removed {when(v.due)}"
    return ""


def added(t: dict, now: float) -> str:
    a = float(t.get("added_on") or 0)
    return f"added {when(a)} ({age(a, now)})" if a > 0 else "added: unknown"


def line(t: dict, v: Verdict, cfg: Any, now: float) -> str:
    name = f"`{clean(t.get('name', ''))}`"
    if finished(t):
        parts = [name, f"ratio {float(t.get('ratio') or 0):.2f}", added(t, now), size(t.get("size")), fate(t, v, cfg)]
    else:
        parts = [name, f"{float(t.get('progress') or 0) * 100:.0f}%", added(t, now), size(t.get("size"))]
    return " · ".join(p for p in parts if p)


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def build(torrents: list[dict] | None, removed: list[dict], cfg: Any, now: float) -> Message:
    gone = [f"`{clean(r['name'])}` · {reason(r['reason'], cfg)} · ratio {r['ratio']:.2f} · freed {size(r['size'])}"
            for r in sorted(removed, key=lambda r: r.get("at", 0))]
    gone_section = [Section("🗑️ Removed since the last report", gone, bullets=False)] if gone else []
    if torrents is None:
        return Message("🧲 qBittorrent: couldn't read it", "error",
                       [Section("", ["Couldn't read qBittorrent, so there's no list today."], bullets=False)]
                       + gone_section)
    rows = sorted(torrents, key=lambda t: float(t.get("added_on") or 0))
    judged = [(t, judge(t, now, cfg)) for t in rows]
    seeding = [line(t, v, cfg, now) for t, v in judged if finished(t)]
    downloading = [line(t, v, cfg, now) for t, v in judged if v.action == "unfinished"]
    overdue = [line(t, v, cfg, now) for t, v in judged if v.action == "overdue"]
    sections = []
    if not rows:
        sections.append(Section("", ["No torrents loaded."], bullets=False))
    if seeding:
        sections.append(Section("🌱 Seeding", seeding, bullets=False))
    if downloading:
        sections.append(Section("⬇️ Downloading", downloading, bullets=False))
    if overdue:
        sections.append(Section(f"⚠️ Past {cfg.max_age_days:g} days but not finished", overdue,
                                note="Never removed before they finish: check the tracker or remove them yourself.",
                                bullets=False))
    total = sum(int(t.get("size") or 0) for t in rows)
    return Message(f"🧲 qBittorrent: {plural(len(rows), 'torrent')}, {size(total)}",
                   "warning" if overdue else "info", sections + gone_section)
