"""Web app: inbox -> review screen -> approve / reject. Run with:

    python -m uvicorn pharmafax.app:create_app --factory --reload
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth, config, db, demo, directory, followups, report, settings, timing, workflow
from .clock import age_text, duration_text, now, parse
from .extract import ExtractionError, get_extractor
from .schema import (
    DOCUMENT_TYPE_LABELS, DOCUMENT_TYPES, ENUM_FIELDS, FIELD_GROUPS, FIELDS, KROLL_ENTRY_ORDER, REQUIRED_FIELDS,
    SHORT_LABELS,
)

HERE = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(HERE / "templates"))
TEMPLATES.env.globals.update(
    type_labels=DOCUMENT_TYPE_LABELS, short_labels=SHORT_LABELS, age=age_text, duration=duration_text,
    kind_labels=followups.KIND_LABELS, request_status_labels=followups.STATUS_LABELS,
    overdue_days=followups.OVERDUE_DAYS, reject_reasons=report.REJECT_REASONS, local_time=lambda v: parse(v).astimezone().strftime("%Y-%m-%d %H:%M") if v else "",
)
TEMPLATES.env.globals.update(role_labels=auth.ROLE_LABELS, demo_password=demo.DEMO_PASSWORD)
WAIT_WARN_SECONDS = 2 * 3600  # queue aging: "over 2 h" (an assumption to check with owners)


SESSION_COOKIE = "healthos_session"
PUBLIC_PATHS = ("/login", "/setup", "/static/")
# Pages limited by role. Anything not listed is open to every signed-in user.
ROLE_PAGES = {
    "/settings": ("owner",),
    "/report": ("owner",),
    "/users": ("owner",),
    "/audit": ("pharmacist", "owner"),
}
INBOX_DAYS = 3  # the inbox shows open work plus anything received in the last few days


def allowed(path: str, role: str) -> bool:
    for prefix, roles in ROLE_PAGES.items():
        if path == prefix or path.startswith(prefix + "/") or path.startswith(prefix + "?"):
            return role in roles
    return True


def _safe_next(url: str | None, default: str) -> str:
    """Only same-site paths: '/x?y'. Rejects '//host', '/\\host', schemes and control characters."""
    url = (url or "").strip()
    if not url.startswith("/") or url.startswith("//") or "\\" in url or any(ord(ch) < 32 for ch in url):
        return default
    parts = urlsplit(url)
    return url if not parts.scheme and not parts.netloc else default


def create_app(conn=None, extractor=None) -> FastAPI:
    app = FastAPI(title="healthOS fax intake (synthetic-data prototype)")
    app.state.conn = conn or db.connect()
    app.state.extractor = extractor
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    # One SQLite connection is shared by all requests, and sync routes run in a
    # thread pool, so database work is done one request at a time. Fine for a
    # single-pharmacy prototype; use a connection pool (Postgres) for a pilot.
    db_lock = asyncio.Lock()

    @app.middleware("http")
    async def serialize_db_access(request: Request, call_next):
        path = request.url.path
        if path.startswith("/static/"):
            return await call_next(request)
        async with db_lock:
            c = app.state.conn
            request.state.user = None
            if not auth.has_users(c):
                if path != "/setup":
                    return RedirectResponse("/setup", status_code=303)
            elif not path.startswith(PUBLIC_PATHS):
                user = auth.user_for_token(c, request.cookies.get(SESSION_COOKIE))
                if user is None:
                    nxt = path + (("?" + request.url.query) if request.url.query else "")
                    return RedirectResponse("/login?next=" + quote(nxt), status_code=303)
                request.state.user = user
                if not allowed(path, user["role"]):
                    return TEMPLATES.TemplateResponse(
                        request, "forbidden.html", page_ctx(request, active=""), status_code=403)
            return await call_next(request)

    def me(request: Request) -> str:
        return request.state.user["username"]

    def ext():
        if app.state.extractor is None:
            app.state.extractor = get_extractor()
        return app.state.extractor

    def back(url: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
        q = []
        if msg:
            q.append("msg=" + quote(msg))
        if err:
            q.append("err=" + quote(err))
        return RedirectResponse(url + ("?" + "&".join(q) if q else ""), status_code=303)

    def page_ctx(request: Request, **ctx) -> dict:
        c = app.state.conn
        user = getattr(request.state, "user", None)
        ctx.update(
            nav_followups=followups.counts(c),
            nav_to_enter=c.execute(
                "SELECT COUNT(*) FROM documents d WHERE (d.status='approved' AND d.entered_at IS NULL)"
                " OR (d.entered_on_hold=1 AND d.hold_resolved_at IS NULL AND EXISTS (SELECT 1 FROM requests r"
                "     WHERE r.document_id=d.id AND r.kind='missing_info' AND r.status='answered'))"
            ).fetchone()[0],
            request=request,
            extractor_mode=config.extractor_name() if app.state.extractor is None else app.state.extractor.name,
            msg=request.query_params.get("msg"),
            err=request.query_params.get("err"),
            me=user,
            reviewer=user["username"] if user else "",
            can=lambda path: user is not None and allowed(path, user["role"]),
            demo_mode=demo.is_demo(c),
        )
        return ctx

    def page(request: Request, name: str, **ctx) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, name, page_ctx(request, **ctx))

    # --- Sign-in ------------------------------------------------------------
    def start_session(token: str, nxt: str):
        resp = back(_safe_next(nxt, "/"))
        resp.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict",
                        max_age=auth.SESSION_HOURS * 3600)
        return resp

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, next: str = "/"):
        return page(request, "login.html", next=_safe_next(next, "/"), active="")

    @app.post("/login")
    def login(username: str = Form(""), password: str = Form(""), next: str = Form("/")):
        try:
            token = auth.login(app.state.conn, username, password)
        except auth.AuthError as e:
            return back("/login?next=" + quote(_safe_next(next, "/")), err=str(e))
        return start_session(token, next)

    @app.post("/logout")
    def logout(request: Request):
        auth.logout(app.state.conn, request.cookies.get(SESSION_COOKIE))
        resp = back("/login", msg="Signed out.")
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @app.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request):
        if auth.has_users(app.state.conn):
            return back("/login")
        return page(request, "setup.html", active="")

    @app.post("/setup")
    def setup(username: str = Form(""), display_name: str = Form(""), password: str = Form(""),
              password2: str = Form("")):
        c = app.state.conn
        if auth.has_users(c):
            return back("/login")
        if password != password2:
            return back("/setup", err="The two passwords don't match.")
        try:
            auth.create_user(c, "system:setup", username, display_name, "owner", password)
            token = auth.login(c, username, password)
        except auth.AuthError as e:
            return back("/setup", err=str(e))
        return start_session(token, "/settings")

    @app.post("/setup/demo")
    def setup_demo():
        if auth.has_users(app.state.conn):
            return back("/login")
        app.state.conn.close()
        demo.build()
        app.state.conn = db.connect()
        return back("/login", msg="Demo loaded. Sign in with one of the demo accounts below.")

    @app.post("/demo/switch")
    def demo_switch(request: Request, username: str = Form("")):
        """Demo mode only: jump between the demo accounts without retyping passwords."""
        c = app.state.conn
        if not demo.is_demo(c) or username not in {u for u, _, _ in demo.DEMO_USERS}:
            return back("/", err="Switching accounts is only for the demo.")
        auth.logout(c, request.cookies.get(SESSION_COOKIE))
        try:
            token = auth.login(c, username, demo.DEMO_PASSWORD)
        except auth.AuthError as e:
            return back("/", err=str(e))
        last_month = (now().astimezone().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        return start_session(token, f"/report?month={last_month}" if username == "owner" else "/")

    @app.get("/account", response_class=HTMLResponse)
    def account_page(request: Request):
        return page(request, "account.html", active="account")

    @app.post("/account/password")
    def account_password(request: Request, current: str = Form(""), new: str = Form(""), new2: str = Form("")):
        if new != new2:
            return back("/account", err="The two new passwords don't match.")
        try:
            auth.change_own_password(app.state.conn, request.state.user, current, new)
        except auth.AuthError as e:
            return back("/account", err=str(e))
        return back("/login", msg="Password changed. Sign in again.")

    # --- User accounts (owner) ------------------------------------------------
    @app.get("/users", response_class=HTMLResponse)
    def users_page(request: Request):
        return page(request, "users.html", users=auth.list_users(app.state.conn), roles=auth.ROLES, active="users")

    @app.post("/users/add")
    def users_add(request: Request, username: str = Form(""), display_name: str = Form(""),
                  role: str = Form(""), password: str = Form("")):
        try:
            auth.create_user(app.state.conn, f"user:{me(request)}", username, display_name, role, password)
        except auth.AuthError as e:
            return back("/users", err=str(e))
        return back("/users", msg=f"Account {username.strip().lower()} created. Give them the password in person.")

    @app.post("/users/{user_id}/update")
    def users_update(request: Request, user_id: int, role: str = Form(""), action: str = Form(""),
                     password: str = Form("")):
        c, actor = app.state.conn, f"user:{me(request)}"
        try:
            if action == "role":
                auth.set_role(c, actor, user_id, role)
            elif action in ("deactivate", "reactivate"):
                if user_id == request.state.user["id"]:
                    raise auth.AuthError("You can't deactivate your own account.")
                auth.set_active(c, actor, user_id, action == "reactivate")
            elif action == "password":
                auth.set_password(c, actor, user_id, password)
            else:
                raise auth.AuthError("Unknown action.")
        except auth.AuthError as e:
            return back("/users", err=str(e))
        return back("/users", msg="Saved.")

    @app.get("/", response_class=HTMLResponse)
    def inbox(request: Request):
        c = app.state.conn
        since = timing.local_day_bounds(now() - timedelta(days=INBOX_DAYS - 1))[0]
        docs = c.execute(
            """SELECT d.*,
                      (SELECT COUNT(*) FROM fields f WHERE f.document_id = d.id AND f.ai_confidence = 'low') AS flagged
               FROM documents d
               WHERE d.received_at >= ? OR d.status IN ('new', 'needs_review')
                  OR (d.status = 'approved' AND d.entered_at IS NULL)
                  OR (d.entered_on_hold = 1 AND d.hold_resolved_at IS NULL)
               ORDER BY d.received_at, d.id""", (since,)
        ).fetchall()
        counts: dict[str, int] = {}
        for d in docs:
            counts[d["status"]] = counts.get(d["status"], 0) + 1
        holds = {d["id"]: workflow.hold_state(c, d)["state"] for d in docs if d["entered_on_hold"]}
        ref = now()
        waiting = [d for d in docs if d["status"] in ("new", "needs_review")]
        over_2h = sum(1 for d in waiting if (ref - parse(d["received_at"])).total_seconds() > WAIT_WARN_SECONDS)
        to_enter = [d for d in docs if d["status"] == "approved" and not d["entered_at"]]
        incomplete = sum(1 for d in to_enter if (d["status_note"] or "").startswith("Incomplete"))
        start, end = timing.local_day_bounds()
        today = timing.summary(c, start, end, settings.get_int(c, "baseline_seconds"))
        summaries: dict[int, dict] = {}
        for r in c.execute(
            "SELECT document_id, name, COALESCE(final_value, ai_value) v FROM fields "
            "WHERE name IN ('patient_name', 'drug_name', 'prescriber_name') AND COALESCE(final_value, ai_value) IS NOT NULL"
        ):
            key = {"patient_name": "patient", "drug_name": "drug", "prescriber_name": "prescriber"}[r["name"]]
            summaries.setdefault(r["document_id"], {})[key] = r["v"]
        first_review = next((d["id"] for d in docs if d["status"] == "needs_review"), None)
        return page(request, "inbox.html", docs=docs, counts=counts, incomplete=incomplete, total=len(docs),
                    over_2h=over_2h, wait_warn=WAIT_WARN_SECONDS, to_enter=to_enter, today=today,
                    first_review=first_review, summaries=summaries, ref=ref, holds=holds,
                    replies=[i for i, st in holds.items() if st == "reply_received"], inbox_days=INBOX_DAYS, parse=parse, active="inbox")

    @app.post("/ingest")
    def ingest():
        try:
            r = workflow.ingest_synthetic(app.state.conn)
        except workflow.WorkflowError as e:
            return back("/", err=str(e))
        msg = f"Loaded {len(r['added'])} new synthetic faxes."
        if r["refused"]:
            msg += f" Refused {len(r['refused'])} file(s) not from the generator."
        return back("/", msg=msg)

    @app.post("/process-all")
    def process_all():
        c = app.state.conn
        ids = [r["id"] for r in c.execute("SELECT id FROM documents WHERE status='new' ORDER BY id")]
        done, errors = 0, []
        for doc_id in ids:
            try:
                workflow.process(c, doc_id, ext())
                done += 1
            except (ExtractionError, workflow.WorkflowError) as e:
                errors.append(f"#{doc_id}: {e}")
        return back("/", msg=f"Drafted {done} document(s) for review.", err="; ".join(errors) or None)

    @app.post("/doc/{doc_id}/process")
    def process_one(doc_id: int):
        try:
            workflow.process(app.state.conn, doc_id, ext())
        except (ExtractionError, workflow.WorkflowError) as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}")

    def doc_context(doc_id: int) -> dict:
        c = app.state.conn
        try:
            doc = workflow.get_document(c, doc_id)
        except workflow.WorkflowError:
            raise HTTPException(404)
        fields = workflow.get_fields(c, doc_id)
        final = {n: r["final_value"] for n, r in fields.items()}
        return {"doc": doc, "fields": fields, "final": final,
                "kroll": [(n, SHORT_LABELS[n], final.get(n)) for n in KROLL_ENTRY_ORDER if n in fields
                          and (n != "refill_decision" or doc["document_type"] == "refill_authorization_response")],
                "settings": settings.get_settings(c)}

    @app.get("/doc/{doc_id}", response_class=HTMLResponse)
    def review(request: Request, doc_id: int):
        c = app.state.conn
        ctx = doc_context(doc_id)
        doc, fields, final = ctx["doc"], ctx["fields"], ctx["final"]
        user = me(request)
        if doc["status"] == "needs_review":
            timing.start(c, doc_id, "review", user)
        elif doc["status"] == "approved" and not doc["entered_at"]:
            timing.start(c, doc_id, "entry", user)
        doc_type = doc["document_type"] or "other"
        attention = set(workflow.needs_attention(fields, doc_type)) if fields else set()
        drafts = c.execute("SELECT * FROM drafts WHERE document_id=? ORDER BY id", (doc_id,)).fetchall()
        history = c.execute("SELECT * FROM audit_log WHERE document_id=? ORDER BY id", (doc_id,)).fetchall()
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM documents WHERE status='needs_review' ORDER BY received_at, id")]
        pos = ids.index(doc_id) if doc_id in ids else None
        if pos is not None:
            prev_id = ids[pos - 1] if pos > 0 else None
            next_id = ids[pos + 1] if pos + 1 < len(ids) else None
        else:
            prev_id, next_id = None, (ids[0] if ids else None)
        missing, dir_info, matches = [], None, []
        if doc["status"] == "approved":
            missing = workflow.missing_required(final, doc_type)
            dir_info = directory.compare(c, final)
            if doc_type == "refill_authorization_response":
                matches = followups.suggest_matches(c, doc_id, final)
        draft_sources = {}
        for h in history:
            if h["action"] == "draft_created" and h["note"] and ";" in h["note"]:
                head, rest = h["note"].split(";", 1)
                if head.startswith("draft ") and head[6:].isdigit():
                    draft_sources[int(head[6:])] = rest.strip()
        hold = workflow.hold_state(c, doc)
        timings = c.execute(
            "SELECT phase, SUM(seconds) s FROM work_timings WHERE document_id=? AND ended_at IS NOT NULL GROUP BY phase",
            (doc_id,)).fetchall()
        return page(
            request, "review.html", **ctx, labels=FIELDS, attention=attention,
            required=set(REQUIRED_FIELDS.get(doc_type, ())), enums=ENUM_FIELDS,
            doc_types=DOCUMENT_TYPES, drafts=drafts, history=history, next_id=next_id, prev_id=prev_id,
            missing=missing, groups=FIELD_GROUPS, queue_left=len(ids), active="inbox",
            dir_info=dir_info, dir_labels=directory.LABELS, requests=followups.for_document(c, doc_id),
            matches=matches, draft_sources=draft_sources, hold=hold,
            reply_vals=workflow.reply_values(c, doc, hold) if hold["state"] == "reply_received" else {}, timings={r["phase"]: r["s"] for r in timings},
        )

    @app.get("/doc/{doc_id}/entry-sheet", response_class=HTMLResponse)
    def entry_sheet(request: Request, doc_id: int):
        ctx = doc_context(doc_id)
        if ctx["doc"]["status"] != "approved":
            raise HTTPException(404, "Only approved faxes have an entry sheet.")
        approver = app.state.conn.execute(
            "SELECT actor, at FROM audit_log WHERE document_id=? AND action='approve' ORDER BY id DESC LIMIT 1",
            (doc_id,)).fetchone()
        return TEMPLATES.TemplateResponse(request, "entry_sheet.html", {**ctx, "approver": approver, "now": now()})

    @app.post("/doc/{doc_id}/mark-entered")
    def mark_entered(request: Request, doc_id: int, on_hold: str = Form("")):
        user = me(request)
        try:
            workflow.mark_entered(app.state.conn, doc_id, user, on_hold=on_hold == "1")
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        c = app.state.conn
        nxt = c.execute(
            "SELECT id FROM documents WHERE status='approved' AND entered_at IS NULL ORDER BY received_at, id LIMIT 1"
        ).fetchone()
        msg = "Recorded as entered on hold, waiting for the prescriber." if on_hold == "1" else "Marked as entered in Kroll."
        return back(f"/doc/{nxt['id']}" if nxt else "/", msg=msg)

    @app.post("/doc/{doc_id}/hold-resolved")
    async def hold_resolved(request: Request, doc_id: int):
        form = await request.form()
        values = {n: str(form.get(f"value__{n}", "")) for n in FIELDS}
        try:
            workflow.resolve_hold(app.state.conn, doc_id, me(request), values, str(form.get("source", "")),
                                  str(form.get("phone_note", "")))
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}", msg="Recorded: missing details received and Kroll updated.")

    @app.get("/doc/{doc_id}/image")
    def image(doc_id: int):
        try:
            doc = workflow.get_document(app.state.conn, doc_id)
        except workflow.WorkflowError:
            raise HTTPException(404)
        name = doc["source_file"] or doc["filename"]
        return FileResponse(config.synthetic_dir() / name, media_type="image/png")

    @app.post("/doc/{doc_id}/approve")
    async def approve(request: Request, doc_id: int):
        form = await request.form()
        reviewer = me(request)
        values = {n: str(form.get(f"value__{n}", "")) for n in FIELDS}
        confirmed = {n for n in FIELDS if form.get(f"confirm__{n}") == "on"}
        try:
            workflow.approve(
                app.state.conn, doc_id, reviewer, values, confirmed, str(form.get("document_type", ""))
            )
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}", msg="Transcription approved and logged.")

    @app.post("/doc/{doc_id}/reject")
    def reject(request: Request, doc_id: int, reason: str = Form("")):
        reviewer = me(request)
        try:
            workflow.reject(app.state.conn, doc_id, reviewer, reason)
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}", msg="Rejected and logged.")

    @app.post("/doc/{doc_id}/draft-missing-info")
    def draft(request: Request, doc_id: int):
        reviewer = me(request)
        try:
            workflow.draft_missing_info_fax(app.state.conn, doc_id, reviewer)
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}", msg="Draft created and added to Follow-ups. Fax it from your own system, then click \"I faxed it\".")

    # --- Prescriber directory ------------------------------------------------
    @app.get("/directory", response_class=HTMLResponse)
    def directory_view(request: Request, q: str = "", edit: int | None = None):
        rows = directory.search(app.state.conn, q)
        return page(request, "directory.html", rows=rows, q=q, edit=edit, cols=directory.COLUMNS,
                    dir_labels=directory.LABELS, active="directory")

    @app.post("/directory/add")
    async def directory_add(request: Request):
        form = await request.form()
        user = me(request)
        doc_id = str(form.get("source_doc_id", "")) or None
        nxt = _safe_next(str(form.get("next", "")), "/directory")
        try:
            directory.add(app.state.conn, user, {c: str(form.get(c, "")) for c in directory.COLUMNS},
                          int(doc_id) if doc_id and doc_id.isdigit() else None)
        except directory.DirectoryError as e:
            return back(nxt, err=str(e))
        return back(nxt, msg="Added to the prescriber directory.")

    @app.post("/directory/{prescriber_id}/edit")
    async def directory_edit(request: Request, prescriber_id: int):
        form = await request.form()
        user = me(request)
        try:
            changed = directory.update(app.state.conn, prescriber_id, user,
                                       {c: str(form.get(c, "")) for c in directory.COLUMNS})
        except directory.DirectoryError as e:
            return back("/directory", err=str(e))
        return back("/directory", msg="Saved." if changed else "No changes.")

    # --- Follow-ups -----------------------------------------------------------
    @app.get("/requests", response_class=HTMLResponse)
    def requests_view(request: Request, show: str = "open"):
        c = app.state.conn
        show = show if show in ("open", "all") else "open"
        rows = followups.list_requests(c, show)
        return page(request, "requests.html", rows=rows, show=show, prescribers=directory.search(c), patients=followups.synthetic_patients(c),
                    is_overdue=followups.is_overdue, waiting_since=followups.waiting_since, active="requests")

    @app.post("/requests/log-refill")
    def log_refill(request: Request, patient_name: str = Form(""), drug_name: str = Form(""),
                   prescriber_id: str = Form(""), prescriber_name: str = Form(""), prescriber_fax: str = Form(""),
                   detail: str = Form("")):
        user = me(request)
        try:
            rid = followups.log_refill_request(
                app.state.conn, user, patient_name, drug_name, int(prescriber_id) if prescriber_id.isdigit() else None,
                prescriber_name, prescriber_fax, detail)
        except (followups.FollowupError, directory.DirectoryError) as e:
            return back("/requests", err=str(e))
        return back("/requests", msg=f"Refill request #{rid} logged as faxed.")

    def request_action(fn, request_id: int, user: str, nxt: str, msg: str, *args):
        try:
            fn(app.state.conn, request_id, user, *args)
        except followups.FollowupError as e:
            return back(nxt, err=str(e))
        return back(nxt, msg=msg)

    @app.post("/requests/{request_id}/mark-faxed")
    def request_faxed(request: Request, request_id: int, next: str = Form("")):
        return request_action(followups.mark_faxed, request_id, me(request), _safe_next(next, "/requests"),
                              f"Follow-up #{request_id} marked as faxed.")

    @app.post("/requests/{request_id}/mark-answered")
    def request_answered(request: Request, request_id: int, answer_document_id: str = Form(""),
                         next: str = Form("")):
        user = me(request)
        ans = answer_document_id.strip().lstrip("#")
        if ans and not ans.isdigit():
            return back(_safe_next(next, "/requests"), err="Fax # must be a number from the inbox.")
        return request_action(followups.mark_answered, request_id, user, _safe_next(next, "/requests"),
                              f"Follow-up #{request_id} marked as answered.", int(ans) if ans else None)

    @app.post("/requests/{request_id}/close")
    def request_close(request: Request, request_id: int, next: str = Form("")):
        return request_action(followups.close_no_reply, request_id, me(request), _safe_next(next, "/requests"),
                              f"Follow-up #{request_id} closed without a reply.")

    # --- Settings and owner report ----------------------------------------------
    @app.get("/settings", response_class=HTMLResponse)
    def settings_view(request: Request):
        return page(request, "settings.html", values=settings.get_settings(app.state.conn),
                    fields=settings.SETTINGS, active="settings")

    @app.post("/settings")
    async def settings_save(request: Request):
        form = await request.form()
        user = me(request)
        try:
            changed = settings.save_settings(app.state.conn, user, {k: str(form.get(k, "")) for k in settings.SETTINGS})
        except settings.SettingsError as e:
            return back("/settings", err=str(e))
        return back("/settings", msg=f"Saved {len(changed)} change(s)." if changed else "No changes.")

    @app.post("/settings/reset-demo")
    def reset_demo(request: Request, mode: str = Form(""), confirm: str = Form("")):
        if not demo.is_demo(app.state.conn):
            return back("/settings", err="This install isn't in demo mode, so it can't be reset from the app. "
                                         "Ask the healthOS team.")
        if confirm.strip().upper() != "RESET":
            return back("/settings", err='Type RESET to confirm.')
        app.state.conn.close()
        result = demo.build(empty=mode == "empty")
        app.state.conn = db.connect()
        resp = back("/setup" if result["empty"] else "/login",
                    msg="Reset done. The previous database was kept in data/backups.")
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @app.get("/report", response_class=HTMLResponse)
    def report_view(request: Request, month: str = ""):
        month = month or now().astimezone().strftime("%Y-%m")
        try:
            data = report.build(app.state.conn, month)
        except ValueError as e:
            return back("/report", err=str(e))
        months = [r["m"] for r in app.state.conn.execute(
            "SELECT DISTINCT substr(received_at, 1, 7) m FROM documents ORDER BY m DESC")]
        if month not in months:
            months.insert(0, month)
        return page(request, "report.html", r=data, months=months,
                    pharmacy_name=settings.get_settings(app.state.conn)["pharmacy_name"],
                    active="report")

    @app.get("/audit", response_class=HTMLResponse)
    def audit_view(request: Request):
        rows = app.state.conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500").fetchall()
        names = {u["username"]: u["display_name"] for u in auth.list_users(app.state.conn)}
        return page(request, "audit.html", rows=rows, names=names, active="audit")

    return app
