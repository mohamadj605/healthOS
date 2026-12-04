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
    return conn


def audit(conn, actor, action, document_id=None, field=None, before=None, after=None, note=None) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor, document_id, action, field, before, after, note) VALUES (?,?,?,?,?,?,?)",
        (actor, document_id, action, field, before, after, note),
    )
