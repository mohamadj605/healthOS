"""Monthly owner report: aggregate counts only, never patient data."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median

from . import followups, timing
from .clock import parse, stamp
from .schema import DOCUMENT_TYPE_LABELS
from .settings import get_int

# Reject reasons offered as one-click chips. Anything else was typed by hand
# and may name a patient, so the report only counts it.
REJECT_REASONS = ("Not for our pharmacy", "Duplicate", "Unreadable, asked for resend", "Wrong patient")


def month_bounds(month: str) -> tuple[str, str]:
    """'2026-12' -> UTC stamps for the start of that local month and the next."""
    try:
        start = datetime.strptime(month, "%Y-%m")
    except ValueError:
        raise ValueError("Month must look like 2026-12.") from None
    nxt = start.replace(year=start.year + (start.month == 12), month=start.month % 12 + 1)
    to_utc = lambda d: stamp(d.astimezone().astimezone(timezone.utc))  # noqa: E731  naive local -> UTC
    return to_utc(start), to_utc(nxt)


def build(conn, month: str) -> dict:
    start, end = month_bounds(month)
    q = lambda sql, *a: conn.execute(sql, (start, end, *a))  # noqa: E731

    by_type = {DOCUMENT_TYPE_LABELS.get(r["t"], "Not read yet"): r["n"] for r in q(
        "SELECT document_type t, COUNT(*) n FROM documents WHERE received_at >= ? AND received_at < ? GROUP BY t")}
    by_status = {r["status"]: r["n"] for r in q(
        "SELECT status, COUNT(*) n FROM documents WHERE received_at >= ? AND received_at < ? GROUP BY status")}

    baseline = get_int(conn, "baseline_seconds")
    t = timing.summary(conn, start, end, baseline)

    corrected = q("SELECT COUNT(*) FROM audit_log WHERE action='edit' AND at >= ? AND at < ?").fetchone()[0]
    confirmed = q("SELECT COUNT(*) FROM audit_log WHERE action='confirm' AND at >= ? AND at < ?").fetchone()[0]
    entered = q("SELECT COUNT(*) FROM documents WHERE entered_at >= ? AND entered_at < ?").fetchone()[0]
    held = q("SELECT COUNT(*) FROM documents WHERE entered_on_hold=1 AND entered_at >= ? AND entered_at < ?").fetchone()[0]
    holds_resolved = q(
        "SELECT COUNT(*) FROM documents WHERE hold_resolved_at >= ? AND hold_resolved_at < ?").fetchone()[0]

    rejects = {reason: 0 for reason in REJECT_REASONS}
    other_rejects = 0
    for r in q("SELECT note FROM audit_log WHERE action='reject' AND at >= ? AND at < ?"):
        if r["note"] in rejects:
            rejects[r["note"]] += 1
        else:
            other_rejects += 1

    opened = q("SELECT * FROM requests WHERE created_at >= ? AND created_at < ?").fetchall()
    answered = q("SELECT * FROM requests WHERE status='answered' AND closed_at >= ? AND closed_at < ?").fetchall()
    days = [(parse(r["closed_at"]) - parse(followups.waiting_since(r))).total_seconds() / 86400 for r in answered]
    still_open = followups.list_requests(conn, "open")

    return {
        "month": month,
        "label": datetime.strptime(month, "%Y-%m").strftime("%B %Y"),
        "received": sum(by_status.values()),
        "by_type": by_type,
        "by_status": by_status,
        "entered": entered,
        "held": held,
        "holds_resolved": holds_resolved,
        "timing": t,
        "saved_hours": round(t["saved_seconds"] / 3600, 1) if t["saved_seconds"] is not None else None,
        "corrected": corrected,
        "confirmed": confirmed,
        "rejects": rejects,
        "other_rejects": other_rejects,
        "followups_opened": {k: sum(1 for r in opened if r["kind"] == k) for k in followups.KIND_LABELS},
        "followups_answered": len(answered),
        "median_days_to_answer": round(median(days), 1) if days else None,
        "open_now": len(still_open),
        "overdue_now": sum(1 for r in still_open if followups.is_overdue(r)),
    }
