"""ClaudeExtractor tests with a stub client, so no API key or network is needed."""

import json
from types import SimpleNamespace

import pytest

from pharmafax.extract import ClaudeExtractor, ExtractionError
from pharmafax.schema import FIELD_NAMES, extraction_json_schema


class StubMessages:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def stub_client(text=None, stop_reason="end_turn"):
    content = [SimpleNamespace(type="thinking", thinking="")]
    if text is not None:
        content.append(SimpleNamespace(type="text", text=text))
    response = SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=None)
    messages = StubMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def payload(**overrides):
    fields = {n: {"value": None, "source_text": None, "confidence": "low"} for n in FIELD_NAMES}
    fields["drug_name"] = {"value": "Ramipril", "source_text": "Ramipril 5 mg capsule", "confidence": "high"}
    fields["patient_name"] = {"value": "Avery Testwell", "source_text": None, "confidence": "high"}
    fields["refill_decision"] = {"value": "maybe", "source_text": "?", "confidence": "high"}
    fields.update(overrides)
    return json.dumps({"document_type": "new_prescription", "fields": fields})


def test_request_shape_and_cleaning(tmp_path):
    img = tmp_path / "fax.png"
    img.write_bytes(b"\x89PNG fake")
    client, messages = stub_client(payload())
    result = ClaudeExtractor(client=client, model="claude-opus-5-5", effort="medium").extract(img)

    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["schema"] == extraction_json_schema()
    assert call["messages"][0]["content"][0]["type"] == "image"

    assert result.fields["drug_name"].value == "Ramipril"
    assert result.fields["drug_name"].confidence == "high"
    # A value without supporting source text is downgraded to low confidence.
    assert result.fields["patient_name"].confidence == "low"
    # An out-of-range enum value is dropped and flagged.
    assert result.fields["refill_decision"].value is None
    assert result.fields["refill_decision"].confidence == "low"


def test_refusal_raises(tmp_path):
    img = tmp_path / "fax.png"
    img.write_bytes(b"x")
    client, _ = stub_client(None, stop_reason="refusal")
    with pytest.raises(ExtractionError, match="declined"):
        ClaudeExtractor(client=client).extract(img)


def test_bad_json_raises(tmp_path):
    img = tmp_path / "fax.png"
    img.write_bytes(b"x")
    client, _ = stub_client("{not json")
    with pytest.raises(ExtractionError, match="invalid JSON"):
        ClaudeExtractor(client=client).extract(img)
