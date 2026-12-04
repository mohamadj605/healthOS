"""Turn a fax image into draft fields for a human to review.

Two extractors share one interface:

* MockExtractor  - no API key, no network. Reads the synthetic answer file and
                   adds deliberate mistakes and low-confidence flags, so the
                   review screen can be demoed offline.
* ClaudeExtractor - sends the image to the Claude API and asks for structured
                   JSON matching schema.extraction_json_schema().

Neither one ever decides anything. Their output is always stored as a draft
with status "needs_review".
"""

from __future__ import annotations

import base64
import json
import random
from dataclasses import dataclass
from pathlib import Path

from . import config
from .schema import DOCUMENT_TYPES, ENUM_FIELDS, FIELD_NAMES, FIELDS, extraction_json_schema


class ExtractionError(RuntimeError):
    pass


@dataclass
class ExtractedField:
    value: str | None
    source_text: str | None
    confidence: str  # "high" | "low"


@dataclass
class ExtractionResult:
    document_type: str
    fields: dict[str, ExtractedField]
    extractor: str


def _clean(raw: dict, extractor: str) -> ExtractionResult:
    doc_type = raw.get("document_type")
    if doc_type not in DOCUMENT_TYPES:
        raise ExtractionError(f"unexpected document_type: {doc_type!r}")
    fields = {}
    for name in FIELD_NAMES:
        f = (raw.get("fields") or {}).get(name) or {}
        value = f.get("value")
        if isinstance(value, str):
            value = value.strip() or None
        if value is not None and name in ENUM_FIELDS and value not in ENUM_FIELDS[name]:
            value, conf = None, "low"
        else:
            conf = f.get("confidence") if f.get("confidence") in ("high", "low") else "low"
        # A value with no supporting source text is not trusted.
        if value is not None and not f.get("source_text"):
            conf = "low"
        fields[name] = ExtractedField(value=value, source_text=f.get("source_text"), confidence=conf)
    return ExtractionResult(document_type=doc_type, fields=fields, extractor=extractor)


class MockExtractor:
    name = "mock"

    def __init__(self, answers_dir: Path | None = None):
        self.answers_dir = answers_dir or config.synthetic_dir() / "answers"

    def extract(self, image_path: Path) -> ExtractionResult:
        answer_file = self.answers_dir / f"{image_path.stem}.json"
        if not answer_file.exists():
            raise ExtractionError(f"mock extractor has no answer file for {image_path.name}")
        answer = json.loads(answer_file.read_text())
        rng = random.Random(image_path.name)
        raw_fields = {}
        for name in FIELD_NAMES:
            value = answer["fields"].get(name)
            confidence = "low" if rng.random() < 0.12 else "high"
            if value and rng.random() < 0.06 and name not in ENUM_FIELDS:
                # Simulate a misread. Half the time the model "notices".
                value = value[:-1] if len(value) > 3 else value + "?"
                confidence = "low" if rng.random() < 0.5 else "high"
            raw_fields[name] = {"value": value, "source_text": value, "confidence": confidence}
        return _clean({"document_type": answer["document_type"], "fields": raw_fields}, self.name)


SYSTEM_PROMPT = f"""You transcribe faxed documents received by a community pharmacy in Ontario, Canada.
You are an administrative transcription assistant. A licensed pharmacist or pharmacy staff member reviews and approves everything you produce.

Rules:
- Transcribe only what is written on the page. Never infer, correct, complete, standardize or suggest drug names, strengths, doses, directions or quantities. If the prescriber wrote something unusual, copy it as written.
- If a field is not on the page, return null for its value and "low" confidence.
- If a field is hard to read, ambiguous (for example a date that could be day/month or month/day) or you are unsure, give your best reading and set confidence to "low".
- source_text is the exact text on the page that supports the value (or null when the value is null).
- Dates: return YYYY-MM-DD. Names: return "First Last" (no titles for patients; keep "Dr." for prescribers if written).
- Phone and fax numbers: return as ###-###-####.
- quantity and refills: return the number as written.
- signature_present: "yes" if a handwritten signature mark is on the signature line, otherwise "no".
- refill_decision: only for a prescriber's response to a refill authorization request; otherwise null.
- document_type: "new_prescription" for a prescription, "refill_authorization_response" for a completed refill request form sent back by a prescriber, otherwise "other".

Fields:
{chr(10).join(f"- {name}: {label}" for name, label in FIELDS.items())}
"""


class ClaudeExtractor:
    name = "claude"

    def __init__(self, client=None, model: str | None = None, effort: str | None = None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.model = model or config.model()
        self.effort = effort or config.effort()

    def extract(self, image_path: Path) -> ExtractionResult:
        image_b64 = base64.standard_b64encode(image_path.read_bytes()).decode("ascii")
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            # If the primary model declines, the API retries on a fallback
            # model inside the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": extraction_json_schema()},
            },
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/png", "data": image_b64},
                        },
                        {"type": "text", "text": "Transcribe the fields from this fax."},
                    ],
                }
            ],
        )
        if response.stop_reason == "refusal":
            raise ExtractionError(f"model declined: {response.stop_details}")
        if response.stop_reason == "max_tokens":
            raise ExtractionError("response was cut off (max_tokens)")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ExtractionError("no text block in response")
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"invalid JSON from model: {exc}") from exc
        return _clean(raw, f"{self.name}:{self.model}")


def get_extractor(name: str | None = None):
    name = name or config.extractor_name()
    if name == "mock":
        return MockExtractor()
    if name == "claude":
        return ClaudeExtractor()
    raise ValueError(f"unknown extractor {name!r} (use 'mock' or 'claude')")
