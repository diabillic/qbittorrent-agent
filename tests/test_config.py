import pytest

from qbittorrent_agent.config import Config

NAMES = ("QBIT_URL", "QBIT_USERNAME", "QBIT_PASSWORD", "NOTIFY_URLS", "REPORT_HOUR", "CHECK_MINUTES",
         "MAX_RATIO", "MAX_AGE_DAYS", "KEEP_TAGS", "REMOVE", "AGENT_BUS_TOKEN", "AGENT_BUS_PORT", "STATE_DIR")


def env(monkeypatch, **kv):
    for n in NAMES:
        monkeypatch.delenv(n, raising=False)
    for k, v in {"QBIT_URL": "http://q:8080/", "NOTIFY_URLS": "json://x", **kv}.items():
        monkeypatch.setenv(k, v)


def test_defaults(monkeypatch):
    env(monkeypatch)
    c = Config.from_env()
    assert (c.qbit_url, c.report_hour, c.check_minutes, c.max_ratio, c.max_age_days, c.keep_tags, c.remove) == \
        ("http://q:8080", 8, 15, 1.0, 15.0, ["keep"], True)
    assert c.state_dir == "/var/lib/qbittorrent-agent"


@pytest.mark.parametrize("kv", [{"QBIT_URL": ""}, {"NOTIFY_URLS": ""}, {"QBIT_URL": "ftp://q"},
                                {"MAX_RATIO": "-1"}, {"MAX_RATIO": "x"}, {"MAX_AGE_DAYS": "-2"},
                                {"CHECK_MINUTES": "0"}, {"CHECK_MINUTES": "1441"}, {"REPORT_HOUR": "24"},
                                {"REMOVE": "maybe"}, {"QBIT_PASSWORD": "p"}])
def test_rejects(monkeypatch, kv):
    env(monkeypatch, **kv)
    with pytest.raises(SystemExit):
        Config.from_env()


def test_zero_turns_rules_off_and_lists(monkeypatch):
    env(monkeypatch, MAX_RATIO="0", MAX_AGE_DAYS="0", REMOVE="false", KEEP_TAGS="Keep, seed-forever,")
    c = Config.from_env()
    assert (c.max_ratio, c.max_age_days, c.remove, c.keep_tags) == (0.0, 0.0, False, ["keep", "seed-forever"])
