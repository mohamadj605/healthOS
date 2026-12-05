"""SQLite storage. Swap for Postgres in a Canadian region before any real pilot."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY,
    filename      TEXT NOT NULL UNIQUE,
    sha256        TEXT NOT NULL,
    received_at   TEXT NOT NULL DEFAULT (datetime('now')),
    status        TEXT NOT NULL DEFAULT 'new'
                  CHECK (status IN ('new', 'needs_review', 'approved', 'rejected', 'blocked')),
    document_type TEXT,
    extractor     TEXT,
    status_note   TEXT
);

-- One row per field per document. ai_* columns are what the extractor said
-- and are never overwritten; final_value is what the human approved.
CREATE TABLE IF NOT EXISTS fields (
    document_id    INTEGER NOT NULL REFERENCES documents(id),
    name           TEXT NOT NULL,
    ai_value       TEXT,
    ai_source_text TEXT,
    ai_confidence  TEXT NOT NULL,
    final_value    TEXT,
    PRIMARY KEY (document_id, name)
);

-- Outgoing drafts (e.g. "missing information" fax to a prescriber).
-- This prototype has no way to send them.
CREATE TABLE IF NOT EXISTS drafts (
    id          INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    kind        TEXT NOT NULL,
    body        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft')),
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Append-only record of who did what. Never update or delete rows.
CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL DEFAULT (datetime('now')),
    actor       TEXT NOT NULL,
    document_id INTEGER REFERENCES documents(id),
    action      TEXT NOT NULL,
    field       TEXT,
    before      TEXT,
    after       TEXT,
    note        TEXT
);

-- Pharmacy settings (name, fax, the owner's own baseline time per fax, ...).
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- How long people spend on each fax. phase: review (open -> approve/reject)
-- or entry (approved -> "Entered in Kroll"). Rows with ended_at NULL were
-- abandoned (page closed) and are ignored in totals.
CREATE TABLE IF NOT EXISTS work_timings (
    id          INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    phase       TEXT NOT NULL CHECK (phase IN ('review', 'entry')),
    user        TEXT,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    seconds     INTEGER
);

-- Prescribers and clinics, added only when a staff member confirms.
CREATE TABLE IF NOT EXISTS prescribers (
    id               INTEGER PRIMARY KEY,
    name             TEXT NOT NULL,
    registration_no  TEXT,
    clinic_name      TEXT,
    phone            TEXT,
    fax              TEXT,
    confirmed_by     TEXT NOT NULL,
    confirmed_at     TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS prescribers_reg ON prescribers(registration_no) WHERE registration_no IS NOT NULL;

-- Follow-ups owed by clinics. Status changes only when a person clicks.
CREATE TABLE IF NOT EXISTS requests (
    id                 INTEGER PRIMARY KEY,
    kind               TEXT NOT NULL CHECK (kind IN ('missing_info', 'refill_request')),
    document_id        INTEGER REFERENCES documents(id),
    draft_id           INTEGER REFERENCES drafts(id),
    prescriber_id      INTEGER REFERENCES prescribers(id),
    prescriber_name    TEXT,
    prescriber_fax     TEXT,
    patient_name       TEXT,
    drug_name          TEXT,
    detail             TEXT,
    status             TEXT NOT NULL DEFAULT 'drafted'
                       CHECK (status IN ('drafted', 'faxed', 'answered', 'closed_no_reply')),
    created_by         TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    faxed_by           TEXT,
    faxed_at           TEXT,
    closed_by          TEXT,
    closed_at          TEXT,
    answer_document_id INTEGER REFERENCES documents(id)
);

-- Named accounts. Never deleted, only deactivated, so the audit log's
-- "user:<username>" always points at someone.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('technician', 'pharmacist', 'owner')),
    password_hash TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);

-- Sign-in sessions. Only a hash of the cookie token is stored.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


# Columns added after the first release. CREATE TABLE IF NOT EXISTS doesn't
# add columns to an existing database, so add them here.
_ADDED_COLUMNS = {
    "documents": {
        "entered_at": "TEXT",
        "entered_by": "TEXT",
        "entered_on_hold": "INTEGER NOT NULL DEFAULT 0",
        # Set when the missing details arrived and Kroll was updated.
        "hold_resolved_at": "TEXT",
        "hold_resolved_by": "TEXT",
        # Demo history only: an archived record that reuses another fax's image.
        "source_file": "TEXT",
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, cols in _ADDED_COLUMNS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, kind in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    conn.commit()


def audit(conn, actor, action, document_id=None, field=None, before=None, after=None, note=None) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor, document_id, action, field, before, after, note) VALUES (?,?,?,?,?,?,?)",
        (actor, document_id, action, field, before, after, note),
    )
