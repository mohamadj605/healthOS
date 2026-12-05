"""The review workflow: ingest -> extract (draft) -> human approves or rejects.

Every state change goes through this module and writes to audit_log.
There is deliberately no function that sends, submits or exports anything.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

from . import config, directory, followups, timing
from .clock import now, stamp
from .db import audit
from .settings import get_settings
from .schema import (
    DOCUMENT_TYPES, ENUM_FIELDS, FIELD_NAMES, FIELDS, REQUIRED_FIELDS, SHORT_LABELS, real_data_warnings,
)


class WorkflowError(ValueError):
    pass


# --- Ingest -----------------------------------------------------------------
def ingest_synthetic(conn: sqlite3.Connection, folder: Path | None = None) -> dict:
    """Load faxes from the synthetic folder.

    Only files listed in the generator's manifest, with a matching SHA-256,
    are accepted. This is the "fake data only" guard: there is no upload route,
    and a file dropped into the folder by hand is refused.
    """
    folder = folder or config.synthetic_dir()
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        raise WorkflowError("No synthetic manifest found. Run: python -m pharmafax.synthetic")
    full_manifest = json.loads(manifest_path.read_text())
    manifest = full_manifest["files"]
    minutes_ago = full_manifest.get("received_minutes_ago", {})
    added, refused = [], []
    for path in sorted(folder.glob("*.png")):
        expected = manifest.get(path.name)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected is None:
            refused.append((path.name, "not in synthetic manifest"))
            continue
        if digest != expected:
            refused.append((path.name, "file changed since it was generated"))
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO documents (filename, sha256, received_at) VALUES (?, ?, ?)",
            (path.name, digest, stamp(now() - timedelta(minutes=minutes_ago.get(path.name, 0)))),
        )
        if cur.rowcount:
            added.append(path.name)
            audit(conn, "system", "ingest", cur.lastrowid, note=path.name)
    for name, reason in refused:
        audit(conn, "system", "ingest_refused", note=f"{name}: {reason}")
    conn.commit()
    return {"added": added, "refused": refused}


# --- Extract ------------------------------------------------------------------
def process(conn: sqlite3.Connection, doc_id: int, extractor) -> str:
    doc = get_document(conn, doc_id)
    if doc["status"] != "new":
        raise WorkflowError(f"document {doc_id} is {doc['status']}, not new")
    result = extractor.extract(config.synthetic_dir() / doc["filename"])

    warnings = real_data_warnings({k: f.value for k, f in result.fields.items()}, strict=False)
    if warnings:
        conn.execute(
            "UPDATE documents SET status='blocked', extractor=?, status_note=? WHERE id=?",
            (result.extractor, "; ".join(warnings), doc_id),
        )
        audit(conn, f"system:{result.extractor}", "blocked_possible_real_data", doc_id, note="; ".join(warnings))
        conn.commit()
        return "blocked"

    for name, f in result.fields.items():
        conn.execute(
            "INSERT INTO fields (document_id, name, ai_value, ai_source_text, ai_confidence, final_value)"
            " VALUES (?,?,?,?,?,NULL)",
            (doc_id, name, f.value, f.source_text, f.confidence),
        )
    conn.execute(
        "UPDATE documents SET status='needs_review', document_type=?, extractor=? WHERE id=?",
        (result.document_type, result.extractor, doc_id),
    )
    audit(conn, f"system:{result.extractor}", "extract_draft", doc_id, after=result.document_type)
    conn.commit()
    return "needs_review"


# --- Read helpers ---------------------------------------------------------------
def get_document(conn, doc_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None:
        raise WorkflowError(f"no document {doc_id}")
    return row


def get_fields(conn, doc_id: int) -> dict[str, sqlite3.Row]:
    rows = conn.execute("SELECT * FROM fields WHERE document_id=?", (doc_id,)).fetchall()
    return {r["name"]: r for r in rows}


def needs_attention(fields: dict, document_type: str) -> list[str]:
    """Fields the reviewer must explicitly confirm before approving:
    anything the extractor marked low confidence, plus required fields that
    came back empty."""
    required = REQUIRED_FIELDS.get(document_type, ())
    out = []
    for name in FIELD_NAMES:
        f = fields.get(name)
        if f is None:
            continue
        if f["ai_confidence"] == "low" or (name in required and not f["ai_value"]):
            out.append(name)
    return out


def missing_required(values: dict[str, str | None], document_type: str) -> list[str]:
    missing = [n for n in REQUIRED_FIELDS.get(document_type, ()) if not values.get(n)]
    if "signature_present" in REQUIRED_FIELDS.get(document_type, ()) and values.get("signature_present") == "no":
        missing.append("signature_present")
    return sorted(set(missing), key=FIELD_NAMES.index)


# --- Human decisions -------------------------------------------------------------
def approve(
    conn,
    doc_id: int,
    reviewer: str,
    values: dict[str, str | None],
    confirmed: set[str],
    document_type: str,
) -> None:
    """Record a human's approval of the transcription.

    Approval means "the fields match the document", not "the prescription is
    valid": that judgment stays with the pharmacist.
    """
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise WorkflowError("Enter your name before approving.")
    doc = get_document(conn, doc_id)
    if doc["status"] != "needs_review":
        raise WorkflowError(f"document {doc_id} is {doc['status']}, not awaiting review")
    if document_type not in DOCUMENT_TYPES:
        raise WorkflowError(f"unknown document type {document_type!r}")

    fields = get_fields(conn, doc_id)
    unconfirmed = [n for n in needs_attention(fields, document_type) if n not in confirmed]
    if unconfirmed:
        labels = ", ".join(FIELDS[n] for n in unconfirmed)
        raise WorkflowError(f"Check and tick these flagged fields before approving: {labels}")

    clean: dict[str, str | None] = {}
    for name in FIELD_NAMES:
        v = (values.get(name) or "").strip() or None
        if v is not None and name in ENUM_FIELDS and v not in ENUM_FIELDS[name]:
            raise WorkflowError(f"{FIELDS[name]} must be one of: {', '.join(ENUM_FIELDS[name])}")
        clean[name] = v
    warnings = real_data_warnings(clean, strict=True)
    if warnings:
        raise WorkflowError(
            "This prototype only stores synthetic identifiers. Fix the misread value or reject the fax: "
            + "; ".join(warnings)
        )

    actor = f"user:{reviewer}"
    if document_type != doc["document_type"]:
        audit(conn, actor, "edit", doc_id, "document_type", doc["document_type"], document_type)
    for name in FIELD_NAMES:
        before = fields[name]["ai_value"]
        if clean[name] != before:
            audit(conn, actor, "edit", doc_id, name, before, clean[name])
        elif name in confirmed:
            audit(conn, actor, "confirm", doc_id, name, before, clean[name])
        conn.execute(
            "UPDATE fields SET final_value=? WHERE document_id=? AND name=?", (clean[name], doc_id, name)
        )
    missing = missing_required(clean, document_type)
    conn.execute(
        "UPDATE documents SET status='approved', document_type=?, status_note=? WHERE id=?",
        (document_type, ("Incomplete: " + ", ".join(SHORT_LABELS[n] for n in missing)) if missing else None, doc_id),
    )
    audit(conn, actor, "approve", doc_id, note=f"missing: {', '.join(missing)}" if missing else None)
    timing.finish(conn, doc_id, "review", reviewer)
    conn.commit()


def reject(conn, doc_id: int, reviewer: str, reason: str) -> None:
    reviewer, reason = (reviewer or "").strip(), (reason or "").strip()
    if not reviewer or not reason:
        raise WorkflowError("A name and a reason are required to reject.")
    doc = get_document(conn, doc_id)
    if doc["status"] != "needs_review":
        raise WorkflowError(f"document {doc_id} is {doc['status']}, not awaiting review")
    conn.execute("UPDATE documents SET status='rejected', status_note=? WHERE id=?", (reason, doc_id))
    audit(conn, f"user:{reviewer}", "reject", doc_id, note=reason)
    timing.finish(conn, doc_id, "review", reviewer)
    conn.commit()


def mark_entered(conn, doc_id: int, user: str, on_hold: bool = False) -> None:
    """A person says they've typed this approved fax into Kroll.

    An incomplete fax can only be recorded as entered *on hold* (waiting for
    the prescriber), so it is never counted as done by mistake.
    """
    user = (user or "").strip()
    if not user:
        raise WorkflowError("Enter your name before marking it entered.")
    doc = get_document(conn, doc_id)
    if doc["status"] != "approved":
        raise WorkflowError("Only approved faxes can be entered in Kroll.")
    if doc["entered_at"]:
        raise WorkflowError(f"Already marked entered by {doc['entered_by']}.")
    final = {n: r["final_value"] for n, r in get_fields(conn, doc_id).items()}
    missing = missing_required(final, doc["document_type"])
    if missing and not on_hold:
        raise WorkflowError(
            "This fax is incomplete (" + ", ".join(SHORT_LABELS[n] for n in missing) + "). "
            "Record it as entered on hold, waiting for the prescriber."
        )
    if on_hold and not missing:
        raise WorkflowError("Nothing is missing on this fax, so it doesn't need to be on hold.")
    conn.execute(
        "UPDATE documents SET entered_at=?, entered_by=?, entered_on_hold=? WHERE id=?",
        (stamp(), user, 1 if on_hold else 0, doc_id),
    )
    timing.finish(conn, doc_id, "entry", user)
    audit(conn, f"user:{user}", "entered_kroll_on_hold" if on_hold else "entered_kroll", doc_id,
          note=("waiting for: " + ", ".join(SHORT_LABELS[n] for n in missing)) if on_hold else None)
    conn.commit()


def hold_state(conn, doc) -> dict:
    """Where an on-hold fax stands: waiting, reply received, or resolved."""
    if not doc["entered_on_hold"]:
        return {"state": None}
    if doc["hold_resolved_at"]:
        return {"state": "resolved"}
    answered = [r for r in followups.for_document(conn, doc["id"])
                if r["kind"] == "missing_info" and r["status"] == "answered"]
    if answered:
        return {"state": "reply_received", "request": answered[-1]}
    return {"state": "waiting"}


def reply_values(conn, doc, state: dict) -> dict:
    """Values for the missing fields as approved on the clinic's reply fax, if any."""
    req = state.get("request")
    if not req or not req["answer_document_id"]:
        return {}
    reply = conn.execute("SELECT * FROM documents WHERE id=?", (req["answer_document_id"],)).fetchone()
    if reply is None or reply["status"] != "approved":
        return {}
    return {n: r["final_value"] for n, r in get_fields(conn, reply["id"]).items() if r["final_value"]}


