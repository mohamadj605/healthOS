"""Named accounts, roles and sign-in sessions.

Roles (what each can open is enforced in app.py with `ROLE_PAGES`):
- technician: inbox, review, Kroll entry, follow-ups, directory
- pharmacist: everything a technician can, plus the audit log
- owner: everything, plus settings, the owner report and user accounts

Passwords are stored as salted PBKDF2-SHA256 hashes. Sessions are random
tokens in an HttpOnly, SameSite=Strict cookie and expire after a shift.
Every sign-in, failed sign-in and account change is audited.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from .clock import now, stamp
from .db import audit

ROLES = ("technician", "pharmacist", "owner")
ROLE_LABELS = {"technician": "Technician", "pharmacist": "Pharmacist", "owner": "Owner"}
SESSION_HOURS = 12
MAX_FAILED = 5  # failed sign-ins per username before a lockout
LOCKOUT_MINUTES = 15
MIN_PASSWORD = 8
_ITERATIONS = 240_000
_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,30}$")


class AuthError(ValueError):
    pass


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check.hex(), digest)


def has_users(conn) -> bool:
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def get_user(conn, user_id: int):
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        raise AuthError(f"No user #{user_id}.")
    return row


def list_users(conn):
    return conn.execute("SELECT * FROM users ORDER BY active DESC, role DESC, username").fetchall()


def _check_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Passwords need at least {MIN_PASSWORD} characters.")


def create_user(conn, actor: str, username: str, display_name: str, role: str, password: str) -> int:
    username = (username or "").strip().lower()
    display_name = (display_name or "").strip()
    if not _USERNAME_RE.match(username):
        raise AuthError("Usernames are 2–31 lowercase letters, numbers, dots, dashes or underscores.")
    if not display_name:
        raise AuthError("Enter the person's name as it should appear in the audit log.")
    if role not in ROLES:
        raise AuthError("Choose a role.")
    _check_password(password)
    if conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        raise AuthError(f"The username {username} is taken.")
    cur = conn.execute(
        "INSERT INTO users (username, display_name, role, password_hash, created_at) VALUES (?,?,?,?,?)",
        (username, display_name, role, hash_password(password), stamp()),
    )
    audit(conn, actor, "user_created", note=f"{username} ({display_name}) as {role}")
    conn.commit()
    return cur.lastrowid


def _owners_left(conn, excluding: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='owner' AND active=1 AND id != ?", (excluding,)
    ).fetchone()[0]


def set_role(conn, actor: str, user_id: int, role: str) -> None:
    u = get_user(conn, user_id)
    if role not in ROLES:
        raise AuthError("Choose a role.")
    if u["role"] == role:
        return
    if u["role"] == "owner" and not _owners_left(conn, user_id):
        raise AuthError("Keep at least one active owner account.")
    conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    audit(conn, actor, "user_role_changed", field="role", before=u["role"], after=role, note=u["username"])
    conn.commit()


def set_active(conn, actor: str, user_id: int, active: bool) -> None:
    u = get_user(conn, user_id)
    if not active and u["role"] == "owner" and not _owners_left(conn, user_id):
        raise AuthError("Keep at least one active owner account.")
    conn.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))
    if not active:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    audit(conn, actor, "user_reactivated" if active else "user_deactivated", note=u["username"])
    conn.commit()


def set_password(conn, actor: str, user_id: int, password: str) -> None:
    _check_password(password)
    u = get_user(conn, user_id)
    conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), user_id))
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    audit(conn, actor, "password_changed", note=u["username"])
    conn.commit()


def change_own_password(conn, user, current: str, new: str) -> None:
    if not verify_password(current or "", user["password_hash"]):
        raise AuthError("Your current password is not right.")
    set_password(conn, f"user:{user['username']}", user["id"], new)


def _recent_failures(conn, username: str) -> int:
    since = stamp(now() - timedelta(minutes=LOCKOUT_MINUTES))
    last_ok = conn.execute(
        "SELECT MAX(id) FROM audit_log WHERE action='login' AND note=?", (username,)
    ).fetchone()[0] or 0
    return conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='login_failed' AND note=? AND at >= ? AND id > ?",
        (username, since, last_ok),
    ).fetchone()[0]


def login(conn, username: str, password: str) -> str:
    """Return a new session token, or raise AuthError."""
    username = (username or "").strip().lower()
    if _recent_failures(conn, username) >= MAX_FAILED:
        raise AuthError(f"Too many failed sign-ins. Try again in {LOCKOUT_MINUTES} minutes, or ask the owner.")
    u = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if u is None or not u["active"] or not verify_password(password or "", u["password_hash"]):
        audit(conn, "system", "login_failed", note=username or "(blank)")
        conn.commit()
        raise AuthError("Username or password is not right.")
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (_token_hash(token), u["id"], stamp(), stamp(now() + timedelta(hours=SESSION_HOURS))),
    )
    audit(conn, f"user:{u['username']}", "login", note=u["username"])
    conn.commit()
    return token


def _token_hash(token: str) -> str:
    # Store only a hash, so a copied database file doesn't hold live sessions.
    return hashlib.sha256(token.encode()).hexdigest()


def user_for_token(conn, token: str | None):
    if not token:
        return None
    return conn.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash=? AND s.expires_at > ? AND u.active=1",
        (_token_hash(token), stamp()),
    ).fetchone()


def logout(conn, token: str | None) -> None:
    user = user_for_token(conn, token)
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
    if user is not None:
        audit(conn, f"user:{user['username']}", "logout", note=user["username"])
    conn.commit()
