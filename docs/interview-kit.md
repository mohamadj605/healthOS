# Pharmacy interview kit

For walking into independent GTA pharmacies (about 150–400 Rx/day, many on TELUS
Kroll) to learn how they handle faxed prescriptions and expanded-scope
workflows, and whether they'd pay to fix it.

**Read the [no patient data rule](#3-team-rule-no-patient-data-before-agreements)
aloud before every visit.**

> **Fact check before you quote shutdown dates.** PrescribeIT ended
> May 29, 2026 (Canada Health Infoway). FreedomRx was reportedly retired
> May 1, 2026, but the only source we found is a replacement vendor. Confirm it
> before stating it as fact. FreedomRx mainly linked Accuro clinics with
> Shoppers/Loblaw pharmacies, so many independents never used it.

---

## 1. Walk-in and observation script

### Before you go

- [ ] Find the owner or pharmacist-in-charge's name (store sign, Google listing, or the Ontario College of Pharmacists public register).
- [ ] Print the one-page [leave-behind](leave-behind.md): what we're testing, a baseline worksheet the owner can fill in, and a name and phone number. No pitch deck and no laptop demo on the first visit: the demo (`start.bat`, demo tour) is for the second visit, set to their own baseline.
- [ ] Agree on the test price for Question 5 as a team.
- [ ] Go Tuesday to Thursday, roughly 2–4 pm. Avoid the lunch rush and closing time.

### A. The walk-in (under 60 seconds at the counter)

> "Hi, is **[Owner name]** in? … I'm **[Name]**. I'm with a small Toronto team
> looking at how independent pharmacies handle incoming faxes and refill
> requests. I'm not selling anything. I'm trying to learn how it actually works.
> Could I buy you a coffee for 15 minutes sometime this week or next? Whatever
> time suits you."

- **Busy:** "No problem. Can I leave this and call you Thursday to find a time?" Leave the page and get the best number.
- **"What are you building?":** "Possibly something that cuts the retyping and the back-and-forth faxing. But we only build it if pharmacy owners tell us it's a real problem. That's why I'm here."
- **No:** "Thanks for your time. Is there an owner you know who deals with a lot of faxes?"

### B. The 15-minute coffee

| Minutes | What you do |
|---|---|
| 0–2 | Thank them. "I'm here to learn, not to sell. Ten to fifteen minutes, and I'll stop on time." Ask if you can take notes. Say: **"Please don't show me any real prescriptions or patient details. I don't need them."** |
| 2–5 | Background: Rx per day, pharmacy software, how many people handle faxes. |
| 5–12 | The five blunt questions (section 2). Ask about the past. Follow up with "Can you walk me through the last time…?" |
| 12–14 | Ask for the observation: "Could I come back and sit near your fax area for 30 minutes on a busy afternoon? I won't look at or touch any faxes. I just want to see the steps and timing." |
| 14–15 | "Who else should I talk to?" Thank them and leave on time. |

**Interviewer rules:**
- Listen at least 80% of the time.
- Never pitch features, and never ask "Would you use…?"
- Write down their exact words, especially numbers and complaints.

### C. The 30-minute fax observation

**What to say when you arrive:**

> "I'll stay right here, out of the way. I won't look at what's on the faxes or
> take any photos. I'll just note the steps and how long they take. If there's a
> moment I shouldn't be here, wave me off."

**Where to stand:** somewhere you can see the workflow but **cannot read pages or
screens**. If you can read patient details, move.

**Observation sheet (counts, times and steps only, never content):**

| Time in | Type (as staff say it) | Pages / items | Who | Seconds to entered in Kroll | Interruptions | Problem / rework | Outgoing fax? |
|---|---|---|---|---|---|---|---|
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |

Types: new script, refill reply, prior auth, clinic notice, junk, other.
Pages / items: number of pages, and number of drugs on the fax (e.g. "2 / 3").

**Kroll entry steps (order only, never what's on screen):** write down the order
the technician fills things in (patient → prescriber → drug → sig → ...). The app's
Kroll panel uses a guessed order; this tells us the real one.

**Baseline for the owner's ROI:** the median of the "Seconds to entered in Kroll"
column is the number the owner types into Settings → "Your baseline". Every
time-saved figure in the app is shown against it.

**Quotes heard (about the process, never about patients):**

&nbsp;

&nbsp;

**Questions for quiet moments (about steps, never patients):**
- "What's the slowest part of what you just did?"
- "How often do you have to call or fax the clinic back?"
- "Is today a normal day, a busy one or a slow one?"
- "Anything you have to type twice?"

**Afterwards (in the car, not in the store):**
- [ ] Total faxes in 30 minutes, the average handling time, and the number of follow-ups.
- [ ] Rough estimate: `faxes per hour × hours open × average minutes ÷ 60 = staff hours per day on faxes`. This is for our notes, not to quote back to the owner.
- [ ] Send a thank-you message to the owner within 24 hours.

---

## 2. Five blunt questions

Ask them in this order. Each one is about **what already happened**, because
opinions about the future are cheap.

**1. "Walk me through yesterday's faxes. Roughly how many came in, who handled them, and about how long did it take altogether?"**
- Real pain: a specific number, a named person, visible frustration.
- Polite encouragement: "Oh, it's fine, we manage." Then ask: "What happens on your busiest day?"

**2. "Since the end of May, when PrescribeIT shut down, has anything changed: more faxes, more phone calls back to clinics, more errors? Did you actually use PrescribeIT or FreedomRx before?"**
- Real pain: "Dr. X's clinic went back to fax and it doubled our volume." Ask which clinics and how much more.
- "We never used it": also useful. Their pain is fax itself, not the shutdown, so pitch it that way.
- Don't lead them. If they say nothing changed, believe them.

**3. "In the last month, what did a fax mistake or a missing detail cost you: a callback, a delayed prescription, a patient waiting, a claim problem? Give me one real example."**
- Real pain: a specific story with a cost or delay attached.
- Weak signal: they can't remember one. It's an annoyance, not a priority.

**4. "What have you already tried or paid for to fix this: an extra tech, overtime, Kroll add-ons, another fax service? What happened?"**
- Real pain: they've **already spent money** on it. That's the strongest signal there is.
- Weak signal: "We've never really looked."

**5. "If something cut your fax handling time in half, with staff checking everything before it goes into Kroll, would you pay $[X]/month for a 60-day trial starting [specific date]? Who besides you would need to agree?"**
- Use the test price agreed as a team. It's illustrative, not final.
- Real pain: "Yes," or "Yes if it does X." Ask whether they'd sign a simple letter of intent this week.
- Polite encouragement: "Sounds great, send me info." **Count that as a no.** Reply: "What would need to be true for this to be a yes?"

**Four short logistics questions** (from the product plan; ask whichever you haven't
seen answered during the observation):
- "Do faxes come out on paper or on a screen? Which fax service or machine?"
- "When you ask a clinic for a refill, where does that fax come from: Kroll, or by hand?"
- "How often does one fax have several pages or several drugs?"
- "What would you need to see before faxes go to a cloud service? Who would have to sign off?"

**Expanded-scope follow-up** (only if time allows and they bring it up): "How do
you handle documentation and billing for minor ailment assessments today? Where
does time go, or where do claims get rejected?" Note it as a possible second
feature. Don't chase it on the first visit.

**What counts as a real result:** a trial commitment, a letter of intent, an
observation slot, or an introduction to another owner. Compliments don't count.

---

## 3. Team rule: no patient data before agreements

Until a signed pilot agreement and a privacy agreement are in place with that
pharmacy, and our privacy setup is complete, **no team member may see, collect,
copy, photograph, record, receive or store any personal health information
(PHI).**

**PHI includes:** any patient name, date of birth, health card number, address,
phone number, prescription, drug name tied to a person, doctor-patient details,
or anything on a real fax, label, screen or receipt.

**We never:**
- take photos or videos inside the dispensary, of faxes, screens, labels, bins or the counter
- ask for or accept a "sample" fax, even with a name covered or blacked out
- accept faxes, emails, screenshots or files of real prescriptions, even if the owner offers
- read faxes or screens during observation (stand where we can't)
- write down any patient detail in notes, even a first name or a drug
- record audio while patients or staff discuss patients
- plug a laptop or USB drive into pharmacy equipment, or log into their systems

**We only collect:** counts, times, steps, roles, frustrations, quotes about the
*process*, and the owner's business contact details.

**If offered PHI:** politely refuse. *"Thanks, but we can't take any real patient
information. Our demo uses fake data only."*

**If we see PHI by accident:** look away, don't write it down, don't repeat it,
and tell the team lead the same day so we can note what happened and change our
approach.

**What we show owners instead:** the healthOS demo running on synthetic faxes
only.

**This rule ends only when** a signed pilot and privacy agreement exist for that
specific pharmacy and the real-data checklist in the [README](../README.md) is
complete.

---

## 4. Email and phone outreach

Target list: [outreach/pharmacies_m1r.csv](../outreach/pharmacies_m1r.csv).
Best order: **email (only if an address is published) → phone call 2 business
days later → walk-in.**

### Anti-spam rules (CASL), plain English (not legal advice)

- Only email an address the **pharmacy itself publicly posts** (its website or
  Google listing), with no note next to it refusing unsolicited email, and only
  about their pharmacy business.
- Never buy lists, guess addresses (firstname@...), scrape directories in bulk,
  or use personal addresses.
- Every email includes your name, the team/company name, a **mailing address**,
  a phone number, and an opt-out line. Honour opt-outs immediately and mark
  `opted_out` in the list.
- Send by hand from a real person's address, about 10–20 a day. No blasts.
- One follow-up email at most. After that, call or walk in.
- Never fax pharmacies for outreach. The fax line is for prescriptions.
- Never ask for, or accept, real faxes or patient details by email.

### First email

> **Subject:** Quick question about faxes at [Pharmacy name]
>
> Hi [Owner first name],
>
> I'm [Your name], part of a small Toronto team looking at how independent
> pharmacies handle incoming faxed prescriptions and refill requests,
> especially since PrescribeIT shut down in May.
>
> I'm not selling anything. We're trying to learn how it really works before
> we build anything. Could I buy you a coffee for 15 minutes sometime in the
> next two weeks, at a time that suits you?
>
> Thanks,
> [Your name]
> [Team/company name] · [Mailing address] · [Phone]
>
> *If you'd rather not hear from us, just reply "no thanks" and we won't
> contact you again.*

### Follow-up (5–7 days later, once only)

> **Subject:** Re: Quick question about faxes at [Pharmacy name]
>
> Hi [Owner first name], just bringing this back to the top of your inbox.
> Fifteen minutes, your time and place, no pitch. If now's a bad time, is
> there a better month, or another owner you'd suggest I speak with?
>
> [Signature and opt-out line as above]

### Phone call (30 seconds)

> "Hi, may I speak with [Owner]? … I'm [Name], with a small Toronto team
> looking at how independent pharmacies handle faxes and refill requests. I'm
> not selling anything, just asking for 15 minutes over coffee. Is there a day
> that works? … If not, is there a good time for me to drop by?"

Call mid-afternoon Tuesday to Thursday, the same window as walk-ins. If the
person who answers says the owner is busy, ask for the best time and the
owner's name, and note both in the list.

---

## Interview log

One row per visit. Business details only, no patient information.

| Date | Pharmacy | Owner | Rx/day | Software | Faxes/day | Q2: shutdown impact | Q4: already paid to fix? | Q5 answer | Next step |
|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | |
| | | | | | | | | | | |
| | | | | | | | | | | |
