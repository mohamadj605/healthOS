# healthOS: fax intake for independent pharmacies (prototype)

> **Synthetic data only.** This is a "look, don't touch" demo. It contains no
> real patient information and must not be used with any.

Most prescriptions still reach Ontario community pharmacies by fax, and
PrescribeIT ended on May 29, 2026. Staff read each fax, retype it into the
pharmacy system and chase prescribers for missing details. This prototype shows
a different flow:

1. **Inbox.** Faxes arrive (here: generated fake faxes), oldest first, with how long each has waited.
2. **Draft.** An extractor reads each fax into fields (patient, drug as written,
   quantity, prescriber, signature present, refill decision...) and flags
   anything uncertain or missing.
3. **Review.** A staff member sees the fax beside the fields, fixes anything
   wrong, ticks each flagged field, and approves. Approval means "the
   transcription matches the page", not "fill this prescription".
4. **Enter in Kroll.** Checked values in Kroll entry order, one key per field
   to copy, a printable entry sheet, and "Entered in Kroll". An incomplete fax
   can only be entered *on hold*, waiting for the prescriber.
5. **Follow up.** A "missing information" fax draft (never sent by the app),
   tracked in Follow-ups until the clinic answers, with an over-3-days flag.
   When the reply arrives, staff add the details in Kroll and close the hold.
6. **Measure.** Time per fax against the owner's own baseline, and a monthly
   owner report with counts only, no patient data.
7. **Audit.** Every sign-in, draft, edit, confirmation, approval, rejection and
   setting change is logged with who and when, in an append-only table.

## Quick start (no API key needed)

**Windows:** double-click `start.bat` in this folder. It checks Python, installs
what's needed, builds the demo pharmacy on first run, finds a free port, starts
the app and opens your browser. If anything fails, the window stays open and
explains why, and details are saved to `startup-log.txt`.
**Mac/Linux:** run `./start.sh` (or `python3 run.py`).

**Sign in** with a demo account (password `demo1234`), or click one on the
sign-in page:

| Username | Role | Can use |
|---|---|---|
| `tech` | Technician | Inbox, review, Kroll entry, follow-ups, directory |
| `pharmacist` | Pharmacist | All of the above, plus the audit log |
| `owner` | Owner | Everything, plus settings, the monthly report and staff accounts |

The inbox opens with a five-step **demo tour** of a "Tuesday morning". Last
month is seeded with **illustrative** history so the owner report has numbers;
the app labels it as demo data everywhere it appears.

**Start over:** sign in as owner, then Settings → Demo data → Reset (or run
`python -m pharmafax.demo`). Choose "Start empty" (or `python -m pharmafax.demo
--empty`) to get the first-run screen that creates a real owner account.
Nothing is deleted: the old database, with its audit log, is moved to
`data/backups/`.

Or step by step:

```bash
pip install -r requirements.txt
python -m pharmafax.demo
python -m uvicorn pharmafax.app:create_app --factory --reload
```

By default the app uses the **mock extractor**. It reads the generator's answer
key and adds deliberate mistakes, some of them marked high confidence, so you
can demo the review screen offline and see why every field needs a human look.

## Using Claude for extraction

```bash
pip install -r requirements-dev.txt
ant auth login            # or: export ANTHROPIC_API_KEY=...
export HEALTHOS_EXTRACTOR=claude
python -m evals.run_eval --extractor claude --limit 5 --yes   # small, paid test first
python -m uvicorn pharmafax.app:create_app --factory --reload
```

Each fax is one API call. It uses structured output, so the response always
matches the field schema. The prompt tells the model to transcribe only what
is written and to mark anything unclear as low confidence.

## Measuring quality

`python -m evals.run_eval` reports document-type accuracy, field accuracy and
**unflagged errors** (fields that were wrong but marked high confidence). Those
are the dangerous ones, so a change only counts as an improvement if
unflagged errors don't go up. Results are saved to `evals/results/`.

## Customer interviews

See [docs/interview-kit.md](docs/interview-kit.md): walk-in and observation
scripts, the five blunt questions, the no-patient-data rule, and an interview log.

## Before any real patient data (not done yet)

This prototype is deliberately not ready for real data. Before a paid pilot
touches real faxes:

- [ ] Signed pilot agreement and PHIPA-compliant service provider agreement with each pharmacy
- [ ] Privacy officer named, plus a privacy policy, security summary and breach response plan
- [ ] Privacy impact assessment, plus a decision on where AI processing happens (in Canada, or disclosed and covered contractually)
- [ ] Commercial API terms, data processing agreement, and zero data retention requested from the AI provider
- [ ] Hosting, database and file storage in a Canadian cloud region, encrypted, with MFA and access logs
- [ ] Cloud fax provider that stores data in Canada
- [x] Named accounts with roles, hashed passwords, session expiry and sign-in lockout (done in the prototype)
- [ ] Sign-in hardened for hosting: HTTPS only (Secure cookies), MFA for owners, password policy agreed with the pharmacy
- [ ] Demo mode off: install with `python -m pharmafax.demo --empty` (never from a demo database, whose history is backdated and illustrative)
- [ ] CSRF tokens on every form (SameSite=Strict covers the local demo only)
- [ ] Database backups encrypted, with a retention limit (resets currently keep plain copies in `data/backups`)
- [ ] Retention and deletion policy implemented, covering printed Kroll entry sheets (they hold patient data on paper: shred after entry)
- [ ] Copy-to-clipboard reviewed with the pharmacy: values copied for Kroll stay on the pharmacy's own computer
- [ ] Free-text boxes (reject reasons, directory names, notes) checked for patient data in the privacy impact assessment
- [ ] Review of templates by a Canadian health privacy lawyer

## Scope

Administrative transcription and completeness checks only. The software does not
suggest, correct or check drugs, doses or interactions, and it does not decide
whether a prescription should be filled. Those decisions remain with the
licensed pharmacist.
