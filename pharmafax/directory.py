"""Prescriber and clinic directory.

Entries are only ever added or changed by a named person clicking a button.
The app suggests entries from approved faxes, and fills fax numbers into
follow-up drafts from here, but it never overwrites an entry on its own.
"""

from __future__ import annotations

import re

from .clock import stamp
from .db import audit
from .schema import is_fake_phone

COLUMNS = ("name", "registration_no", "clinic_name", "phone", "fax")
LABELS = {
    "name": "Prescriber name",
    "registration_no": "Registration no.",
    "clinic_name": "Clinic",
    "phone": "Phone",
    "fax": "Fax",
}


class DirectoryError(ValueError):
    pass


def normalize_name(name: str | None) -> str:
    """'Dr. Jane  Q. Smith' -> 'jane q smith', for matching only."""
    s = re.sub(r"[^a-z ]", " ", (name or "").lower())
    words = [w for w in s.split() if w not in ("dr", "md", "np")]
    return " ".join(words)


def get(conn, prescriber_id: int):
    row = conn.execute("SELECT * FROM prescribers WHERE id=?", (prescriber_id,)).fetchone()
    if row is None:
        raise DirectoryError(f"No directory entry #{prescriber_id}.")
    return row


def find(conn, registration_no: str | None = None, name: str | None = None, clinic: str | None = None):
    """The directory entry for a prescriber, or None.

    Deliberately strict, because a wrong match sends a patient's details to
    the wrong clinic:
    - registration no. on the page: match on it only, never on the name;
    - otherwise name plus clinic, when the page names a clinic;
    - otherwise name alone, only if exactly one entry has that name.
    """
    reg = (registration_no or "").strip()
    if reg:
        return conn.execute("SELECT * FROM prescribers WHERE registration_no=?", (reg,)).fetchone()
    key = normalize_name(name)
    if not key:
        return None
    same_name = [r for r in conn.execute("SELECT * FROM prescribers ORDER BY id") if normalize_name(r["name"]) == key]
    clinic_key = normalize_name(clinic)
    if clinic_key:
        same_name = [r for r in same_name if normalize_name(r["clinic_name"]) == clinic_key]
    return same_name[0] if len(same_name) == 1 else None


def search(conn, q: str = ""):
    rows = conn.execute("SELECT * FROM prescribers ORDER BY name COLLATE NOCASE").fetchall()
    q = (q or "").strip().lower()
    if not q:
        return rows
    return [r for r in rows if q in " ".join(str(r[c] or "") for c in COLUMNS).lower()]


def _clean(data: dict) -> dict:
    clean = {c: ((data.get(c) or "").strip() or None) for c in COLUMNS}
    if not clean["name"]:
        raise DirectoryError("A prescriber name is required.")
    for c in ("phone", "fax"):
        if not is_fake_phone(clean[c]):
            raise DirectoryError(
                f"{LABELS[c]} must be a fictional ###-555-01## number in this synthetic-data prototype."
            )
    return clean


def add(conn, user: str, data: dict, source_doc_id: int | None = None) -> int:
    user = (user or "").strip()
    if not user:
        raise DirectoryError("Enter your name to add to the directory.")
    clean = _clean(data)
    if clean["registration_no"] and find(conn, registration_no=clean["registration_no"]) is not None:
        raise DirectoryError(f"Registration no. {clean['registration_no']} is already in the directory.")
    cur = conn.execute(
        "INSERT INTO prescribers (name, registration_no, clinic_name, phone, fax, confirmed_by, confirmed_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (*[clean[c] for c in COLUMNS], user, stamp()),
    )
    saved = "; ".join(f"{LABELS[c]}: {clean[c]}" for c in COLUMNS if clean[c])
    audit(conn, f"user:{user}", "directory_add", source_doc_id, note=f"prescriber #{cur.lastrowid}: {saved}")
    conn.commit()
    return cur.lastrowid


def update(conn, prescriber_id: int, user: str, data: dict) -> list[str]:
    user = (user or "").strip()
    if not user:
        raise DirectoryError("Enter your name to edit the directory.")
    row = get(conn, prescriber_id)
    clean = _clean(data)
    if clean["registration_no"]:
        other = find(conn, registration_no=clean["registration_no"])
        if other and other["id"] != prescriber_id:
            raise DirectoryError(f"Registration no. {clean['registration_no']} belongs to another entry.")
    changed = [c for c in COLUMNS if clean[c] != row[c]]
    for c in changed:
        audit(conn, f"user:{user}", "directory_edit", field=c, before=row[c], after=clean[c],
              note=f"prescriber #{prescriber_id}")
    if changed:
        conn.execute(
            "UPDATE prescribers SET name=?, registration_no=?, clinic_name=?, phone=?, fax=?,"
            " confirmed_by=?, confirmed_at=? WHERE id=?",
            (*[clean[c] for c in COLUMNS], user, stamp(), prescriber_id),
        )
    conn.commit()
    return changed


def from_final_values(final: dict) -> dict:
    """Directory fields as written on an approved fax."""
    return {
        "name": final.get("prescriber_name"),
        "registration_no": final.get("prescriber_registration_no"),
        "clinic_name": final.get("clinic_name"),
        "phone": final.get("prescriber_phone"),
        "fax": final.get("prescriber_fax"),
    }


def compare(conn, final: dict) -> dict:
    """How an approved fax's prescriber relates to the directory.

    Returns {"entry": row or None, "suggest": dict or None, "mismatches": [(col, page, directory)]}.
    "suggest" is set when the prescriber isn't in the directory yet.
    """
    page = from_final_values(final)
    if not page["name"]:
        return {"entry": None, "suggest": None, "mismatches": []}
    entry = find(conn, page["registration_no"], page["name"], page["clinic_name"])
    if entry is None:
        return {"entry": None, "suggest": page, "mismatches": []}
    mismatches = [
        (c, page[c], entry[c]) for c in ("clinic_name", "phone", "fax") if page[c] and entry[c] and page[c] != entry[c]
    ]
    return {"entry": entry, "suggest": None, "mismatches": mismatches}
