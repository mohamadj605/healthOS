# healthOS product plan: prototype to pilot-ready v1

Status: draft for team review, December 2026. **Built so far:** B1–B8, B10 and a
light B9 (reply suggestions a person confirms). Still open: full B9 (after the
"where do refill requests start?" interviews), B11–B14. Nothing here has been validated with
owners yet. Every number is an **assumption to validate** unless it is a cited fact.

## 1. Positioning

**Pitch:** "Your fax inbox, read and checked before it reaches Kroll, with every
follow-up to a clinic tracked until it's answered."

- **For:** independent Ontario community pharmacies, about 150–400 Rx/day, many on TELUS Health Kroll, where the pharmacist-owner decides alone.
- **Replaces:** reading each fax by eye, retyping it into Kroll, handwritten notes about what's missing, and remembering which clinics still owe a reply.
- **Why now:** fax is still the main channel and nobody has fixed it. PrescribeIT ended May 29, 2026, but it carried a small share, so the pitch is the fax problem itself. AI can now read faxes well enough to draft fields for a person to check.
- **Not:** clinical advice, a Kroll integration, or a fax sender. A person approves every field.

## 2. Personas and jobs to be done

| Persona | Top jobs | Main pains |
|---|---|---|
| **Owner (buyer)** | Keep the dispensary moving with current staff; avoid errors | Staff hours lost to typing and chasing; mistakes cost callbacks and patient waits; no idea how much time faxes take |
| **Technician (main user)** | Turn each fax into a correct Kroll entry fast; get missing details from clinics | Retyping; hard-to-read faxes; finding clinic fax numbers; remembering who hasn't replied |
| **Pharmacist (verifier)** | Trust that Kroll matches the page; see what's incomplete | Catching transcription errors late; chasing the same missing item twice |

## 3. What makes it marketable for a paid 60-day pilot

An owner says yes when the demo shows, on synthetic faxes:

1. **Fax to Kroll faster:** approved fields in Kroll entry order, one click to copy each one, plus a printable sheet.
2. **Nothing falls through the cracks:** every missing-info or refill request is listed with its age until the clinic answers.
3. **Proof of value:** a live "time per fax" number and a one-page monthly owner report: faxes handled, minutes saved (against *their own* baseline), follow-ups and how long they took.
4. **Safe by design:** named sign-in, every field checked by a person, a full audit trail, and a privacy agreement before any real fax.

**What they'd measure:** staff minutes per fax (before vs. during), callbacks or follow-ups per week, follow-ups unanswered after 3 days, and whether staff actually use it.

**Sequencing:** real faxes need the README privacy checklist first. So sell in two steps: a **letter of intent and a measured baseline** now, then the paid 60 days once the privacy work is done.

## 4. Ranked build backlog

Effort: S ≈ 0.5 day, M ≈ 1–2 days, L = more than 2 days (split it before building). MoSCoW is for pilot v1.

