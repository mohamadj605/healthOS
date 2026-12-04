"""Pilot v1 features: handling time, Kroll entry, directory, follow-ups, owner report."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from pharmafax import directory, followups, report, settings, timing, workflow
from pharmafax.app import create_app
from pharmafax.clock import now, stamp
from pharmafax.schema import FIELD_NAMES


def _ready(env):
    workflow.ingest_synthetic(env["conn"], env["synthetic"])
    ids = [r["id"] for r in env["conn"].execute("SELECT id FROM documents ORDER BY id")]
    for i in ids:
        workflow.process(env["conn"], i, env["extractor"])
    return ids


def _approve(env, doc_id, overrides=None, user="Sam"):
    """Approve with the true values from the answer file, ticking every flag."""
    import json

    conn = env["conn"]
    doc = workflow.get_document(conn, doc_id)
    answers = json.loads((env["synthetic"] / "answers" / doc["filename"].replace(".png", ".json")).read_text())
    values = dict(answers["fields"])
    values.update(overrides or {})
    fields = workflow.get_fields(conn, doc_id)
    flagged = set(workflow.needs_attention(fields, answers["document_type"]))
    workflow.approve(conn, doc_id, user, values, flagged, answers["document_type"])
    return answers["document_type"], values


def _backdate_open_timer(conn, doc_id, phase, seconds):
    conn.execute(
        "UPDATE work_timings SET started_at=? WHERE document_id=? AND phase=? AND ended_at IS NULL",
        (stamp(now() - timedelta(seconds=seconds)), doc_id, phase),
    )
    conn.commit()


def _first_of_type(env, ids, doc_type):
    for i in ids:
        if workflow.get_document(env["conn"], i)["document_type"] == doc_type:
            return i
    pytest.skip(f"no {doc_type} in the synthetic sample")


# --- B2 handling time -------------------------------------------------------
def test_review_time_is_recorded_on_approve(env):
    ids = _ready(env)
    conn = env["conn"]
    timing.start(conn, ids[0], "review", "Sam")
    _backdate_open_timer(conn, ids[0], "review", 90)
    _approve(env, ids[0])
    row = conn.execute("SELECT * FROM work_timings WHERE document_id=?", (ids[0],)).fetchone()
    assert row["user"] == "Sam" and 90 <= row["seconds"] <= 92


def test_idle_time_is_capped(env):
    ids = _ready(env)
    conn = env["conn"]
    timing.start(conn, ids[0], "review")
    _backdate_open_timer(conn, ids[0], "review", 2 * 3600)
    workflow.reject(conn, ids[0], "Sam", "Duplicate")
    assert conn.execute("SELECT seconds FROM work_timings").fetchone()[0] == 600


def test_refresh_does_not_restart_the_clock(env):
    ids = _ready(env)
    conn = env["conn"]
    timing.start(conn, ids[0], "review")
    timing.start(conn, ids[0], "review")
    assert conn.execute("SELECT COUNT(*) FROM work_timings").fetchone()[0] == 1


def test_time_saved_uses_the_owners_baseline(env):
    ids = _ready(env)
    conn = env["conn"]
    settings.save_settings(conn, "Owner", {"baseline_seconds": "300", "idle_cap_seconds": "600"})
    timing.start(conn, ids[0], "review")
    _backdate_open_timer(conn, ids[0], "review", 60)
    _approve(env, ids[0])
    timing.start(conn, ids[0], "entry")
    _backdate_open_timer(conn, ids[0], "entry", 40)
    workflow.mark_entered(conn, ids[0], "Sam")
    start, end = timing.local_day_bounds()
    s = timing.summary(conn, start, end, settings.get_int(conn, "baseline_seconds"))
    assert s["complete"] == 1 and s["baseline"] == 300
    assert 198 <= s["saved_seconds"] <= 200  # 300 - (60 + 40), give or take a second


def test_settings_validate_and_audit(env):
    conn = env["conn"]
    with pytest.raises(settings.SettingsError):
        settings.save_settings(conn, "", {"pharmacy_name": "X"})
    with pytest.raises(settings.SettingsError):
        settings.save_settings(conn, "Owner", {"baseline_seconds": "five"})
    settings.save_settings(conn, "Owner", {"pharmacy_name": "Demo Pharmacy", "idle_cap_seconds": "600"})
    assert settings.get_settings(conn)["pharmacy_name"] == "Demo Pharmacy"
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='settings_change'").fetchone()[0] == 1


# --- B1 Kroll entry -------------------------------------------------------------
def test_mark_entered_only_after_approval_and_once(env):
    ids = _ready(env)
    conn = env["conn"]
    with pytest.raises(workflow.WorkflowError, match="approved"):
        workflow.mark_entered(conn, ids[0], "Sam")
    _approve(env, ids[0])
    workflow.mark_entered(conn, ids[0], "Ana")
    doc = workflow.get_document(conn, ids[0])
    assert doc["entered_by"] == "Ana" and doc["entered_at"]
    with pytest.raises(workflow.WorkflowError, match="Already"):
        workflow.mark_entered(conn, ids[0], "Ana")
    assert conn.execute("SELECT actor FROM audit_log WHERE action='entered_kroll'").fetchone()[0] == "user:Ana"


def test_entry_panel_shows_final_values_not_ai_values(env):
    ids = _ready(env)
    client = TestClient(create_app(conn=env["conn"], extractor=env["extractor"]))
    doc_id = ids[0]
    _approve(env, doc_id, overrides={"drug_name": "CORRECTED-DRUG-NAME"})
    html = client.get(f"/doc/{doc_id}").text
    assert "Enter in Kroll" in html and "CORRECTED-DRUG-NAME" in html
    sheet = client.get(f"/doc/{doc_id}/entry-sheet")
    assert sheet.status_code == 200 and "CORRECTED-DRUG-NAME" in sheet.text and "SYNTHETIC" in sheet.text
    assert client.get(f"/doc/{ids[1]}/entry-sheet").status_code == 404  # not approved yet
    # Opening the approved fax started the entry clock; marking it entered stops it.
    r = client.post(f"/doc/{doc_id}/mark-entered", data={"user": "Ana"}, follow_redirects=False)
    assert r.status_code == 303
    row = env["conn"].execute("SELECT * FROM work_timings WHERE document_id=? AND phase='entry'", (doc_id,)).fetchone()
    assert row["ended_at"] and row["user"] == "Ana"


# --- B5 directory -----------------------------------------------------------------
def test_directory_autofills_fax_and_flags_mismatch(env):
    ids = _ready(env)
    conn = env["conn"]
    doc_id = _first_of_type(env, ids, "new_prescription")
    _, values = _approve(env, doc_id, overrides={"prescriber_fax": None, "quantity": None})
    info = directory.compare(conn, {n: values.get(n) for n in FIELD_NAMES})
    assert info["suggest"]["name"] == values["prescriber_name"]
    with pytest.raises(directory.DirectoryError, match="fictional"):
        directory.add(conn, "Sam", {**info["suggest"], "fax": "416-123-4567"})
    directory.add(conn, "Sam", {**info["suggest"], "fax": "416-555-0177"}, source_doc_id=doc_id)
    with pytest.raises(directory.DirectoryError, match="already"):
        directory.add(conn, "Sam", {**info["suggest"], "fax": "416-555-0177"})

    # The page had no fax number, so the draft takes it from the directory and says so.
    draft_id = workflow.draft_missing_info_fax(conn, doc_id, "Sam")
    body = conn.execute("SELECT body FROM drafts WHERE id=?", (draft_id,)).fetchone()["body"]
    assert "416-555-0177" in body
    note = conn.execute("SELECT note FROM audit_log WHERE action='draft_created'").fetchone()["note"]
    assert "from directory, confirmed by Sam" in note

    # A fax showing a different number is flagged, and the directory is unchanged.
    changed = {**{n: values.get(n) for n in FIELD_NAMES}, "prescriber_fax": "416-555-0188"}
    info = directory.compare(conn, changed)
    assert info["mismatches"] == [("fax", "416-555-0188", "416-555-0177")]
    assert directory.find(conn, values["prescriber_registration_no"])["fax"] == "416-555-0177"


def test_directory_edit_is_audited(env):
    conn = env["conn"]
    pid = directory.add(conn, "Sam", {"name": "Dr. Test Person", "fax": "416-555-0101"})
    assert directory.find(conn, name="test person")["id"] == pid  # "Dr." and case ignored
    assert directory.update(conn, pid, "Ana", {"name": "Dr. Test Person", "fax": "416-555-0102"}) == ["fax"]
    row = conn.execute("SELECT * FROM audit_log WHERE action='directory_edit'").fetchone()
    assert (row["before"], row["after"], row["actor"]) == ("416-555-0101", "416-555-0102", "user:Ana")


# --- B6 follow-ups -------------------------------------------------------------------
def test_follow_up_lifecycle_is_audited(env):
    ids = _ready(env)
    conn = env["conn"]
    doc_id = _first_of_type(env, ids, "new_prescription")
    _approve(env, doc_id, overrides={"quantity": None})
    workflow.draft_missing_info_fax(conn, doc_id, "Sam")
    with pytest.raises(workflow.WorkflowError, match="already open"):
        workflow.draft_missing_info_fax(conn, doc_id, "Sam")
    req = followups.for_document(conn, doc_id)[0]
    assert req["status"] == "drafted" and "Quantity" in req["detail"]
    with pytest.raises(followups.FollowupError):
        followups.mark_faxed(conn, req["id"], "")
    followups.mark_faxed(conn, req["id"], "Sam")
    followups.mark_answered(conn, req["id"], "Ana", answer_document_id=ids[-1])
    assert followups.get(conn, req["id"])["status"] == "answered"
    with pytest.raises(followups.FollowupError, match="closed"):
        followups.close_no_reply(conn, req["id"], "Ana")
    actions = [r["action"] for r in conn.execute("SELECT action FROM audit_log WHERE action LIKE 'request_%' ORDER BY id")]
    assert actions == ["request_opened", "request_faxed", "request_answered"]


def test_overdue_and_oldest_first(env):
    conn = env["conn"]
    a = followups.log_refill_request(conn, "Sam", "Pat Example", "Drug A", prescriber_name="Dr. A", prescriber_fax="416-555-0111")
    b = followups.log_refill_request(conn, "Sam", "Pat Example", "Drug B", prescriber_name="Dr. B")
    conn.execute("UPDATE requests SET faxed_at=? WHERE id=?", (stamp(now() - timedelta(days=4)), b))
    conn.commit()
    rows = followups.list_requests(conn, "open")
    assert [r["id"] for r in rows] == [b, a]
    assert followups.counts(conn) == {"open": 2, "overdue": 1, "drafted": 0}
    with pytest.raises(followups.FollowupError, match="fictional"):
        followups.log_refill_request(conn, "Sam", "Pat", "Drug", prescriber_name="Dr. C", prescriber_fax="416-321-0000")


def test_refill_reply_suggests_matching_request(env):
    ids = _ready(env)
    conn = env["conn"]
    doc_id = _first_of_type(env, ids, "refill_authorization_response")
    _, values = _approve(env, doc_id)
    rid = followups.log_refill_request(conn, "Sam", values["patient_name"], values["drug_name"] or "x",
                                       prescriber_name=values["prescriber_name"])
    followups.log_refill_request(conn, "Sam", "Someone Else", "x", prescriber_name=values["prescriber_name"])
    matches = followups.suggest_matches(conn, doc_id, values)
    assert [m["id"] for m in matches] == [rid]
    assert followups.get(conn, rid)["status"] == "faxed"  # a suggestion changes nothing


# --- B7 owner report ---------------------------------------------------------------------
def test_owner_report_has_counts_and_no_patient_data(env):
    ids = _ready(env)
    conn = env["conn"]
    settings.save_settings(conn, "Owner", {"baseline_seconds": "300", "idle_cap_seconds": "600"})
    doc_id = _first_of_type(env, ids, "new_prescription")
    _, values = _approve(env, doc_id, overrides={"quantity": None, "drug_name": "Changedrug"})
    workflow.reject(conn, ids[-1], "Sam", "Duplicate")
    workflow.reject(conn, ids[-2], "Sam", f"typed reason mentioning {values['patient_name']}")
    workflow.draft_missing_info_fax(conn, doc_id, "Sam")
    month = now().astimezone().strftime("%Y-%m")
    r = report.build(conn, month)
    assert r["received"] == len(ids)
    assert r["rejects"]["Duplicate"] == 1 and r["other_rejects"] == 1
    assert r["corrected"] >= 2 and r["followups_opened"]["missing_info"] == 1

    client = TestClient(create_app(conn=conn, extractor=env["extractor"]))
    html = client.get(f"/report?month={month}").text
    assert "Monthly owner report" in html
    for n in ("patient_name", "patient_dob", "patient_health_card", "drug_name"):
        if values.get(n):
            assert values[n] not in html, f"{n} leaked into the owner report"
    assert client.get("/report?month=nonsense", follow_redirects=False).status_code == 303


def test_every_page_renders(env):
    ids = _ready(env)
    _approve(env, ids[0])
    client = TestClient(create_app(conn=env["conn"], extractor=env["extractor"]))
    for url in ("/", "/requests", "/requests?show=all", "/directory", "/settings", "/report", "/audit",
                f"/doc/{ids[0]}", f"/doc/{ids[1]}"):
        assert client.get(url).status_code == 200, url