def resolve_hold(conn, doc_id: int, user: str, values: dict[str, str | None], source: str,
                 phone_note: str = "") -> None:
    """Record the missing details the prescriber sent, and that Kroll was updated.

    The missing values pass through a person here, like any other field: they
    are typed (or prefilled from the *approved* reply fax), validated, saved as
    the fax's final values and audited as edits. The source must be an
    approved reply fax or an explicit phone confirmation with a note.
    """
    user = (user or "").strip()
    if not user:
        raise WorkflowError("Sign in first.")
    doc = get_document(conn, doc_id)
    st = hold_state(conn, doc)
    if st["state"] == "resolved":
        raise WorkflowError(f"Already updated by {doc['hold_resolved_by']}.")
    if st["state"] != "reply_received":
        raise WorkflowError("Mark the prescriber's reply as received in Follow-ups first.")
    req = st["request"]
    if source == "fax":
        if not req["answer_document_id"]:
            raise WorkflowError("No reply fax is linked to this follow-up. Use 'Confirmed by phone' or link the fax.")
        reply = get_document(conn, req["answer_document_id"])
        if reply["status"] != "approved":
            raise WorkflowError(f"Approve the reply fax #{reply['id']} first, so its values are checked.")
        where = f"reply fax #{reply['id']}"
    elif source == "phone":
        phone_note = (phone_note or "").strip()
        if not phone_note:
            raise WorkflowError("Say who confirmed it by phone (e.g. 'Clinic nurse, 10:40').")
        where = f"phone: {phone_note}"
    else:
        raise WorkflowError("Choose where the details came from.")

    fields = get_fields(conn, doc_id)
    final = {n: r["final_value"] for n, r in fields.items()}
    missing = missing_required(final, doc["document_type"])
    merged = dict(final)
    for n in missing:
        v = (values.get(n) or "").strip() or None
        if v is not None and n in ENUM_FIELDS and v not in ENUM_FIELDS[n]:
            raise WorkflowError(f"{SHORT_LABELS[n]} must be one of: {', '.join(ENUM_FIELDS[n])}")
        merged[n] = v
    still = missing_required(merged, doc["document_type"])
    if still:
        raise WorkflowError("Still missing: " + ", ".join(SHORT_LABELS[n] for n in still) + ".")
    warnings = real_data_warnings(merged, strict=True)
    if warnings:
        raise WorkflowError("This prototype only stores synthetic identifiers: " + "; ".join(warnings))

    actor = f"user:{user}"
    for n in missing:
        audit(conn, actor, "edit", doc_id, n, final.get(n), merged[n], note=f"from {where}")
        conn.execute("UPDATE fields SET final_value=? WHERE document_id=? AND name=?", (merged[n], doc_id, n))
    note = f"Missing details received ({where}); Kroll updated"
    conn.execute(
        "UPDATE documents SET hold_resolved_at=?, hold_resolved_by=?, status_note=? WHERE id=?",
        (stamp(), user, note, doc_id),
    )
    audit(conn, actor, "hold_resolved", doc_id, note=f"follow-up #{req['id']}; {where}")
    conn.commit()


