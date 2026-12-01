"""What happens to one torrent: removed (ratio or age), kept by tag, waiting, or not finished yet.

Only a finished torrent (seeding or stopped after completing) is ever removed. One that is still
downloading, checking, moving or in error is left alone; past the age limit it is "overdue" so the
report can flag it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DAY = 86400
FINISHED = {"uploading", "stalledUP", "queuedUP", "forcedUP", "pausedUP", "stoppedUP"}


@dataclass
class Verdict:
    action: str  # remove | keep | wait | unfinished | overdue
    reason: str = ""  # ratio | age (for remove)
    due: float | None = None  # when the age rule removes it (for wait)


def finished(t: dict) -> bool:
    return t.get("state") in FINISHED and float(t.get("progress") or 0) >= 1


def tags(t: dict) -> list[str]:
    return [p.strip().lower() for p in str(t.get("tags") or "").split(",") if p.strip()]


def judge(t: dict, now: float, cfg: Any) -> Verdict:
    added = float(t.get("added_on") or 0)
    age_on = cfg.max_age_days > 0 and added > 0
    due = added + cfg.max_age_days * DAY if age_on else None
    if not finished(t):
        return Verdict("overdue" if due is not None and now >= due else "unfinished")
    if set(tags(t)) & set(cfg.keep_tags):
        return Verdict("keep")
    if cfg.max_ratio > 0 and float(t.get("ratio") or 0) >= cfg.max_ratio:
        return Verdict("remove", "ratio")
    if due is not None and now >= due:
        return Verdict("remove", "age")
    return Verdict("wait", due=due)


def clean(name: Any, n: int = 80) -> str:
    """Names come from outside: printable only, one line, no backticks, short."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(name)).replace("`", "'")
    return " ".join(text.split())[:n]
