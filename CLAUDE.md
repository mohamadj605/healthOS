# healthOS: pharmacy fax intake prototype

A synthetic-data prototype of a fax inbox for independent Ontario pharmacies.
Incoming faxes are read into draft fields. A pharmacy staff member checks each
field against the page and approves it. Every action is logged.

## Hard rules (do not relax without the team agreeing in writing)

1. **Synthetic data only.** Never add, request, paste or process real patient
   data, including in tests, fixtures, screenshots, prompts or commit messages.
   All documents come from `python -m pharmafax.synthetic`. Health card numbers
   use `FAKE-####-###-###` and phone numbers use `###-555-01##`. Do not add an
   upload route, an email or fax ingest, or any other way to bring in outside
   files until the real-data checklist in the README is complete.
2. **Human in the loop.** Extractor output is always a draft (`needs_review`).
   There is no code path that sends, submits, exports or writes to another
   system. Approval needs a named person and an explicit tick on every flagged
   field. `tests/test_workflow.py::test_web_app_has_no_send_or_export_routes`
   enforces part of this. Don't weaken it.
3. **Append-only audit log.** Every state change writes to `audit_log` through
   `pharmafax/workflow.py`. The database triggers that block UPDATE and DELETE
   on `audit_log` stay.
4. **Administrative scope only, not a medical device.** The software transcribes
   and checks that paperwork is complete. It must not suggest, correct or check
   drugs, doses, directions or interactions, rank clinical urgency, or decide
   whether to fill a prescription. Prompts must keep the "transcribe only what is
   written" instruction.
5. **Data minimization.** Send the model only what a task needs. Keep the AI's
   original values (`ai_*` columns) separate from human-approved values
   (`final_value`).
6. **Secrets** come from environment variables or `ant auth login`. Never commit
   `.env`, keys or tokens.

## Layout

- `pharmafax/schema.py`: field list, required fields per document type, JSON schema, fake-data checks
- `pharmafax/synthetic.py`: fake fax generator (PNG images, answer files and a SHA-256 manifest)
- `pharmafax/extract.py`: `MockExtractor` (offline) and `ClaudeExtractor` (Claude API, structured output)
- `pharmafax/workflow.py`: ingest, extract, approve, reject and draft, all audited
- `pharmafax/app.py` + `templates/`: FastAPI web app (inbox, review screen, audit log)
- `evals/run_eval.py`: scores an extractor against the synthetic answers
- `tests/`: pytest suite (no network, no API key)

## Commands

```bash
pip install -r requirements-dev.txt                        # app + Claude reader + tests
python run.py                                              # start the demo (what start.bat runs)
python -m pharmafax.demo                                   # reset to the demo (old db kept in data/backups)
python -m pharmafax.demo --empty                           # reset to an empty install (first-run setup)
python -m uvicorn pharmafax.app:create_app --factory --reload         # http://127.0.0.1:8000
python -m pytest -q                                         # tests
python -m evals.run_eval --extractor mock                   # eval, free
python -m evals.run_eval --extractor claude --limit 5 --yes # eval, calls the API (costs money)
```

## Working conventions

- Every route except /login, /setup and /static needs a signed-in account; owner-only and
  pharmacist pages are listed in `ROLE_PAGES` in `pharmafax/app.py`. Take the acting user
  from the session (`me(request)`), never from a form field.

- Run `python -m pytest -q` before every commit.
- Any change to the extraction prompt or schema: run the eval with
  `--extractor claude` on at least 20 documents before and after, and put both
  numbers in the commit message. Watch **unflagged errors** (wrong but marked
  high confidence) more than overall accuracy.
- Keep it small. SQLite and server-rendered HTML are deliberate. Move to
  Postgres in a Canadian cloud region only when a paid pilot is signed.
- Default model is `claude-opus-5-5` (`HEALTHOS_MODEL`). Test cheaper models
  only with the eval, and only once volume makes cost matter.
