"""Turn the pharmacy list into personalized email drafts and a call sheet.

Nothing is sent. Each draft is a .eml file that opens in Outlook as an unsent
message (and can be opened in Thunderbird or Apple Mail). A person reviews it
and clicks Send.

    python outreach/make_drafts.py                 # first emails
    python outreach/make_drafts.py --follow-up     # follow-ups (only to people already emailed)

Setup: copy outreach/sender.example.json to outreach/sender.json and fill it in.
CASL requires your name, organization, mailing address and a way to opt out
in every email, so the script refuses to run without them.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST = HERE / "pharmacies_m1r.csv"
SENDER = HERE / "sender.json"
OUT = HERE / "drafts"
REQUIRED_SENDER = ("name", "email", "organization", "mailing_address", "phone")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

FIRST = """Hi {greeting},

I'm {name}, part of a small Toronto team looking at how independent pharmacies handle incoming faxed prescriptions and refill requests, especially since PrescribeIT shut down in May.

I'm not selling anything. We're trying to learn how it really works before we build anything. Could I buy you a coffee for 15 minutes sometime in the next two weeks, at a time that suits you? We're nearby, so I can come to {pharmacy}.

Thanks,
{signature}
"""

FOLLOW_UP = """Hi {greeting},

Just bringing this back to the top of your inbox. Fifteen minutes, your time and place, no pitch. If now's a bad time, is there a better month, or another owner you'd suggest I speak with?

Thanks,
{signature}
"""

SIGNATURE = """{name}
{organization}
{mailing_address}
{phone}

If you'd rather not hear from us, just reply "no thanks" and we won't contact you again."""


def load_sender() -> dict:
    if not SENDER.exists():
        sys.exit(f"Missing {SENDER.name}. Copy sender.example.json to sender.json and fill it in.")
    sender = json.loads(SENDER.read_text(encoding="utf-8"))
    missing = [k for k in REQUIRED_SENDER if not str(sender.get(k, "")).strip() or "[" in str(sender.get(k))]
    if missing:
        sys.exit(f"Fill in these fields in sender.json (CASL requires them): {', '.join(missing)}")
    return sender


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--follow-up", action="store_true", help="draft follow-ups instead of first emails")
    args = parser.parse_args()

    sender = load_sender()
    signature = SIGNATURE.format(**sender)
    rows = list(csv.DictReader(LIST.open(encoding="utf-8")))
    OUT.mkdir(exist_ok=True)

    drafted, calls, skipped = [], [], []
    for row in rows:
        pharmacy = row["pharmacy"]
        where = f"{pharmacy} ({row['address']})"
        if row["opted_out"].strip().lower() in ("yes", "y", "true"):
            skipped.append(f"{where}: opted out")
            continue
        email = row["published_email"].strip()
        emailed = bool(row["contacted_on"].strip())
        if args.follow_up and not emailed:
            continue
        if not args.follow_up and emailed:
            skipped.append(f"{where}: already contacted on {row['contacted_on']}")
            continue
        if not email:
            calls.append(row)
            continue
        if not EMAIL_RE.match(email):
            skipped.append(f"{where}: '{email}' doesn't look like an email address")
            continue

        owner = row["owner_name"].strip()
        greeting = owner.split()[0] if owner else f"{pharmacy} team"
        msg = EmailMessage()
        msg["From"] = f"{sender['name']} <{sender['email']}>"
        msg["To"] = email
        subject = f"Quick question about faxes at {pharmacy}"
        msg["Subject"] = ("Re: " + subject) if args.follow_up else subject
        msg["X-Unsent"] = "1"  # Outlook opens this as an unsent draft
        body = FOLLOW_UP if args.follow_up else FIRST
        msg.set_content(body.format(greeting=greeting, name=sender["name"], pharmacy=pharmacy, signature=signature))
        kind = "followup" if args.follow_up else "first"
        path = OUT / f"{kind}_{slug(pharmacy)}_{slug(row['address'])}.eml"
        path.write_bytes(bytes(msg))
        drafted.append(f"{where} -> {path.name}")

    if not args.follow_up:
        sheet = [f"# Call sheet ({date.today().isoformat()})", "",
                 "No published email for these. Call Tue–Thu mid-afternoon using the phone script in",
                 "docs/interview-kit.md (section 4). Ask for the owner's name and a good time, and record",
                 "both in pharmacies_m1r.csv. If they share a business email for you to write to, add it",
                 "to the published_email column and re-run this script.", "",
                 "| Priority | Pharmacy | Address | Phone | Owner | Notes |", "|---|---|---|---|---|---|"]
        for r in sorted(calls, key=lambda r: r["priority"]):
            phone = r["phone"] or "look up / walk in"
            sheet.append(f"| {r['priority']} | {r['pharmacy']} | {r['address']} | {phone} | {r['owner_name']} | |")
        (OUT / "call_sheet.md").write_text("\n".join(sheet) + "\n", encoding="utf-8")

    print(f"Email drafts: {len(drafted)}")
    for line in drafted:
        print("  " + line)
    if not args.follow_up:
        print(f"To call instead (no published email): {len(calls)} -> drafts/call_sheet.md")
    for line in skipped:
        print("  skipped: " + line)
    print("\nNothing was sent. Open each .eml, read it, then send it yourself (10–20 a day).")
    print("After sending, put today's date in the contacted_on column so it isn't drafted twice.")


if __name__ == "__main__":
    main()
