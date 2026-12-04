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
    """Start timing, unless a recent open timer exists (a page refresh).

    Opening a fax pauses this person's open timers on other faxes, so time
    spent skipping back and forth with J/K is never counted twice.
    """
    cap = _idle_cap(conn)
    for other in conn.execute(
        "SELECT * FROM work_timings WHERE ended_at IS NULL AND document_id != ? AND COALESCE(user, '') = ?",
        (doc_id, user or ""),
    ).fetchall():
        elapsed = int(min((now() - parse(other["started_at"])).total_seconds(), cap))
        conn.execute("UPDATE work_timings SET ended_at=?, seconds=? WHERE id=?", (stamp(), max(0, elapsed), other["id"]))
    row = conn.execute(
        "SELECT * FROM work_timings WHERE document_id=? AND phase=? ORDER BY id DESC LIMIT 1", (doc_id, phase)
    ).fetchone()
    if not (row and row["ended_at"] is None and (now() - parse(row["started_at"])).total_seconds() < cap):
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
    """Handling-time figures for the period [start, end).

    "Per fax" figures only use faxes that were both reviewed and entered in
    Kroll in the period, so they compare like with like against the owner's
    baseline (pickup to entered in Kroll). Time is summed over all of a fax's
    timing rows, including ones paused by opening another fax.
    """
    entered = [r["id"] for r in conn.execute(
        "SELECT id FROM documents WHERE entered_at >= ? AND entered_at < ?", (start_ts, end_ts))]
    per_doc: dict[int, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT document_id, phase, SUM(seconds) s FROM work_timings WHERE ended_at IS NOT NULL GROUP BY document_id, phase"
    ):
        per_doc.setdefault(r["document_id"], {})[r["phase"]] = r["s"] or 0
    complete = [per_doc[d] for d in entered if "review" in per_doc.get(d, {}) and "entry" in per_doc.get(d, {})]
    totals = [p["review"] + p["entry"] for p in complete]
    med = median(totals) if totals else None
    saved = sum(baseline - t for t in totals) if baseline and totals else None
    return {
        "complete": len(totals),
        "median_total": med,
        "median_review": median([p["review"] for p in complete]) if complete else None,
        "median_entry": median([p["entry"] for p in complete]) if complete else None,
        "baseline": baseline,
        "saved_seconds": saved,
        "pct_below_baseline": round(100 * (baseline - med) / baseline) if baseline and med is not None else None,
    }
