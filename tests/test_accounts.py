"""B8 sign-in and roles, on-hold follow-through, B10 demo mode."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import sign_in
from pharmafax import auth, config, demo, followups, report, workflow
from pharmafax.app import create_app


def _client(env):
    return TestClient(create_app(conn=env["conn"], extractor=env["extractor"]))


# --- Sign-in ---------------------------------------------------------------
def test_first_run_asks_for_an_owner_account(env):
    c = _client(env)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/setup"
    r = c.post("/setup", data={"username": "dana", "display_name": "Dana", "password": "long-enough",
                               "password2": "long-enough"}, follow_redirects=False)
    assert r.status_code == 303
    assert auth.list_users(env["conn"])[0]["role"] == "owner"
    assert c.get("/settings").status_code == 200  # signed in straight away
    # Setup can't be used again to make a second owner.
    other = _client(env)
    other.post("/setup", data={"username": "mallory", "display_name": "M", "password": "long-enough",
                               "password2": "long-enough"})
    assert len(auth.list_users(env["conn"])) == 1


def test_pages_need_sign_in(env):
    auth.create_user(env["conn"], "system:test", "dana", "Dana", "owner", "long-enough")
    r = _client(env).get("/requests", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=/requests")


def test_wrong_password_is_audited_and_locks_out(env):
    conn = env["conn"]
    auth.create_user(conn, "system:test", "sam", "Sam", "technician", "right-password")
    for _ in range(auth.MAX_FAILED):
        with pytest.raises(auth.AuthError, match="not right"):
            auth.login(conn, "sam", "wrong")
    with pytest.raises(auth.AuthError, match="Too many"):
        auth.login(conn, "sam", "right-password")
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='login_failed'").fetchone()[0] == auth.MAX_FAILED


def test_sessions_store_only_a_hash_and_end_on_sign_out(env):
    conn = env["conn"]
    auth.create_user(conn, "system:test", "sam", "Sam", "technician", "right-password")
    token = auth.login(conn, "sam", "right-password")
    stored = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert token not in stored and auth.user_for_token(conn, token)["username"] == "sam"
    auth.logout(conn, token)
    assert auth.user_for_token(conn, token) is None
    assert auth.verify_password("right-password", conn.execute("SELECT password_hash FROM users").fetchone()[0])


@pytest.mark.parametrize("role,ok,blocked", [
    ("technician", ["/", "/requests", "/directory", "/account"], ["/settings", "/report", "/users", "/audit"]),
    ("pharmacist", ["/", "/audit"], ["/settings", "/report", "/users"]),
    ("owner", ["/", "/audit", "/settings", "/report", "/users"], []),
])
def test_roles(env, role, ok, blocked):
    c = sign_in(_client(env), env["conn"], role=role)
    for url in ok:
        assert c.get(url).status_code == 200, url
    for url in blocked:
        assert c.get(url).status_code == 403, url
    # Blocked for POSTs too, not just hidden in the menu.
    if "/settings" in blocked:
        c.post("/settings", data={"pharmacy_name": "Hacked"})
        assert env["conn"].execute("SELECT COUNT(*) FROM settings WHERE value='Hacked'").fetchone()[0] == 0


def test_owner_manages_accounts_and_can_not_lock_everyone_out(env):
    conn = env["conn"]
    owner = auth.create_user(conn, "system:test", "dana", "Dana", "owner", "long-enough")
    sam = auth.create_user(conn, "user:dana", "sam", "Sam", "technician", "long-enough")
    token = auth.login(conn, "sam", "long-enough")
    auth.set_active(conn, "user:dana", sam, False)
    assert auth.user_for_token(conn, token) is None  # signed out immediately
    with pytest.raises(auth.AuthError):
        auth.login(conn, "sam", "long-enough")
    with pytest.raises(auth.AuthError, match="owner"):
        auth.set_role(conn, "user:dana", owner, "technician")
    with pytest.raises(auth.AuthError, match="at least"):
        auth.create_user(conn, "user:dana", "xy", "X", "technician", "short")
    actions = {r[0] for r in conn.execute("SELECT action FROM audit_log")}
    assert {"user_created", "user_deactivated", "login"} <= actions


def test_actions_are_recorded_under_the_signed_in_account(env):
    workflow.ingest_synthetic(env["conn"], env["synthetic"])
    c = sign_in(_client(env), env["conn"], role="technician", username="sam")
    c.post("/process-all")
    c.get("/doc/1")  # opening the fax starts the review clock
    c.post("/doc/1/reject", data={"reason": "Duplicate", "reviewer": "Somebody Else"})
    assert env["conn"].execute("SELECT actor FROM audit_log WHERE action='reject'").fetchone()[0] == "user:sam"
    assert env["conn"].execute("SELECT user FROM work_timings WHERE document_id=1").fetchone()[0] == "sam"


# --- On hold -> reply -> Kroll updated ----------------------------------------
def test_hold_is_resolved_only_after_the_reply_is_logged(env):
    import json

    conn = env["conn"]
    workflow.ingest_synthetic(conn, env["synthetic"])
    ids = [r["id"] for r in conn.execute("SELECT id FROM documents ORDER BY id")]
    for i in ids:
        workflow.process(conn, i, env["extractor"])
    for doc_id in ids:
        doc = workflow.get_document(conn, doc_id)
        a = json.loads((env["synthetic"] / "answers" / doc["filename"].replace(".png", ".json")).read_text())
        if a["document_type"] == "new_prescription":
            break
    values = {**a["fields"], "quantity": None}
    fields = workflow.get_fields(conn, doc_id)
    workflow.approve(conn, doc_id, "sam", values, set(workflow.needs_attention(fields, a["document_type"])),
                     a["document_type"])
    workflow.mark_entered(conn, doc_id, "sam", on_hold=True)
    workflow.draft_missing_info_fax(conn, doc_id, "sam")
    doc = workflow.get_document(conn, doc_id)
    assert workflow.hold_state(conn, doc)["state"] == "waiting"
    with pytest.raises(workflow.WorkflowError, match="reply"):
        workflow.resolve_hold(conn, doc_id, "sam", {"quantity": "30"}, "phone", "nurse")
    req = followups.for_document(conn, doc_id)[0]
    followups.mark_faxed(conn, req["id"], "sam")
    reply_id = next(i for i in ids if i != doc_id)
    followups.mark_answered(conn, req["id"], "sam", answer_document_id=reply_id)
    assert workflow.hold_state(conn, workflow.get_document(conn, doc_id))["state"] == "reply_received"
    # The reply fax must be approved, the value must be given, a phone source needs a note.
    with pytest.raises(workflow.WorkflowError, match="Approve the reply fax"):
        workflow.resolve_hold(conn, doc_id, "priya", {"quantity": "30"}, "fax")
    with pytest.raises(workflow.WorkflowError, match="Still missing"):
        workflow.resolve_hold(conn, doc_id, "priya", {}, "phone", "clinic nurse")
    with pytest.raises(workflow.WorkflowError, match="who confirmed"):
        workflow.resolve_hold(conn, doc_id, "priya", {"quantity": "30"}, "phone", "")
    fill = {**demo.PHONE_FILL, "quantity": "30"}
    workflow.resolve_hold(conn, doc_id, "priya", fill, "phone", "clinic nurse, 10:40")
    doc = workflow.get_document(conn, doc_id)
    assert doc["hold_resolved_by"] == "priya" and "phone: clinic nurse" in doc["status_note"]
    assert workflow.hold_state(conn, doc)["state"] == "resolved"
    assert workflow.get_fields(conn, doc_id)["quantity"]["final_value"] == "30"
    edit = conn.execute("SELECT * FROM audit_log WHERE action='edit' AND field='quantity' ORDER BY id DESC").fetchone()
    assert edit["after"] == "30" and edit["actor"] == "user:priya" and "phone" in edit["note"]


# --- Demo mode --------------------------------------------------------------------
def test_demo_build_is_labelled_and_keeps_a_backup(env):
    env["conn"].close()
    result = demo.build()
    assert result["backup"] and result["backup"].exists()  # the test database was moved, not deleted
    from pharmafax import db

    conn = db.connect()
    assert demo.is_demo(conn)
    assert {u["username"] for u in auth.list_users(conn)} == {"owner", "tech", "pharmacist"}
    last = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    r = report.build(conn, last)
    assert r["received"] > 500 and r["timing"]["complete"] > 400 and r["saved_hours"] > 0
    # This morning: some faxes waiting, one clinic reply to finish, one overdue follow-up.
    assert conn.execute("SELECT COUNT(*) FROM documents WHERE status='new'").fetchone()[0] > 0
    assert followups.counts(conn)["overdue"] >= 1
    states = [workflow.hold_state(conn, d)["state"] for d in conn.execute(
        "SELECT * FROM documents WHERE entered_on_hold=1 AND source_file IS NULL")]
    assert "reply_received" in states

    c = TestClient(create_app(conn=conn))
    assert demo.DEMO_PASSWORD in c.get("/login").text
    # Waiting queue is a calm, realistic morning, not a crisis.
    waiting = conn.execute("SELECT COUNT(*) FROM documents WHERE status IN ('new','needs_review')").fetchone()[0]
    assert waiting <= 12
    c.post("/login", data={"username": "tech", "password": demo.DEMO_PASSWORD})
    c.post("/demo/switch", data={"username": "owner"})  # demo-only account switch
    html = c.get(f"/report?month={last}").text
    assert "illustrative" in html
    assert c.get("/doc/1/image").status_code == 200  # archived records reuse a synthetic image


def test_reset_is_refused_outside_demo_mode(env):
    c = sign_in(_client(env), env["conn"], role="owner")
    r = c.post("/settings/reset-demo", data={"mode": "demo", "confirm": "RESET"}, follow_redirects=False)
    assert "demo" in r.headers["location"] and "err=" in r.headers["location"]
    assert not list((config.db_path().parent / "backups").glob("app-*.db"))
    assert c.post("/demo/switch", data={"username": "owner"}, follow_redirects=False).headers["location"].startswith("/?err=")


def test_safe_next_blocks_off_site_redirects():
    from pharmafax.app import _safe_next

    for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "/\x01x", "evil"):
        assert _safe_next(bad, "/") == "/"
    assert _safe_next("/requests?show=all", "/") == "/requests?show=all"


def test_reset_from_settings_needs_confirmation(env):
    env["conn"].execute("INSERT INTO settings (key, value) VALUES ('demo_mode', '1')")
    env["conn"].commit()
    c = sign_in(_client(env), env["conn"], role="owner")
    r = c.post("/settings/reset-demo", data={"mode": "empty", "confirm": "nope"}, follow_redirects=False)
    assert "Type" in r.headers["location"] or "err=" in r.headers["location"]
    r = c.post("/settings/reset-demo", data={"mode": "empty", "confirm": "RESET"}, follow_redirects=False)
    assert r.headers["location"].startswith("/setup")
    assert list((config.db_path().parent / "backups").glob("app-*.db"))
