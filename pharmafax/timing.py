"""Handling-time capture: how long review and Kroll entry take per fax.

Review time runs from opening a fax that needs review to approving or
rejecting it. Entry time runs from opening an approved fax's Kroll panel to
clicking "Entered in Kroll". Time beyond the idle cap isn't counted.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median

from .clock import now, parse, stamp
from .settings import get_int


def _idle_cap(conn) -> int:
    return get_int(conn, "idle_cap_seconds") or 600


def start(conn, doc_id: int, phase: str, user: str | None = None) -> None:
    """Start timing, unless a recent open timer exists (a page refresh)."""
    row = conn.execute(
        "SELECT * FROM work_timings WHERE document_id=? AND phase=? ORDER BY id DESC LIMIT 1", (doc_id, phase)
    ).fetchone()
    if row and row["ended_at"] is None and (now() - parse(row["started_at"])).total_seconds() < _idle_cap(conn):
        return
    conn.execute(
        "INSERT INTO work_timings (document_id, phase, user, started_at) VALUES (?, ?, ?, ?)",
        (doc_id, phase, user or None, stamp()),
    )
    conn.commit()


def finish(conn, doc_id: int, phase: str, user: str) -> int | None:
    """Close the latest open timer. Caller commits."""
    row = conn.execute(
        "SELECT * FROM work_timings WHERE document_id=? AND phase=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
        (doc_id, phase),
    ).fetchone()
    if row is None:
        return None
    seconds = int(min((now() - parse(row["started_at"])).total_seconds(), _idle_cap(conn)))
    conn.execute(
        "UPDATE work_timings SET ended_at=?, seconds=?, user=? WHERE id=?", (stamp(), max(0, seconds), user, row["id"])
    )
    return seconds


def local_day_bounds(day: datetime | None = None) -> tuple[str, str]:
    """UTC timestamps for the start and end of the computer's local calendar day."""
    local = (day or now()).astimezone()
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return stamp(start_local.astimezone(timezone.utc)), stamp((start_local + timedelta(days=1)).astimezone(timezone.utc))


def summary(conn, start_ts: str, end_ts: str, baseline: int | None) -> dict:
    """Handling-time figures for documents whose work finished in [start, end)."""
    per_doc: dict[int, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT document_id, phase, SUM(seconds) s FROM work_timings WHERE ended_at >= ? AND ended_at < ? "
        "GROUP BY document_id, phase",
        (start_ts, end_ts),
    ):
        per_doc.setdefault(r["document_id"], {})[r["phase"]] = r["s"] or 0
    entered = {
        r["id"] for r in conn.execute("SELECT id FROM documents WHERE entered_at >= ? AND entered_at < ?", (start_ts, end_ts))
    }
    totals = [sum(p.values()) for p in per_doc.values()]
    review = [p["review"] for p in per_doc.values() if "review" in p]
    entry = [p["entry"] for p in per_doc.values() if "entry" in p]
    complete = [sum(per_doc[d].values()) for d in entered if d in per_doc]
    saved = sum(baseline - t for t in complete) if baseline else None
    return {
        "handled": len(per_doc),
        "median_total": median(totals) if totals else None,
        "median_review": median(review) if review else None,
        "median_entry": median(entry) if entry else None,
        "complete": len(complete),
        "baseline": baseline,
        "saved_seconds": saved,
    }
