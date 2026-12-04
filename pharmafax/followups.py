"""Follow-up tracker: what clinics still owe the pharmacy.

A request is opened when staff draft a missing-info fax, or log a refill
request they faxed from Kroll or by hand. Its status only changes when a
named person clicks: "I faxed it", "Answered", "Close, no reply". This module
never sends anything.
"""

from __future__ import annotations

from .clock import now, parse, stamp
from .db import audit
from .directory import find as find_prescriber
from .directory import get as get_prescriber
from .directory import normalize_name
from .schema import is_fake_phone

OVERDUE_DAYS = 3
OPEN = ("drafted", "faxed")
STATUS_LABELS = {
    "drafted": "Drafted, not faxed yet",
    "faxed": "Faxed, waiting for reply",
    "answered": "Answered",
    "closed_no_reply": "Closed, no reply",
}
KIND_LABELS = {"missing_info": "Missing info", "refill_request": "Refill request"}


class FollowupError(ValueError):
    pass


def _user(user: str, what: str) -> str:
    user = (user or "").strip()
    if not user:
        raise FollowupError(f"Enter your name to {what}.")
    return user


def get(conn, request_id: int):
    row = conn.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
    if row is None:
        raise FollowupError(f"No follow-up #{request_id}.")
    return row


def open_missing_info(conn, doc_id: int, draft_id: int, user: str, final: dict, missing_labels: list[str],
                      prescriber_fax: str | None, prescriber_id: int | None) -> int:
    """Called when a missing-info draft is created. Caller commits."""
    cur = conn.execute(
        "INSERT INTO requests (kind, document_id, draft_id, prescriber_id, prescriber_name, prescriber_fax,"
        " patient_name, drug_name, detail, created_by, created_at) VALUES ('missing_info',?,?,?,?,?,?,?,?,?,?)",
        (doc_id, draft_id, prescriber_id, final.get("prescriber_name"), prescriber_fax,
         final.get("patient_name"), final.get("drug_name"), "Missing: " + ", ".join(missing_labels), user, stamp()),
    )
    audit(conn, f"user:{user}", "request_opened", doc_id, note=f"follow-up #{cur.lastrowid} (missing info)")
    return cur.lastrowid


def synthetic_patients(conn) -> list[str]:
    """Patient names that appear on the generator's synthetic faxes.

    While the prototype is synthetic-only, refill requests can only be logged
    for these, so nobody types a real patient's name in during a demo.
    """
    names = {r["v"] for r in conn.execute(
        "SELECT COALESCE(final_value, ai_value) v FROM fields WHERE name='patient_name' AND COALESCE(final_value, ai_value) IS NOT NULL")}
    return sorted(names)


def log_refill_request(conn, user: str, patient_name: str, drug_name: str, prescriber_id: int | None = None,
                       prescriber_name: str = "", prescriber_fax: str = "", detail: str = "") -> int:
    """Record a refill request the pharmacy faxed from Kroll or by hand."""
    user = _user(user, "log a refill request")
    patient_name, drug_name = (patient_name or "").strip(), (drug_name or "").strip()
    if not patient_name or not drug_name:
        raise FollowupError("Patient name and drug are required.")
    if patient_name not in synthetic_patients(conn):
        raise FollowupError("In this synthetic-data prototype, choose a patient from the synthetic faxes. "
                            "Never type a real patient's name.")
    name, fax = (prescriber_name or "").strip() or None, (prescriber_fax or "").strip() or None
    if prescriber_id:
        p = get_prescriber(conn, prescriber_id)
        name, fax = name or p["name"], fax or p["fax"]
    if not name:
        raise FollowupError("Choose a prescriber from the directory or type a name.")
    if not is_fake_phone(fax):
        raise FollowupError("Prescriber fax must be a fictional ###-555-01## number in this prototype.")
    cur = conn.execute(
        "INSERT INTO requests (kind, prescriber_id, prescriber_name, prescriber_fax, patient_name, drug_name, detail,"
        " status, created_by, created_at, faxed_by, faxed_at) VALUES ('refill_request',?,?,?,?,?,?,'faxed',?,?,?,?)",
        (prescriber_id or None, name, fax, patient_name, drug_name, (detail or "").strip() or None,
         user, stamp(), user, stamp()),
    )
    audit(conn, f"user:{user}", "request_opened", note=f"follow-up #{cur.lastrowid} (refill request, already faxed)")
    conn.commit()
    return cur.lastrowid


