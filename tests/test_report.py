from datetime import datetime
from types import SimpleNamespace

from qbittorrent_agent.report import build, when

DAY, GB = 86400, 1024 ** 3
NOW = datetime(2026, 12, 1, 9, 0).timestamp()
A = NOW - 12 * DAY


def cfg(**kw):
    return SimpleNamespace(**{"max_ratio": 1.0, "max_age_days": 15.0, "keep_tags": ["keep"], "remove": True, **kw})


def t(h="h", name="Mario Tennis Fever.nup", **kw):
    return {"hash": h, "name": name, "state": "stalledUP", "progress": 1, "ratio": 0.36, "added_on": A,
            "tags": "", "size": 15 * GB, "uploaded": 5 * GB, **kw}


def lines(msg):
    return [line for s in msg.sections for line in s.lines]


def section(msg, heading):
    return next(s for s in msg.sections if s.heading == heading)


def body(msg):
    return msg.title + "\n" + msg.markdown()


def test_seeding_line():
    msg = build([t()], [], cfg(), NOW)
    line = section(msg, "🌱 Seeding").lines[0]
    assert line.startswith(f"`Mario Tennis Fever.nup` · ratio 0.36 · added {when(A)} (12 d) · 15.0 GB")
    assert line.endswith(f"removed {when(A + 15 * DAY)} unless it reaches 1.0 first")
    assert msg.level == "info"


def test_fates():
    def fate(torrent, **kw):
        return section(build([torrent], [], cfg(**kw), NOW), "🌱 Seeding").lines[0]
    assert fate(t(tags="keep")).endswith("kept: tagged keep")
    assert fate(t(), max_age_days=0.0).endswith("removed when it reaches ratio 1.0")
    assert fate(t(), max_ratio=0.0).endswith(f"removed {when(A + 15 * DAY)}")
    assert fate(t(), max_ratio=0.0, max_age_days=0.0).endswith("· 15.0 GB")
    assert fate(t(ratio=2), remove=False).endswith("would be removed now (REMOVE is off)")


def test_downloading_and_overdue():
    msg = build([t("d", "New.nup", state="downloading", progress=0.5),
                 t("o", "Old.nup", state="stalledDL", progress=0.2, added_on=NOW - 20 * DAY)], [], cfg(), NOW)
    assert "50%" in section(msg, "⬇️ Downloading").lines[0]
    assert "Old.nup" in section(msg, "⚠️ Past 15 days but not finished").lines[0]
    assert msg.level == "warning"


def test_removed_section():
    rec = {"name": "Gone.nup", "reason": "ratio", "ratio": 1.02, "added_on": A, "size": 2 * GB, "uploaded": 2 * GB,
           "at": NOW - 3600}
    line = section(build([], [rec], cfg(), NOW), "🗑️ Removed since the last report").lines[0]
    assert "Gone.nup" in line and "ratio reached 1.0" in line and "2.0 GB" in line


def test_empty_and_unreadable():
    assert "No torrents loaded." in lines(build([], [], cfg(), NOW))
    msg = build(None, [], cfg(), NOW)
    assert msg.level == "error" and "Couldn't read qBittorrent" in body(msg)


def test_hostile_name():
    line = section(build([t(name="a`b\nc" + "x" * 500)], [], cfg(), NOW), "🌱 Seeding").lines[0]
    assert line.startswith("`a'b c") and "\n" not in line
    assert len(line.split("`")[1]) == 80


def test_title():
    msg = build([t("a", size=10 * GB), t("b", size=5 * GB)], [], cfg(), NOW)
    assert msg.title == "🧲 qBittorrent: 2 torrents, 15.0 GB"
    assert build([t()], [], cfg(), NOW).title == "🧲 qBittorrent: 1 torrent, 15.0 GB"
