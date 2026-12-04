"""Field definitions for incoming pharmacy faxes.

This is the single source of truth for which fields exist, which are required
per document type, and the JSON schema the extractor must return.
"""

from __future__ import annotations

import re

DOCUMENT_TYPES = ("new_prescription", "refill_authorization_response", "other")

# name -> plain-English label shown to the reviewer
FIELDS: dict[str, str] = {
    "patient_name": "Patient name",
    "patient_dob": "Patient date of birth (YYYY-MM-DD)",
    "patient_health_card": "Health card number",
    "patient_phone": "Patient phone",
    "prescriber_name": "Prescriber name",
    "prescriber_registration_no": "Prescriber registration no.",
    "prescriber_phone": "Prescriber phone",
    "prescriber_fax": "Prescriber fax",
    "clinic_name": "Clinic name",
    "drug_name": "Drug name (as written)",
    "strength": "Strength (as written)",
    "dosage_form": "Dosage form (as written)",
    "directions": "Directions / sig (as written)",
    "quantity": "Quantity",
    "refills": "Refills",
    "date_written": "Date written (YYYY-MM-DD)",
    "refill_decision": "Refill decision (approved / denied)",
    "signature_present": "Prescriber signature present (yes / no)",
}

FIELD_NAMES = tuple(FIELDS)

# Labels without the format hints, for notes, lists and the Kroll panel.
SHORT_LABELS = {n: re.sub(r" \((as written|YYYY-MM-DD|approved / denied|yes / no)\)", "", label) for n, label in FIELDS.items()}
SHORT_LABELS["signature_present"] = "Prescriber signature"

# How fields are grouped on the review screen.
FIELD_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Patient", ("patient_name", "patient_dob", "patient_health_card", "patient_phone")),
    ("Medication (as written)", ("drug_name", "strength", "dosage_form", "directions", "quantity", "refills", "date_written")),
    ("Prescriber", ("prescriber_name", "prescriber_registration_no", "clinic_name", "prescriber_phone", "prescriber_fax", "signature_present")),
    ("Refill response", ("refill_decision",)),
)
assert sorted(n for _, names in FIELD_GROUPS for n in names) == sorted(FIELDS)

# Order fields appear in the Kroll entry panel, so staff can copy them top to
# bottom while typing. This order is an assumption: check it against how
# technicians actually enter a prescription (observe steps only, never screens).
KROLL_ENTRY_ORDER: tuple[str, ...] = (
    "patient_name", "patient_dob", "patient_health_card",
    "prescriber_name", "prescriber_registration_no",
    "drug_name", "strength", "dosage_form", "directions", "quantity", "refills", "date_written",
    "refill_decision",
)
assert set(KROLL_ENTRY_ORDER) <= set(FIELDS)

DOCUMENT_TYPE_LABELS = {
    "new_prescription": "New prescription",
    "refill_authorization_response": "Refill response",
    "other": "Other",
}

# Fields a document of each type must have before it is complete. These are
# administrative completeness checks (is the paperwork filled in), not
# clinical checks.
REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "new_prescription": (
        "patient_name",
        "patient_dob",
        "drug_name",
        "strength",
        "directions",
        "quantity",
        "prescriber_name",
        "prescriber_registration_no",
        "date_written",
        "signature_present",
    ),
    "refill_authorization_response": (
        "patient_name",
        "drug_name",
        "refill_decision",
        "prescriber_name",
        "signature_present",
    ),
    "other": (),
}

ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "refill_decision": ("approved", "denied"),
    "signature_present": ("yes", "no"),
}

# --- Synthetic-data guards -------------------------------------------------
# Every synthetic health card number uses this obviously fake format. Real
# Ontario health card numbers are 10 digits plus an optional version code and
# will never match it.
FAKE_HEALTH_CARD_RE = re.compile(r"^FAKE-\d{4}-\d{3}-\d{3}$")
# 555-01xx is reserved for fictional use in North American numbering.
FAKE_PHONE_RE = re.compile(r"^\d{3}-555-01\d{2}$")


def is_fake_health_card(value: str | None) -> bool:
    return value is None or bool(FAKE_HEALTH_CARD_RE.match(value.strip()))


def is_fake_phone(value: str | None) -> bool:
    return value is None or bool(FAKE_PHONE_RE.match(value.strip()))


# Ontario health card: 10 digits, optionally spaced/dashed, optional 2-letter version code.
REAL_ONTARIO_HEALTH_CARD_RE = re.compile(r"^\d{4}[\s-]?\d{3}[\s-]?\d{3}(?:[\s-]?[A-Za-z]{2})?$")


def real_data_warnings(fields: dict[str, str | None], strict: bool = True) -> list[str]:
    """Return reasons a document may contain real patient data.

    strict=False (used right after extraction) only looks for positive signs of
    real data, so an ordinary misread of a synthetic value doesn't block it.
    strict=True (used when a human approves) requires every identifier to be in
    the synthetic format.
    """
    problems = []
    hc = (fields.get("patient_health_card") or "").strip()
    if hc and REAL_ONTARIO_HEALTH_CARD_RE.match(hc):
        problems.append("health card number looks like a real Ontario health card number")
    if not strict:
        return problems
    if hc and not is_fake_health_card(hc) and not problems:
        problems.append("health card number is not in the synthetic FAKE-####-###-### format")
    for name in ("patient_phone", "prescriber_phone", "prescriber_fax"):
        if not is_fake_phone(fields.get(name)):
            problems.append(f"{FIELDS[name].lower()} is not a fictional ###-555-01## number")
    return problems


# --- JSON schema for structured output ------------------------------------
def _nullable_string(enum: tuple[str, ...] | None = None) -> dict:
    string_schema: dict = {"type": "string"}
    if enum:
        string_schema["enum"] = list(enum)
    return {"anyOf": [string_schema, {"type": "null"}]}


def _field_schema(name: str) -> dict:
    return {
        "type": "object",
        "properties": {
            "value": _nullable_string(ENUM_FIELDS.get(name)),
            "source_text": _nullable_string(),
            "confidence": {"type": "string", "enum": ["high", "low"]},
        },
        "required": ["value", "source_text", "confidence"],
        "additionalProperties": False,
    }


def extraction_json_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "document_type": {"type": "string", "enum": list(DOCUMENT_TYPES)},
            "fields": {
                "type": "object",
                "properties": {name: _field_schema(name) for name in FIELD_NAMES},
                "required": list(FIELD_NAMES),
                "additionalProperties": False,
            },
        },
        "required": ["document_type", "fields"],
        "additionalProperties": False,
    }
