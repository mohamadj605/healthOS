"""Web app: inbox -> review screen -> approve / reject. Run with:

    python -m uvicorn pharmafax.app:create_app --factory --reload
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import config, db, workflow
from .extract import ExtractionError, get_extractor
from .schema import DOCUMENT_TYPE_LABELS, DOCUMENT_TYPES, ENUM_FIELDS, FIELD_GROUPS, FIELDS, REQUIRED_FIELDS

HERE = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(HERE / "templates"))
TEMPLATES.env.globals.update(type_labels=DOCUMENT_TYPE_LABELS)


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
        if request.url.path.startswith("/static/"):
            return await call_next(request)
        async with db_lock:
            return await call_next(request)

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

    def page(request: Request, name: str, **ctx) -> HTMLResponse:
        ctx.update(
            request=request,
            extractor_mode=config.extractor_name() if app.state.extractor is None else app.state.extractor.name,
            msg=request.query_params.get("msg"),
            err=request.query_params.get("err"),
            reviewer=request.cookies.get("reviewer", ""),
        )
        return TEMPLATES.TemplateResponse(request, name, ctx)

    @app.get("/", response_class=HTMLResponse)
    def inbox(request: Request):
        c = app.state.conn
        docs = c.execute(
            """SELECT d.*,
                      (SELECT COUNT(*) FROM fields f WHERE f.document_id = d.id AND f.ai_confidence = 'low') AS flagged
               FROM documents d ORDER BY d.id"""
        ).fetchall()
        counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM documents GROUP BY status")}
        incomplete = c.execute(
            "SELECT COUNT(*) FROM documents WHERE status='approved' AND status_note LIKE 'Incomplete%'"
        ).fetchone()[0]
        drafts = c.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
        edits = c.execute("SELECT COUNT(*) FROM audit_log WHERE action='edit'").fetchone()[0]
        return page(request, "inbox.html", docs=docs, counts=counts, incomplete=incomplete,
                    drafts=drafts, edits=edits, total=len(docs), active="inbox")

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

    @app.get("/doc/{doc_id}", response_class=HTMLResponse)
    def review(request: Request, doc_id: int):
        c = app.state.conn
        try:
            doc = workflow.get_document(c, doc_id)
        except workflow.WorkflowError:
            raise HTTPException(404)
        fields = workflow.get_fields(c, doc_id)
        doc_type = doc["document_type"] or "other"
        attention = set(workflow.needs_attention(fields, doc_type)) if fields else set()
        drafts = c.execute("SELECT * FROM drafts WHERE document_id=? ORDER BY id", (doc_id,)).fetchall()
        history = c.execute("SELECT * FROM audit_log WHERE document_id=? ORDER BY id", (doc_id,)).fetchall()
        ids = [r["id"] for r in c.execute("SELECT id FROM documents WHERE status='needs_review' ORDER BY id")]
        next_id = next((i for i in ids if i > doc_id), None) or next((i for i in ids if i != doc_id), None)
        prev_id = next((i for i in reversed(ids) if i < doc_id), None)
        missing = []
        if doc["status"] == "approved":
            missing = workflow.missing_required({n: r["final_value"] for n, r in fields.items()}, doc_type)
        return page(
            request, "review.html", doc=doc, fields=fields, labels=FIELDS, attention=attention,
            required=set(REQUIRED_FIELDS.get(doc_type, ())), enums=ENUM_FIELDS,
            doc_types=DOCUMENT_TYPES, drafts=drafts, history=history, next_id=next_id, prev_id=prev_id,
            missing=missing, groups=FIELD_GROUPS, queue_left=len(ids), active="inbox",
        )

    @app.get("/doc/{doc_id}/image")
    def image(doc_id: int):
        try:
            doc = workflow.get_document(app.state.conn, doc_id)
        except workflow.WorkflowError:
            raise HTTPException(404)
        return FileResponse(config.synthetic_dir() / doc["filename"], media_type="image/png")

    @app.post("/doc/{doc_id}/approve")
    async def approve(request: Request, doc_id: int):
        form = await request.form()
        reviewer = str(form.get("reviewer", ""))
        values = {n: str(form.get(f"value__{n}", "")) for n in FIELDS}
        confirmed = {n for n in FIELDS if form.get(f"confirm__{n}") == "on"}
        try:
            workflow.approve(
                app.state.conn, doc_id, reviewer, values, confirmed, str(form.get("document_type", ""))
            )
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        resp = back(f"/doc/{doc_id}", msg="Transcription approved and logged.")
        resp.set_cookie("reviewer", reviewer.strip(), samesite="strict")
        return resp

    @app.post("/doc/{doc_id}/reject")
    def reject(doc_id: int, reviewer: str = Form(""), reason: str = Form("")):
        try:
            workflow.reject(app.state.conn, doc_id, reviewer, reason)
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        resp = back(f"/doc/{doc_id}", msg="Rejected and logged.")
        resp.set_cookie("reviewer", reviewer.strip(), samesite="strict")
        return resp

    @app.post("/doc/{doc_id}/draft-missing-info")
    def draft(doc_id: int, reviewer: str = Form("")):
        try:
            workflow.draft_missing_info_fax(app.state.conn, doc_id, reviewer)
        except workflow.WorkflowError as e:
            return back(f"/doc/{doc_id}", err=str(e))
        return back(f"/doc/{doc_id}", msg="Draft created. Sending is disabled in this prototype.")

    @app.get("/audit", response_class=HTMLResponse)
    def audit_view(request: Request):
        rows = app.state.conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500").fetchall()
        return page(request, "audit.html", rows=rows, active="audit")

    return app