def draft_missing_info_fax(conn, doc_id: int, reviewer: str) -> int:
    """Create a template-based draft asking the prescriber for missing items,
    and open a follow-up so it is tracked until the clinic answers.

    The fax number comes from the page, or from the directory if the page has
    none. The draft is stored for a person to read and send through their own
    fax system. This prototype cannot send it.
    """
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise WorkflowError("Enter your name before drafting.")
    doc = get_document(conn, doc_id)
    if doc["status"] != "approved":
        raise WorkflowError("Approve the transcription first so the draft uses checked values.")
    final = {n: r["final_value"] for n, r in get_fields(conn, doc_id).items()}
    missing = missing_required(final, doc["document_type"])
    if not missing:
        raise WorkflowError("Nothing is missing on this document.")
    if any(r["status"] in followups.OPEN for r in followups.for_document(conn, doc_id) if r["kind"] == "missing_info"):
        raise WorkflowError("A follow-up for this fax is already open. See Follow-ups.")

    entry = directory.find(conn, final.get("prescriber_registration_no"), final.get("prescriber_name"),
                           final.get("clinic_name"))
    fax, fax_note = final.get("prescriber_fax"), "from the fax"
    if not fax and entry is not None and entry["fax"]:
        fax = entry["fax"]
        fax_note = f"from directory, confirmed by {entry['confirmed_by']} on {entry['confirmed_at'][:10]}"
    clinic = final.get("clinic_name") or (entry["clinic_name"] if entry is not None else None)

    s = get_settings(conn)
    letterhead = " | ".join(x for x in (
        s["pharmacy_name"] or "(pharmacy name: set in Settings)",
        f"Tel {s['pharmacy_phone']}" if s["pharmacy_phone"] else "",
        f"Fax {s['pharmacy_fax']}" if s["pharmacy_fax"] else "",
    ) if x)
    items = "\n".join(f"  [ ] {SHORT_LABELS[n]}" for n in missing)
    body = (
        f"FROM: {letterhead}\n"
        f"TO: {final.get('prescriber_name') or 'Prescriber'}"
        f"  {clinic or ''}  FAX: {fax or '(enter fax)'}\n"
        f"RE: Prescription for {final.get('patient_name') or '(patient)'}"
        f" - {final.get('drug_name') or '(medication)'}"
        f"{' dated ' + final['date_written'] if final.get('date_written') else ''}\n\n"
        "We received the above prescription but cannot process it until the following "
        "information is provided. Please complete and fax back"
        f"{' to ' + s['pharmacy_fax'] if s['pharmacy_fax'] else ''}:\n\n"
        f"{items}\n\n"
        "Thank you.\n"
        f"Prepared by: {reviewer} (pharmacy staff) - review before sending\n"
    )
    cur = conn.execute(
        "INSERT INTO drafts (document_id, kind, body, created_by) VALUES (?, 'missing_info_fax', ?, ?)",
        (doc_id, body, reviewer),
    )
    draft_id = cur.lastrowid
    audit(conn, f"user:{reviewer}", "draft_created", doc_id, note=f"draft {draft_id}; fax number {fax_note}" if fax else f"draft {draft_id}; no fax number")
    followups.open_missing_info(
        conn, doc_id, draft_id, reviewer, final, [SHORT_LABELS[n] for n in missing], fax,
        entry["id"] if entry is not None else None,
    )
    conn.commit()
    return draft_id
