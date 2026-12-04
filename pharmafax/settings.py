"""Pharmacy settings: letterhead details and the owner's own baseline."""

from __future__ import annotations

from .db import audit

# key -> (label, help text)
SETTINGS = {
    "pharmacy_name": ("Pharmacy name", "Shown on drafts and printed sheets."),
    "pharmacy_phone": ("Pharmacy phone", ""),
    "pharmacy_fax": ("Pharmacy fax", "Clinics fax replies to this number."),
    "baseline_seconds": (
        "Your baseline: time per fax today (minutes:seconds, e.g. 4:00)",
        "How long a fax takes your staff now, from pickup to entered in Kroll. Measure it during the "
        "observation visit. Time saved is always shown against this number, never an industry average.",
    ),
    "idle_cap_seconds": (
        "Idle cap (seconds)",
        "If someone leaves a fax open, time beyond this isn't counted. Default 600 (10 minutes).",
    ),
}
DEFAULTS = {"pharmacy_name": "", "pharmacy_phone": "", "pharmacy_fax": "", "baseline_seconds": "", "idle_cap_seconds": "600"}
_INT_RANGES = {"baseline_seconds": (10, 3600), "idle_cap_seconds": (60, 7200)}


class SettingsError(ValueError):
    pass


def get_settings(conn) -> dict[str, str]:
    values = dict(DEFAULTS)
    values.update({r["key"]: r["value"] or "" for r in conn.execute("SELECT key, value FROM settings")})
    return values


def get_int(conn, key: str) -> int | None:
    value = get_settings(conn).get(key, "")
    return int(value) if str(value).strip().isdigit() else None


def save_settings(conn, user: str, values: dict[str, str]) -> list[str]:
    user = (user or "").strip()
    if not user:
        raise SettingsError("Enter your name to save settings.")
    clean = {}
    for key in SETTINGS:
        v = (values.get(key) or "").strip()
        if key == "baseline_seconds" and ":" in v:
            m, _, sec = v.partition(":")
            if m.strip().isdigit() and sec.strip().isdigit() and int(sec) < 60:
                v = str(int(m) * 60 + int(sec))
        if key in _INT_RANGES and v:
            lo, hi = _INT_RANGES[key]
            if not v.isdigit() or not lo <= int(v) <= hi:
                raise SettingsError(f"{SETTINGS[key][0]} must be a whole number from {lo} to {hi}.")
        clean[key] = v
    current = get_settings(conn)
    changed = []
    for key, v in clean.items():
        if v != current.get(key, ""):
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, v))
            audit(conn, f"user:{user}", "settings_change", field=key, before=current.get(key) or None, after=v or None)
            changed.append(key)
    conn.commit()
    return changed