| ID | Feature | User value | Why it sells | Effort | MoSCoW |
|---|---|---|---|---|---|
| B1 | **Kroll entry panel:** approved fields in entry order, copy buttons, print sheet, "Entered in Kroll" tick | Less retyping | Closes the loop to Kroll | M | **Must** |
| B2 | **Handling-time capture** (review and entry time per fax) and an inbox KPI | None directly | Value is measurable from day 1 | M | **Must** |
| B3 | **Queue aging, oldest first** (by time only, non-clinical) | Nothing waits unseen | Cheap, visible | S | **Must** |
| B4 | **Pharmacy settings:** name, phone, fax, baseline sec per fax | Correct letterhead | The ROI baseline is the owner's own | S | **Must** |
| B5 | **Prescriber/clinic directory**, built from approved faxes (staff confirm), auto-fills fax numbers | No hunting for fax numbers | Faster follow-ups | M | **Must** |
| B6 | **Follow-up tracker:** missing-info and refill requests, drafted → faxed (staff click) → answered or closed, with aging | Know who owes what | "Fewer callbacks", visibly | M | **Must** |
| B7 | **Monthly owner report** (aggregate, printable, no patient data) | None | The renewal argument | M | **Must** |
| B8 | **User accounts and roles** (tech, pharmacist, owner) with sign-in | Accountability | Required before real data | M | **Must** (week 3) |
| B9 | **Match incoming refill replies to open requests** (suggested, a person confirms) | Replies close requests | Strong if replies get lost | M | **Should**. Promote if confirmed |
| B10 | **Guided demo mode:** reset, seeded "Tuesday morning", 5-step tour | None | Repeatable second-visit demo | S–M | **Should** |
| B11 | **Duplicate fax detection** (patient + drug + prescriber + date; generator adds resends) | No double entry | Concrete error story | M | **Should** |
| B12 | **Report a transcription problem** (pharmacist) | Feedback loop | Feeds the safety metric | S | **Should** |
| B13 | **Multi-page faxes and several drugs per fax** (schema, generator, eval) | Handles real faxes | Likely go-live blocker | L | **Should**. Re-rank after observations |
| B14 | **Landing page** with "book a demo" (static) | None | Credibility in outreach | S | **Should**. No pricing until validated |
| B15 | Real fax ingest and Canadian hosting | Real use | Go-live need | L | **Won't now** (CLAUDE.md rule 1) |
| B16 | Minor ailment documentation helper | Saves documentation time | Possible second product | L | **Won't (v1)**. Clinical-scope risk; revisit if 3+ owners raise it |

**Build order:** B1 → B2 → B3 + B4 → B5 → B6 → B7 → B8, then B10 and B9. Roughly 10–11
engineer-days. Keep `test_web_app_has_no_send_or_export_routes` green: name routes like
`/entry-sheet`, `/report` and `/requests/{id}/mark-faxed`, never with "send" or "export".

## 5. Acceptance criteria for the first five Musts

