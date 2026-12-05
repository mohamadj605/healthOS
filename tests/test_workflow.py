import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in

from pharmafax import workflow
from pharmafax.app import create_app
from pharmafax.extract import ExtractedField, ExtractionResult
from pharmafax.schema import FIELD_NAMES


def _ingest_and_process(env):
    workflow.ingest_synthetic(env["conn"], env["synthetic"])
    ids = [r["id"] for r in env["conn"].execute("SELECT id FROM documents ORDER BY id")]
    for i in ids:
        workflow.process(env["conn"], i, env["extractor"])
    return ids


def _form_values(fields):
    return {n: fields[n]["ai_value"] for n in FIELD_NAMES}


def _corrected_values(env, doc_id):
    """What a careful reviewer would submit: the true values from the answer file."""
    name = workflow.get_document(env["conn"], doc_id)["filename"].replace(".png", ".json")
    return dict(json.loads((env["synthetic"] / "answers" / name).read_text())["fields"])


def test_only_manifest_files_are_ingested(env):
    (env["synthetic"] / "dropped_in_by_hand.png").write_bytes(b"not a synthetic fax")
    first = sorted(env["synthetic"].glob("fax_*.png"))[0]
    first.write_bytes(first.read_bytes() + b"tampered")
    result = workflow.ingest_synthetic(env["conn"], env["synthetic"])
    refused = dict(result["refused"])
    assert refused["dropped_in_by_hand.png"] == "not in synthetic manifest"
    assert refused[first.name] == "file changed since it was generated"
    assert len(result["added"]) == 11


def test_extraction_creates_drafts_never_approvals(env):
    ids = _ingest_and_process(env)
    statuses = {r["status"] for r in env["conn"].execute("SELECT status FROM documents")}
    assert statuses == {"needs_review"}
    assert all(r["final_value"] is None for r in env["conn"].execute("SELECT final_value FROM fields"))
    assert len(ids) == 12


def test_cannot_approve_without_confirming_flagged_fields(env):
    ids = _ingest_and_process(env)
    conn = env["conn"]
    for doc_id in ids:
        doc = workflow.get_document(conn, doc_id)
        fields = workflow.get_fields(conn, doc_id)
        flagged = workflow.needs_attention(fields, doc["document_type"])
        if flagged:
            with pytest.raises(workflow.WorkflowError, match="flagged"):
                workflow.approve(conn, doc_id, "Sam", _form_values(fields), set(), doc["document_type"])
            assert workflow.get_document(conn, doc_id)["status"] == "needs_review"
            return
    pytest.fail("expected at least one document with flagged fields")


def test_approval_requires_a_name(env):
    doc_id = _ingest_and_process(env)[0]
    doc = workflow.get_document(env["conn"], doc_id)
    fields = workflow.get_fields(env["conn"], doc_id)
    with pytest.raises(workflow.WorkflowError, match="name"):
        workflow.approve(env["conn"], doc_id, "  ", _form_values(fields), set(FIELD_NAMES), doc["document_type"])


def test_approval_logs_edits_and_confirmations(env):
    conn = env["conn"]
    doc_id = _ingest_and_process(env)[0]
    doc = workflow.get_document(conn, doc_id)
    fields = workflow.get_fields(conn, doc_id)
    values = _corrected_values(env, doc_id)
    values["patient_name"] = "Edited Name"
    workflow.approve(conn, doc_id, "Sam", values, set(FIELD_NAMES), doc["document_type"])

    assert workflow.get_document(conn, doc_id)["status"] == "approved"
    final = workflow.get_fields(conn, doc_id)
    assert final["patient_name"]["final_value"] == "Edited Name"
    assert final["patient_name"]["ai_value"] != "Edited Name"  # AI draft is kept
    edits = conn.execute(
        "SELECT * FROM audit_log WHERE document_id=? AND action='edit' AND field='patient_name'", (doc_id,)
    ).fetchall()
    assert edits and edits[0]["actor"] == "user:Sam" and edits[0]["after"] == "Edited Name"
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE document_id=? AND action='approve'", (doc_id,)
    ).fetchone()[0] == 1


