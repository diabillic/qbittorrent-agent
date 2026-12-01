from types import SimpleNamespace

from qbittorrent_agent.rules import Verdict, clean, judge

DAY, NOW = 86400, 1_764_600_000
cfg = SimpleNamespace(max_ratio=1.0, max_age_days=15.0, keep_tags=["keep"])


def t(**kw):
    return {"hash": "h", "name": "N", "state": "stalledUP", "progress": 1, "ratio": 0.2,
            "added_on": NOW - 2 * DAY, "tags": "", "size": 10, "uploaded": 2, **kw}


def test_ratio_reached():
    assert judge(t(ratio=1.0), NOW, cfg) == Verdict("remove", "ratio")


def test_ratio_wins_over_age():
    assert judge(t(ratio=1.5, added_on=NOW - 20 * DAY), NOW, cfg).reason == "ratio"


def test_age_reached():
    assert judge(t(added_on=NOW - 15 * DAY), NOW, cfg) == Verdict("remove", "age")


def test_waiting_has_due():
    a = NOW - 15 * DAY + 60
    assert judge(t(added_on=a), NOW, cfg) == Verdict("wait", due=a + 15 * DAY)


def test_unfinished_never_removed():
    assert judge(t(state="downloading", progress=0.5, ratio=3), NOW, cfg).action == "unfinished"
    assert judge(t(state="stalledDL", progress=0.5, added_on=NOW - 20 * DAY), NOW, cfg).action == "overdue"
    assert judge(t(state="checkingUP", ratio=3, added_on=NOW - 20 * DAY), NOW, cfg).action == "overdue"
    assert judge(t(state="stalledUP", progress=0.99, ratio=3), NOW, cfg).action == "unfinished"


def test_keep_tag():
    assert judge(t(ratio=3, tags="Keep, other"), NOW, cfg).action == "keep"


def test_missing_added_on():
    assert judge(t(added_on=0), NOW, cfg) == Verdict("wait", due=None)
    assert judge(t(added_on=0, state="downloading", progress=0.1), NOW, cfg).action == "unfinished"


def test_rules_off():
    off = SimpleNamespace(max_ratio=0.0, max_age_days=0.0, keep_tags=[])
    assert judge(t(ratio=5, added_on=NOW - 99 * DAY), NOW, off) == Verdict("wait", due=None)


def test_clean():
    assert clean("a`b\nc\x00d" + "x" * 200) == ("a'b c d" + "x" * 200)[:80]