### B1 Kroll entry panel (1.5 days)
- Shown only for `approved` documents. Values come from `final_value`, never `ai_value`.
- Field order comes from one constant (`KROLL_ENTRY_ORDER` in `schema.py`). Default: patient (name, DOB, health card) → prescriber (name, registration no.) → drug as written → strength → form → sig → qty → refills → date written. The order is an assumption to check against observation.
- Each row has a Copy button. Empty fields show "Not on page".
- `GET /doc/{id}/entry-sheet` gives a print-friendly page (pharmacy name, fax #, fields, approver, time) with no app chrome.
- An "Entered in Kroll" button records `entered_kroll` in the audit log with the user. The inbox shows "Approved, not entered" as a filter.
- **UX:** right-hand panel, large monospace values, keys 1–9 copy fields.

### B2 Handling-time capture (1 day)
- New table `work_timings(document_id, user, phase['review'|'entry'], started_at, ended_at, seconds)`.
- Review: the server stamps the start on GET `/doc/{id}` (while `needs_review`) and the end on approve or reject. Entry: from opening the entry panel to "Entered in Kroll".
- Seconds are capped at an idle cap (default 10 min, assumption). Re-opening starts a new row.
- The inbox KPI shows "Median time per fax today" and "Est. time saved today = Σ(baseline − measured)". The baseline is shown next to it and labelled "your baseline".
- Test: approve after a simulated 90 s gives a 90 s row. A 2 h gap is capped.

### B4 + B5 Settings and prescriber directory (2 days)
- `/settings` holds pharmacy name, phone, fax, baseline seconds per fax and idle cap. Drafts use the pharmacy letterhead.
- Table `prescribers(id, name, registration_no, clinic_name, phone, fax, confirmed_by, confirmed_at)`.
- After approval, if registration no. (or normalized name and clinic) is new, show "Add to directory?" prefilled from final values. Nothing is saved without a click.
- When a missing-info draft has no fax number, it fills from the directory (registration no. first, then name) and shows "from directory, confirmed by X on date". If the fax on the page differs from the directory, show a notice. Never overwrite silently.
- `/directory` lists, searches and edits entries, all audited. Phone and fax must pass `is_fake_phone`.
- Test: second fax from the same prescriber auto-fills. A mismatch shows the notice.

### B6 Follow-up tracker (2 days)
- Table `requests(id, kind['missing_info'|'refill_request'], document_id NULL, prescriber_id, patient_name, drug_name, status['drafted'|'faxed'|'answered'|'closed_no_reply'], created_by/at, faxed_by/at, closed_by/at, answer_document_id)`.
- A missing-info draft creates a request. "Log refill request" is a quick form (patient, drug as written, prescriber from directory) for requests faxed from Kroll or by hand.
- Status changes only by a named person clicking ("I faxed it", "Answered by fax #", "Close, no reply"). Each is audited. Nothing is sent.
- `/requests` lists open requests oldest first, with age and an "over 3 days" highlight. The inbox KPI shows "Open follow-ups (over 3 days)".
- Test: draft → faxed → answered is audited.

### B7 Monthly owner report (1 day)
- `GET /report?month=YYYY-MM`, printable. **Aggregate counts only, no patient data.**
- Shows faxes by type and outcome; median review and entry time; estimated hours saved with the formula and baseline shown; fields corrected by reviewers; rejects by reason; follow-ups opened and answered, median days to answer, and still open over 3 days.
- Estimates are labelled. Test: matches a seeded fixture.

**B3 (queue aging):** inbox sorts oldest-first by default, shows an age badge, and counts "over 2 h". The synthetic generator needs spread-out `received_at` values.

## 6. Pricing and pilot hypotheses (illustrative only, test in interviews)

- **H1 Model:** a flat monthly fee per store, with no per-fax fees. Test price points: **$199 / $299 / $399 a month** (illustrative). Use the team's agreed Q5 price.
- **H2 Pilot:** 60 days, paid at a reduced flat fee (illustrative: $300 total), credited to the first month if they convert. Success criteria are agreed in writing at the start, and the owner can exit at any time.
- **H3 Value framing:** time saved = (baseline − measured) × faxes, priced at *the owner's own* staff cost, not ours. Never quote invented averages.
- **H4 Our cost:** AI cost per fax is unknown. Measure it from eval runs before fixing the price.

**Pilot success metrics (agree with the owner up front):**
- Adoption: at least 80% of incoming faxes go through healthOS by week 3.
- Speed: median handling time per fax (review + entry, from B2) at least 30% below the owner's observed baseline (hypothesis).
- Follow-ups: every missing-info or refill request is tracked, and none sits over 5 days without action.
- Safety: no healthOS transcription error reaches a filled prescription (from B12 reports and the pharmacist), and unflagged errors stay at or below the eval baseline.
- Commercial: the owner converts to paid and introduces at least one other owner.

## 7. Risks and open questions

| Risk / question | Validate with |
|---|---|
| Savings are too small because Kroll typing is still manual | Observation: "Seconds to entered in Kroll"; Q1 |
| Callbacks and missing info aren't painful enough to pay for | Q3; observation "Outgoing fax?" column |
| Willingness to pay, and the right price | Q4 (already paid to fix?), Q5 |
| Owner isn't the only decision maker (banner, IT, partner) | Q5 "Who besides you would need to agree?" |
| PrescribeIT shutdown story is weak | Q2. If they never used it, pitch fax itself |
| Kroll or TELUS ships its own fax tool, or add-ons already cover this | Q4 ("Kroll add-ons") |
| **How faxes arrive** (paper machine, e-fax, a Kroll fax module): this decides ingest effort | **Not in the kit. Add:** "Do faxes come out on paper or on a screen? Which service?" |
| **Where outgoing refill requests start** (Kroll-generated?), which decides B6 and B9 | **Add:** "When you ask a clinic for a refill, where does that fax come from?" |
| Multi-page faxes and several drugs per fax (B13) | **Add a "pages / items" column** to the observation sheet |
| Kroll field entry order (B1) | Observation, steps only, never screen content |
| Owner comfort with AI or cloud processing | **Add:** "What would you need to see before faxes go to a cloud service?" |
| Privacy work delays the pilot start | Internal. Run the README checklist in parallel |
| Scope creep into clinical suggestions | Internal guardrail (CLAUDE.md rule 4). B16 stays out of v1 |
| Demand for the expanded-scope helper | Expanded-scope follow-up question |