def test_approval_refuses_non_synthetic_identifiers(env):
    conn = env["conn"]
    doc_id = _ingest_and_process(env)[0]
    doc = workflow.get_document(conn, doc_id)
    values = _corrected_values(env, doc_id)
    values["prescriber_phone"] = "416-123-4567"
    with pytest.raises(workflow.WorkflowError, match="synthetic"):
        workflow.approve(conn, doc_id, "Sam", values, set(FIELD_NAMES), doc["document_type"])
    assert workflow.get_document(conn, doc_id)["status"] == "needs_review"


def test_audit_log_is_append_only(env):
    _ingest_and_process(env)
    with pytest.raises(sqlite3.IntegrityError):
        env["conn"].execute("UPDATE audit_log SET actor='someone else'")
    with pytest.raises(sqlite3.IntegrityError):
        env["conn"].execute("DELETE FROM audit_log")


def test_real_looking_data_is_blocked(env):
    class RealLookingExtractor:
        name = "test"

        def extract(self, image_path):
            fields = {n: ExtractedField(None, None, "high") for n in FIELD_NAMES}
            fields["patient_health_card"] = ExtractedField("1234-567-890-AB", "1234-567-890-AB", "high")
            return ExtractionResult("new_prescription", fields, "test")

    workflow.ingest_synthetic(env["conn"], env["synthetic"])
    assert workflow.process(env["conn"], 1, RealLookingExtractor()) == "blocked"
    assert workflow.get_fields(env["conn"], 1) == {}  # nothing stored


def test_missing_info_draft_is_never_sent(env):
    conn = env["conn"]
    ids = _ingest_and_process(env)
    for doc_id in ids:
        doc = workflow.get_document(conn, doc_id)
        if doc["document_type"] != "new_prescription":
            continue
        values = _corrected_values(env, doc_id)
        values["quantity"] = None  # make it incomplete
        workflow.approve(conn, doc_id, "Sam", values, set(FIELD_NAMES), doc["document_type"])
        draft_id = workflow.draft_missing_info_fax(conn, doc_id, "Sam")
        row = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        assert row["status"] == "draft" and "Quantity" in row["body"]
        return
    pytest.fail("expected a new prescription in the synthetic set")


def test_web_app_has_no_send_or_export_routes(env):
    app = create_app(conn=env["conn"], extractor=env["extractor"])
    paths = " ".join(getattr(r, "path", "") for r in app.routes).lower()
    for word in ("send", "submit", "export", "upload", "transmit"):
        assert word not in paths


def test_web_review_flow(env):
    app = create_app(conn=env["conn"], extractor=env["extractor"])
    client = sign_in(TestClient(app), env["conn"], username="sam")
    assert client.post("/ingest").status_code == 200
    assert client.post("/process-all").status_code == 200
    page = client.get("/doc/1")
    assert page.status_code == 200 and "Approve transcription" in page.text
    assert client.get("/doc/1/image").headers["content-type"] == "image/png"

    doc = workflow.get_document(env["conn"], 1)
    form = {f"value__{n}": v or "" for n, v in _corrected_values(env, 1).items()}
    form.update({f"confirm__{n}": "on" for n in FIELD_NAMES})
    form.update(reviewer="Someone Else", document_type=doc["document_type"])  # ignored: the account decides
    r = client.post("/doc/1/approve", data=form)
    assert r.status_code == 200 and "Transcription approved" in r.text
    audit_html = client.get("/audit").text
    assert '<b>Sam</b> <span class="muted small">sam</span>' in audit_html  # name from the signed-in account
    actor = env["conn"].execute("SELECT actor FROM audit_log WHERE action='approve'").fetchone()[0]
    assert actor == "user:sam"
