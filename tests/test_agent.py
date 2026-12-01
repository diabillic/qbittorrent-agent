import time
from datetime import datetime

import pytest

from qbittorrent_agent.__main__ import Agent
from qbittorrent_agent.config import Config
from qbittorrent_agent.qbit import QBitError
from qbittorrent_agent.state import State

DAY, GB = 86400, 1024 ** 3
NOW = datetime(2026, 12, 4, 12, 0).timestamp()


def torrent(h, name=None, **kw):
    return {"hash": h, "name": name or f"Game {h}.nup", "state": "stalledUP", "progress": 1, "ratio": 0.3,
            "added_on": NOW - 2 * DAY, "tags": "", "size": 5 * GB, "uploaded": GB, **kw}


class FakeQBit:
    def __init__(self, *torrents):
        self.list, self.deleted, self.stuck, self.fail, self.reads = list(torrents), [], set(), None, 0

    def torrents(self):
        self.reads += 1
        if self.fail:
            raise self.fail
        return [dict(t) for t in self.list]

    def delete(self, hashes):
        if self.fail:
            raise self.fail
        self.deleted.append(list(hashes))
        self.list = [t for t in self.list if t["hash"] not in hashes or t["hash"] in self.stuck]


class FakeOutbox:
    def __init__(self):
        self.sent = []

    def __len__(self):
        return 1

    def send(self, msg):
        self.sent.append(msg)
        return True


def make(tmp_path, *torrents, **cfg_kw):
    cfg = Config("http://q:8080", ["json://x"], state_dir=str(tmp_path), **cfg_kw)
    return Agent(cfg, State(cfg.state_path), FakeOutbox(), FakeQBit(*torrents))


def text(msg):
    return msg.title + "\n" + msg.markdown()


def sent(agent):
    return [text(m) for m in agent.outbox.sent]


# --- The removal check ---

def test_removes_at_ratio_and_notifies(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=1.2), torrent("h2"))
    a.check(NOW)
    assert a.qbit.deleted == [["h1"]]
    assert len(a.outbox.sent) == 1
    msg = sent(a)[0]
    assert "Game h1.nup" in msg and "ratio reached 1.0" in msg and "5.0 GB" in msg
    assert "h1" in a.state["removed"] and a.state["removed"]["h1"]["reason"] == "ratio"


def test_removes_at_age(tmp_path):
    a = make(tmp_path, torrent("h1", added_on=NOW - 15 * DAY))
    a.check(NOW)
    assert a.qbit.deleted == [["h1"]]
    assert "15 days since it was added" in sent(a)[0]


def test_leaves_unfinished_tagged_and_young(tmp_path):
    a = make(tmp_path, torrent("old", state="downloading", progress=0.4, added_on=NOW - 30 * DAY),
             torrent("kept", ratio=3, tags="keep"), torrent("young"))
    assert len(a.check(NOW)) == 3
    assert a.qbit.deleted == [] and a.outbox.sent == []


def test_remove_off_deletes_nothing(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2), remove=False)
    a.check(NOW)
    assert a.qbit.deleted == [] and a.outbox.sent == []


def test_still_listed_warns_once_and_retries(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2))
    a.qbit.stuck.add("h1")
    a.check(NOW)
    a.check(NOW + 900)
    assert a.qbit.deleted == [["h1"], ["h1"]]
    msgs = sent(a)
    assert len(msgs) == 1 and "Couldn't remove" in msgs[0] and "Removed" not in msgs[0]
    a.qbit.stuck.clear()
    a.check(NOW + 1800)
    assert "Removed" in sent(a)[-1] and a.state["warned"] == {}


def test_delete_error_warns(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2))
    real = a.qbit.delete

    def broken(hashes):
        raise QBitError("HTTP 500")
    a.qbit.delete = broken
    a.check(NOW)
    assert "Couldn't remove" in sent(a)[0] and "HTTP 500" in sent(a)[0]
    a.qbit.delete = real


def test_unreachable_then_resolved(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2))
    a.qbit.fail = QBitError("can't reach qBittorrent")
    assert a.check(NOW) is None
    a.check(NOW + 900)
    assert a.qbit.deleted == [] and len(a.outbox.sent) == 1 and a.outbox.sent[0].level == "error"
    a.qbit.fail = None
    a.check(NOW + 1800)
    assert any("Resolved" in m for m in sent(a))


def test_two_due_both_removed(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2), torrent("h2", added_on=NOW - 20 * DAY))
    a.check(NOW)
    assert sorted(h for d in a.qbit.deleted for h in d) == ["h1", "h2"]
    assert len(a.outbox.sent) == 2 and set(a.state["removed"]) == {"h1", "h2"}


# --- The daily report and the schedule ---

def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute).timestamp()


def reports(agent):
    return [m for m in agent.outbox.sent if m.title.startswith("🧲")]


def test_report_once_a_day(tmp_path):
    a = make(tmp_path, torrent("h1"))
    a.start(at(4, 7))
    a.tick(at(4, 8, 5))
    a.tick(at(4, 9))
    assert len(reports(a)) == 1
    a.tick(at(5, 8))
    assert len(reports(a)) == 2


def test_started_after_hour_waits(tmp_path):
    a = make(tmp_path, torrent("h1"))
    a.start(at(4, 14))
    a.tick(at(4, 14, 1))
    assert reports(a) == []


def test_check_every_check_minutes(tmp_path):
    a = make(tmp_path, torrent("h1"))
    a.start(at(4, 6))
    t0 = at(4, 6)
    for t in (t0, t0 + 60, t0 + 900):
        a.tick(t)
    assert a.qbit.reads == 2


def test_report_clears_removed(tmp_path):
    a = make(tmp_path, torrent("h1", ratio=2), torrent("h2"))
    a.start(at(4, 7))
    a.tick(at(4, 8))
    assert "Removed since the last report" in text(reports(a)[0])
    a.tick(at(5, 8))
    assert "Removed since the last report" not in text(reports(a)[1])


def test_report_when_unreachable(tmp_path):
    a = make(tmp_path, torrent("h1"))
    a.qbit.fail = QBitError("down")
    a.report(at(4, 8))
    assert "Couldn't read qBittorrent" in text(reports(a)[0])


# --- The bus ---

def test_status_lists_torrents_cleaned(tmp_path):
    a = make(tmp_path, torrent("h1", name="a`b\nc" + "x" * 300, ratio=0.456, tags="keep",
                               added_on=time.time() - DAY))
    s = a.status()
    row = s["torrents"][0]
    assert row["name"].startswith("a'b c") and len(row["name"]) == 80
    assert row["ratio"] == 0.46 and row["fate"] == "kept: tagged keep" and row["age_days"] >= 0
    assert s["settings"] == {"max_ratio": 1.0, "max_age_days": 15.0, "keep_tags": ["keep"], "remove": True,
                             "check_minutes": 15}


def test_tools(tmp_path):
    tools = {t.name: t for t in make(tmp_path).tools()}
    assert tools["qbit_status"].read_only is True
    assert tools["agent_run_check"].read_only is False


def test_wake_runs_check_and_report(tmp_path):
    a = make(tmp_path, torrent("h1"))
    a.start(at(4, 6))
    a.tick(at(4, 6))
    a.runtime.request_check()
    a.tick(at(4, 6, 1))
    assert a.qbit.reads == 3 and len(reports(a)) == 1
