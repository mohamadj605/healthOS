"""One place for "now", so tests can control time. All times are UTC and
stored as 'YYYY-MM-DD HH:MM:SS', the same format SQLite's datetime('now') uses."""

from __future__ import annotations

from datetime import datetime, timezone

FMT = "%Y-%m-%d %H:%M:%S"


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp(dt: datetime | None = None) -> str:
    return (dt or now()).strftime(FMT)


def parse(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value[:19], FMT).replace(tzinfo=timezone.utc)


def age_text(value: str | None, ref: datetime | None = None) -> str:
    """'45m', '2h 10m', '3d 4h' since the given timestamp."""
    dt = parse(value)
    if dt is None:
        return ""
    mins = max(0, int(((ref or now()) - dt).total_seconds() // 60))
    if mins < 60:
        return f"{mins}m"
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours}h" if hours else f"{days}d"


def duration_text(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    seconds = int(round(seconds))
    sign = "-" if seconds < 0 else ""
    seconds = abs(seconds)
    if seconds < 60:
        return f"{sign}{seconds}s"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{sign}{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{sign}{h}h {m:02d}m"