def mark_faxed(conn, request_id: int, user: str) -> None:
    user = _user(user, "mark it faxed")
    r = get(conn, request_id)
    if r["status"] != "drafted":
        raise FollowupError(f"Follow-up #{request_id} is already {STATUS_LABELS[r['status']].lower()}.")
    conn.execute("UPDATE requests SET status='faxed', faxed_by=?, faxed_at=? WHERE id=?", (user, stamp(), request_id))
    audit(conn, f"user:{user}", "request_faxed", r["document_id"], note=f"follow-up #{request_id}")
    conn.commit()


def mark_answered(conn, request_id: int, user: str, answer_document_id: int | None = None) -> None:
    user = _user(user, "mark it answered")
    r = get(conn, request_id)
    if r["status"] not in OPEN:
        raise FollowupError(f"Follow-up #{request_id} is already closed.")
    if answer_document_id is not None:
        if conn.execute("SELECT 1 FROM documents WHERE id=?", (answer_document_id,)).fetchone() is None:
            raise FollowupError(f"There is no fax #{answer_document_id} in the inbox.")
    conn.execute(
        "UPDATE requests SET status='answered', closed_by=?, closed_at=?, answer_document_id=? WHERE id=?",
        (user, stamp(), answer_document_id, request_id),
    )
    note = f"follow-up #{request_id}" + (f" answered by fax #{answer_document_id}" if answer_document_id else "")
    audit(conn, f"user:{user}", "request_answered", r["document_id"], note=note)
    conn.commit()


def close_no_reply(conn, request_id: int, user: str) -> None:
    user = _user(user, "close it")
    r = get(conn, request_id)
    if r["status"] not in OPEN:
        raise FollowupError(f"Follow-up #{request_id} is already closed.")
    conn.execute(
        "UPDATE requests SET status='closed_no_reply', closed_by=?, closed_at=? WHERE id=?", (user, stamp(), request_id)
    )
    audit(conn, f"user:{user}", "request_closed_no_reply", r["document_id"], note=f"follow-up #{request_id}")
    conn.commit()


def waiting_since(r) -> str:
    """Age is counted from when it was faxed (or drafted, if not faxed yet)."""
    return r["faxed_at"] or r["created_at"]


def is_overdue(r, ref=None) -> bool:
    if r["status"] not in OPEN:
        return False
    return ((ref or now()) - parse(waiting_since(r))).total_seconds() > OVERDUE_DAYS * 86400


def list_requests(conn, which: str = "open"):
    if which == "open":
        rows = conn.execute("SELECT * FROM requests WHERE status IN ('drafted','faxed')").fetchall()
        return sorted(rows, key=waiting_since)
    return conn.execute("SELECT * FROM requests ORDER BY id DESC").fetchall()


def counts(conn) -> dict:
    rows = list_requests(conn, "open")
    return {"open": len(rows), "overdue": sum(1 for r in rows if is_overdue(r)),
            "drafted": sum(1 for r in rows if r["status"] == "drafted")}


def for_document(conn, doc_id: int):
    return conn.execute("SELECT * FROM requests WHERE document_id=? ORDER BY id", (doc_id,)).fetchall()


def suggest_matches(conn, doc_id: int, final: dict):
    """Open requests an incoming refill response probably answers.

    Suggestion only: a person must click to link them. Matches on patient name
    plus prescriber (directory registration no. or name).
    """
    patient = normalize_name(final.get("patient_name"))
    if not patient:
        return []
    entry = find_prescriber(conn, final.get("prescriber_registration_no"), final.get("prescriber_name"),
                            final.get("clinic_name"))
    prescriber = normalize_name(final.get("prescriber_name"))
    out = []
    for r in list_requests(conn, "open"):
        if r["document_id"] == doc_id or normalize_name(r["patient_name"]) != patient:
            continue
        same_prescriber = (entry is not None and r["prescriber_id"] == entry["id"]) or (
            prescriber and normalize_name(r["prescriber_name"]) == prescriber
        )
        if same_prescriber:
            out.append(r)
    return out
