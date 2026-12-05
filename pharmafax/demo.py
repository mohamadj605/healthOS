"""Guided demo mode: a repeatable "Tuesday morning" for owner demos.

    python -m pharmafax.demo          # reset to the demo (asks nothing, keeps a backup)
    python -m pharmafax.demo --empty  # reset to an empty install (first-run setup page)

What the demo contains (all synthetic):
- three accounts: owner, tech and pharmacist, password DEMO_PASSWORD
- a pharmacy name, fax number and a 4:00 baseline in Settings
- last month's history at a realistic volume, so the owner report has
  numbers to show. These are ILLUSTRATIVE and the app labels them that way.
- this morning's inbox: some faxes done, one on hold whose reply just
  came in, one follow-up overdue, the rest waiting.

A reset never deletes data: the old database is moved into data/backups/,
so its append-only audit log is kept.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import auth, config, db, directory, followups, timing, workflow
from .clock import now, stamp
from .extract import MockExtractor
from .schema import FIELD_NAMES, SHORT_LABELS
from .synthetic import generate

DEMO_PASSWORD = "demo1234"
DEMO_USERS = (
    ("owner", "Dana Owner", "owner"),
    ("tech", "Sam Tech", "technician"),
    ("pharmacist", "Priya Pharmacist", "pharmacist"),
)
DEMO_SETTINGS = {
    "pharmacy_name": "Demo Community Pharmacy",
    "pharmacy_phone": "416-555-0100",
    "pharmacy_fax": "416-555-0199",
    "baseline_seconds": "240",
    "idle_cap_seconds": "600",
}
# Made-up values for details "confirmed by phone" in the demo (all synthetic).
PHONE_FILL = {
    "patient_name": "Demo Patient", "patient_dob": "1975-06-15", "drug_name": "As written on the Rx",
    "strength": "10 mg", "directions": "Take 1 tablet daily", "quantity": "30",
    "prescriber_name": "Dr. Example Clinician", "prescriber_registration_no": "FAKE-R00000",
    "date_written": date.today().isoformat(), "signature_present": "yes", "refill_decision": "approved",
}
REJECT_MIX = (("Not for our pharmacy", 4), ("Duplicate", 3), ("Unreadable, asked for resend", 2), ("Wrong patient", 1))


def _backup_database() -> Path | None:
    path = config.db_path()
    if not path.exists():
        return None
    backups = path.parent / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    dest = backups / f"app-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    shutil.move(str(path), dest)
    return dest


def _set(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))


def is_demo(conn) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key='demo_mode'").fetchone()
    return bool(row and row["value"] == "1")


def build(empty: bool = False) -> dict:
    """Back up the current database and create a fresh demo (or empty) one."""
    backup = _backup_database()
    synthetic = config.synthetic_dir()
    if not (synthetic / "manifest.json").exists():
        generate(n=60, seed=42, out_dir=synthetic)
    conn = db.connect()
    try:
        if empty:
            return {"backup": backup, "empty": True}
        for username, name, role in DEMO_USERS:
            auth.create_user(conn, "system:demo", username, name, role, DEMO_PASSWORD)
        for k, v in DEMO_SETTINGS.items():
            _set(conn, k, v)
        _set(conn, "demo_mode", "1")
        conn.commit()
        history = _seed_last_month(conn, synthetic, random.Random(2026))
        _seed_this_morning(conn, synthetic, random.Random(7))
        return {"backup": backup, "empty": False, "history_faxes": history}
    finally:
        conn.close()


# --- Last month: aggregate history for the owner report --------------------
def _utc(local_dt: datetime) -> datetime:
    return local_dt.astimezone().astimezone(timezone.utc)


def _audit_at(conn, at: datetime, actor, action, doc_id=None, field=None, before=None, after=None, note=None):
    conn.execute(
        "INSERT INTO audit_log (at, actor, document_id, action, field, before, after, note) VALUES (?,?,?,?,?,?,?,?)",
        (stamp(at), actor, doc_id, action, field, before, after, note),
    )


def _clamp_gauss(rng, mu, sigma, lo, hi) -> int:
    return int(min(hi, max(lo, rng.gauss(mu, sigma))))


def _seed_last_month(conn, synthetic: Path, rng: random.Random) -> int:
    manifest = json.loads((synthetic / "manifest.json").read_text())["files"]
    sources = sorted(manifest)
    answers = {n: json.loads((synthetic / "answers" / n.replace(".png", ".json")).read_text()) for n in sources}
    today = date.today()
    last_day = today.replace(day=1) - timedelta(days=1)
    first_day = last_day.replace(day=1)
    complete = [n for n in sources if not workflow.missing_required(answers[n]["fields"], answers[n]["document_type"])]
    staff = ["tech", "tech", "tech", "pharmacist"]
    count = 0
    day = first_day
    while day <= last_day:
        if day.weekday() < 6:  # open Monday to Saturday, quieter on Saturday
            volume = rng.randint(14, 20) if day.weekday() == 5 else rng.randint(30, 44)
            for k in range(volume):
                count += 1
                # About one fax in eight arrives missing something (illustrative).
                pool = sources if rng.random() < 0.3 else complete
                _seed_history_fax(conn, rng, day, k, pool, answers, manifest, rng.choice(staff))
            for _ in range(rng.randint(1, 4)):
                _seed_history_refill(conn, rng, day, answers, rng.choice(staff))
        day += timedelta(days=1)
    conn.commit()
    return count


def _seed_history_refill(conn, rng, day, answers, user):
    a = answers[rng.choice(sorted(answers))]["fields"]
    if not a.get("patient_name"):
        return
    faxed = _utc(datetime(day.year, day.month, day.day, 10) + timedelta(minutes=rng.randint(0, 7 * 60)))
    # Last month's requests are all settled, so this morning's overdue one stands out.
    outcome = rng.choices(["answered", "closed_no_reply"], weights=[91, 9])[0]
    closed = faxed + timedelta(hours=rng.uniform(2, 70))
    cur = conn.execute(
        "INSERT INTO requests (kind, prescriber_name, prescriber_fax, patient_name, drug_name, status, created_by,"
        " created_at, faxed_by, faxed_at, closed_by, closed_at) VALUES ('refill_request',?,?,?,?,?,?,?,?,?,?,?)",
        (a.get("prescriber_name") or "Dr. Example Clinician", a.get("prescriber_fax"), a["patient_name"],
         a.get("drug_name") or "(as on label)", outcome, user, stamp(faxed), user, stamp(faxed),
         user if closed else None, stamp(closed) if closed else None),
    )
    actor = f"user:{user}"
    _audit_at(conn, faxed, actor, "request_opened", note=f"follow-up #{cur.lastrowid} (refill request, already faxed)")
    if closed:
        _audit_at(conn, closed, actor, "request_answered" if outcome == "answered" else "request_closed_no_reply",
                  note=f"follow-up #{cur.lastrowid}")


def _seed_history_fax(conn, rng, day, k, sources, answers, manifest, user):
    src = rng.choice(sources)
    if answers[src]["document_type"] == "other" and rng.random() < 0.75:
        src = rng.choice(sources)  # non-prescription faxes are a small share (illustrative)
    ans = answers[src]
    doc_type, true = ans["document_type"], ans["fields"]
    received = _utc(datetime(day.year, day.month, day.day, 9) + timedelta(minutes=rng.randint(0, 9 * 60)))
    actor = f"user:{user}"
    cur = conn.execute(
        "INSERT INTO documents (filename, sha256, received_at, status, document_type, extractor, source_file)"
        " VALUES (?,?,?,?,?,?,?)",
        (f"archive/{day.isoformat()}/fax_{k + 1:03d}.png", manifest[src], stamp(received), "needs_review", doc_type,
         "mock", src),
    )
    doc_id = cur.lastrowid
    _audit_at(conn, received, "system", "ingest", doc_id, note="demo history")
    t = received + timedelta(minutes=rng.randint(5, 50))  # picked up from the queue
    _audit_at(conn, t, "system:mock", "extract_draft", doc_id, after=doc_type)

    # The AI draft: right most of the time, with the odd misread a person fixes.
    misread = rng.random() < 0.22
    wrong = rng.choice([n for n in FIELD_NAMES if true.get(n)]) if misread else None
    for n in FIELD_NAMES:
        ai = true.get(n)
        if n == wrong:
            ai = (ai[:-1] + "?") if len(ai) > 1 else None
        low = n == wrong or rng.random() < 0.04
        conn.execute(
            "INSERT INTO fields (document_id, name, ai_value, ai_source_text, ai_confidence, final_value)"
            " VALUES (?,?,?,?,?,?)",
            (doc_id, n, ai, ai, "low" if low else "high", true.get(n)),
        )
        if n == wrong:
            _audit_at(conn, t, actor, "edit", doc_id, n, ai, true.get(n))
        elif low:
            _audit_at(conn, t, actor, "confirm", doc_id, n, ai, ai)

    review = _clamp_gauss(rng, 80, 28, 30, 360)
    t_rev = t + timedelta(seconds=review)
    conn.execute("INSERT INTO work_timings (document_id, phase, user, started_at, ended_at, seconds) VALUES (?,?,?,?,?,?)",
                 (doc_id, "review", user, stamp(t), stamp(t_rev), review))

    if rng.random() < 0.05:
        reason = rng.choices([r for r, _ in REJECT_MIX], weights=[w for _, w in REJECT_MIX])[0]
        conn.execute("UPDATE documents SET status='rejected', status_note=? WHERE id=?", (reason, doc_id))
        _audit_at(conn, t_rev, actor, "reject", doc_id, note=reason)
        return

    missing = [SHORT_LABELS[n] for n in workflow.missing_required(true, doc_type)]
    conn.execute("UPDATE documents SET status='approved', status_note=? WHERE id=?",
                 ("Incomplete: " + ", ".join(missing) if missing else None, doc_id))
    _audit_at(conn, t_rev, actor, "approve", doc_id)

    entry = _clamp_gauss(rng, 64, 20, 20, 300)
    t_start = t_rev + timedelta(seconds=rng.randint(5, 120))
    t_ent = t_start + timedelta(seconds=entry)
    conn.execute("INSERT INTO work_timings (document_id, phase, user, started_at, ended_at, seconds) VALUES (?,?,?,?,?,?)",
                 (doc_id, "entry", user, stamp(t_start), stamp(t_ent), entry))
    conn.execute("UPDATE documents SET entered_at=?, entered_by=?, entered_on_hold=? WHERE id=?",
                 (stamp(t_ent), user, 1 if missing else 0, doc_id))
    _audit_at(conn, t_ent, actor, "entered_kroll_on_hold" if missing else "entered_kroll", doc_id)
    if not missing:
        return

    # A missing-info follow-up, faxed by hand and (usually) answered.
    faxed = t_ent + timedelta(minutes=rng.randint(2, 40))
    outcome = rng.choices(["answered", "closed_no_reply"], weights=[90, 10])[0]
    closed = faxed + timedelta(hours=rng.uniform(3, 80))
    cur = conn.execute(
        "INSERT INTO requests (kind, document_id, prescriber_name, prescriber_fax, patient_name, drug_name, detail,"
        " status, created_by, created_at, faxed_by, faxed_at, closed_by, closed_at)"
        " VALUES ('missing_info',?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (doc_id, true.get("prescriber_name"), true.get("prescriber_fax"), true.get("patient_name"), true.get("drug_name"),
         "Missing: " + ", ".join(missing), outcome, user, stamp(t_ent), user, stamp(faxed),
         user if closed else None, stamp(closed) if closed else None),
    )
    rid = cur.lastrowid
    _audit_at(conn, t_ent, actor, "request_opened", doc_id, note=f"follow-up #{rid} (missing info)")
    _audit_at(conn, faxed, actor, "request_faxed", doc_id, note=f"follow-up #{rid}")
    if outcome == "answered":
        _audit_at(conn, closed, actor, "request_answered", doc_id, note=f"follow-up #{rid}")
        conn.execute("UPDATE documents SET hold_resolved_at=?, hold_resolved_by=?, status_note=? WHERE id=?",
                     (stamp(closed), user, "Missing details received; Kroll updated", doc_id))
        _audit_at(conn, closed, actor, "hold_resolved", doc_id, note=f"follow-up #{rid}")
    elif outcome == "closed_no_reply":
        _audit_at(conn, closed, actor, "request_closed_no_reply", doc_id, note=f"follow-up #{rid}")


# --- This morning: a realistic inbox to walk through ---------------------------
def _backdate(conn, doc_id, phase, seconds):
    conn.execute(
        "UPDATE work_timings SET started_at=? WHERE document_id=? AND phase=? AND ended_at IS NULL",
        (stamp(now() - timedelta(seconds=seconds)), doc_id, phase),
    )


def _true_values(synthetic: Path, doc):
    a = json.loads((synthetic / "answers" / doc["filename"].replace(".png", ".json")).read_text())
    return a["document_type"], dict(a["fields"])


def _seed_this_morning(conn, synthetic: Path, rng: random.Random) -> None:
    workflow.ingest_synthetic(conn, synthetic)
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM documents WHERE source_file IS NULL ORDER BY received_at, id")]
    extractor = MockExtractor()
    unread = min(4, len(ids) // 6)  # the newest faxes arrived after the last batch was read
    read = ids[: len(ids) - unread]
    for i in read:
        workflow.process(conn, i, extractor)

    waiting = [i for i in read if workflow.get_document(conn, i)["status"] == "needs_review"]
    info = {i: _true_values(synthetic, workflow.get_document(conn, i)) for i in waiting}
    # Leave the newest few for the demo, plus two older ones the morning rush skipped.
    left = set(waiting[-6:]) | set(waiting[len(waiting) // 3: len(waiting) // 3 + 2])
    todo = [i for i in waiting if i not in left]
    incomplete = [i for i in todo if workflow.missing_required(info[i][1], info[i][0])]
    complete = [i for i in todo if i not in incomplete]

    def approve(doc_id):
        doc_type, values = info[doc_id]
        fields = workflow.get_fields(conn, doc_id)
        timing.start(conn, doc_id, "review", "tech")
        _backdate(conn, doc_id, "review", _clamp_gauss(rng, 75, 20, 35, 200))
        workflow.approve(conn, doc_id, "tech", values, set(workflow.needs_attention(fields, doc_type)), doc_type)
        return values

    def enter(doc_id, on_hold=False):
        timing.start(conn, doc_id, "entry", "tech")
        _backdate(conn, doc_id, "entry", _clamp_gauss(rng, 60, 15, 25, 150))
        workflow.mark_entered(conn, doc_id, "tech", on_hold=on_hold)

    # Complete faxes: done end to end, except the last two (approved, still to enter).
    for n, doc_id in enumerate(complete):
        values = approve(doc_id)
        if n < len(complete) - 2:
            enter(doc_id)
        if n < 3 and values.get("prescriber_name"):
            try:
                directory.add(conn, "tech", directory.from_final_values(values), source_doc_id=doc_id)
            except directory.DirectoryError:
                pass
    # Incomplete faxes: the first has a reply waiting to be recorded, the second a
    # draft nobody has faxed yet; earlier ones were settled by phone this morning.
    for n, doc_id in enumerate(incomplete):
        approve(doc_id)
        if n == 1:
            workflow.draft_missing_info_fax(conn, doc_id, "tech")
            continue
        enter(doc_id, on_hold=True)
        workflow.draft_missing_info_fax(conn, doc_id, "tech")
        req = followups.for_document(conn, doc_id)[-1]
        followups.mark_faxed(conn, req["id"], "tech")
        followups.mark_answered(conn, req["id"], "pharmacist")
        if n >= 2:
            workflow.resolve_hold(conn, doc_id, "tech", PHONE_FILL, "phone", "Clinic front desk (demo)")
    conn.commit()

    # A refill request faxed four days ago that the clinic hasn't answered.
    patients = followups.synthetic_patients(conn)
    if patients:
        rid = followups.log_refill_request(conn, "tech", patients[len(patients) // 2], "Atorvastatin 20 mg tablet",
                                           prescriber_name="Dr. Example Clinician", prescriber_fax="905-555-0142")
        conn.execute("UPDATE requests SET created_at=?, faxed_at=? WHERE id=?",
                     (stamp(now() - timedelta(days=4, hours=2)), stamp(now() - timedelta(days=4)), rid))
    conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--empty", action="store_true", help="reset to an empty install instead of the demo")
    args = parser.parse_args()
    r = build(empty=args.empty)
    if r["backup"]:
        print(f"Previous database kept at {r['backup']}")
    if r["empty"]:
        print("Empty install ready. Start the app and create the owner account.")
    else:
        print(f"Demo ready: {r['history_faxes']} faxes of last-month history (illustrative) plus this morning's inbox.")
        print(f"Sign in as owner, tech or pharmacist. Password: {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
