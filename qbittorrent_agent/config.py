"""Environment-driven configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, got {raw!r}") from None


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        raise SystemExit(f"{name} must be a number, got {raw!r}") from None
    if value < 0:
        raise SystemExit(f"{name} can't be negative (0 turns it off), got {raw!r}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("true", "1", "yes", "on"):
        return True
    if raw in ("false", "0", "no", "off"):
        return False
    raise SystemExit(f"{name} must be true or false, got {raw!r}")


def _list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [p.strip() for p in raw.replace("\n", ",").split(",") if p.strip()]


@dataclass
class Config:
    qbit_url: str  # the Web UI, e.g. http://qbittorrent.lan:8080
    notify_urls: list[str]
    qbit_username: str = ""  # only when the Web UI asks for a login
    qbit_password: str = ""

    report_hour: int = 8  # the daily report, in the container's time zone
    check_minutes: int = 15  # how often torrents are checked for removal
    max_ratio: float = 1.0  # a finished torrent at this ratio is removed; 0 turns the rule off
    max_age_days: float = 15.0  # ... or this many days after it was added; 0 turns the rule off
    keep_tags: list[str] = field(default_factory=lambda: ["keep"])  # never removed (lower case)
    remove: bool = True  # False: report what would be removed, remove nothing

    # Agent bus: MCP endpoint for the assistant
    bus_token: str = ""
    bus_port: int = 8765
    approval_mode: str = "code"
    approval_notify_urls: list[str] = field(default_factory=list)

    state_dir: str = "/var/lib/qbittorrent-agent"

    @property
    def state_path(self) -> str:
        return os.path.join(self.state_dir, "state.json")

    @property
    def run_now_path(self) -> str:
        return os.path.join(self.state_dir, "run-now")

    @classmethod
    def from_env(cls) -> "Config":
        url = os.environ.get("QBIT_URL", "").strip().rstrip("/")
        if not url:
            raise SystemExit("QBIT_URL is required, e.g. http://qbittorrent.lan:8080")
        if not url.startswith(("http://", "https://")):
            raise SystemExit(f"QBIT_URL must start with http:// or https://, got {url!r}")
        notify = _list("NOTIFY_URLS")
        if not notify:
            raise SystemExit("NOTIFY_URLS is required")
        username = os.environ.get("QBIT_USERNAME", "").strip()
        password = os.environ.get("QBIT_PASSWORD", "")
        if password and not username:
            raise SystemExit("QBIT_PASSWORD is set but QBIT_USERNAME isn't")
        hour = _int("REPORT_HOUR", 8)
        if not 0 <= hour <= 23:
            raise SystemExit(f"REPORT_HOUR must be from 0 to 23, got {hour}")
        minutes = _int("CHECK_MINUTES", 15)
        if not 1 <= minutes <= 1440:
            raise SystemExit(f"CHECK_MINUTES must be from 1 to 1440, got {minutes}")
        tags = [t.lower() for t in _list("KEEP_TAGS")] if "KEEP_TAGS" in os.environ else ["keep"]
        return cls(
            qbit_url=url,
            notify_urls=notify,
            qbit_username=username,
            qbit_password=password,
            report_hour=hour,
            check_minutes=minutes,
            max_ratio=_float("MAX_RATIO", 1.0),
            max_age_days=_float("MAX_AGE_DAYS", 15.0),
            keep_tags=tags,
            remove=_bool("REMOVE", True),
            bus_token=os.environ.get("AGENT_BUS_TOKEN", "").strip(),
            bus_port=_int("AGENT_BUS_PORT", 8765),
            approval_mode=os.environ.get("APPROVAL_MODE", "").strip().lower() or "code",
            approval_notify_urls=_list("APPROVAL_NOTIFY_URLS"),
            state_dir=os.environ.get("STATE_DIR", "").strip() or "/var/lib/qbittorrent-agent",
        )
