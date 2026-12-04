"""The review workflow: ingest -> extract (draft) -> human approves or rejects.

Every state change goes through this module and writes to audit_log.
There is deliberately no function that sends, submits or exports anything.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from . import config
from .db import audit
from .schema import DOCUMENT_TYPES, ENUM_FIELDS, FIELD_NAMES, FIELDS, REQUIRED_FIELDS, real_data_warnings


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
    manifest = json.loads(manifest_path.read_text())["files"]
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
            "INSERT OR IGNORE INTO documents (filename, sha256) VALUES (?, ?)", (path.name, digest)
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
        (document_type, ("Incomplete: " + ", ".join(missing)) if missing else None, doc_id),
    )
    audit(conn, actor, "approve", doc_id, note=f"missing: {', '.join(missing)}" if missing else None)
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
    conn.commit()


def draft_missing_info_fax(conn, doc_id: int, reviewer: str) -> int:
    """Create a template-based draft asking the prescriber for missing items.

    The draft is stored for a human to read and send through their own fax
    system. This prototype cannot send it.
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
    items = "\n".join(f"  [ ] {FIELDS[n]}" for n in missing)
    body = (
        f"TO: {final.get('prescriber_name') or 'Prescriber'}"
        f"  {final.get('clinic_name') or ''}  FAX: {final.get('prescriber_fax') or '(enter fax)'}\n"
        f"RE: Prescription for {final.get('patient_name') or '(patient)'}"
        f" - {final.get('drug_name') or '(medication)'}"
        f"{' dated ' + final['date_written'] if final.get('date_written') else ''}\n\n"
        "We received the above prescription but cannot process it until the following\n"
        "information is provided. Please complete and fax back:\n\n"
        f"{items}\n\n"
        "Thank you.\n"
        f"Prepared by: {reviewer} (pharmacy staff) - review before sending\n"
    )
    cur = conn.execute(
        "INSERT INTO drafts (document_id, kind, body, created_by) VALUES (?, 'missing_info_fax', ?, ?)",
        (doc_id, body, reviewer),
    )
    audit(conn, f"user:{reviewer}", "draft_created", doc_id, note=f"draft {cur.lastrowid}")
    conn.commit()
    return cur.lastrowid
