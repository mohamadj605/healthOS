"""Generate fake, fax-like pharmacy documents plus their correct answers.

Everything here is invented. Health card numbers use the FAKE-####-###-###
format, phone numbers use the fictional 555-01xx range, and every page carries
a "SYNTHETIC TEST DOCUMENT" banner.

Usage:
    python -m pharmafax.synthetic --n 60 --seed 42
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import synthetic_dir
from .schema import FIELD_NAMES

PAGE_W, PAGE_H = 1275, 1650  # US letter at 150 dpi, a typical "fine" fax

FIRST_NAMES = [
    "Avery", "Jordan", "Priya", "Mohammed", "Chen", "Olivia", "Liam", "Fatima",
    "Noah", "Amara", "Lucas", "Mei", "Daniel", "Zara", "Ethan", "Sofia",
    "Arjun", "Leah", "Omar", "Hannah", "Mateo", "Aisha", "Ryan", "Grace",
]
LAST_NAMES = [
    "Testwell", "Sampleton", "Fakerson", "Demoray", "Mockford", "Placeholt",
    "Synthwood", "Exampleby", "Dummond", "Trialsen", "Pretendall", "Proxley",
]
CLINIC_NAMES = [
    "Lakeshore Example Family Health", "Maple Sample Medical Centre",
    "Northgate Demo Clinic", "Riverside Test Family Practice",
    "Bayview Synthetic Health Group", "Harbourfront Mock Medical",
]
# Common, non-controlled medications with plausible directions. Transcribed
# as written; the software never chooses or checks these.
DRUGS = [
    ("Atorvastatin", "20 mg", "tablet", "Take 1 tablet by mouth once daily at bedtime"),
    ("Metformin", "500 mg", "tablet", "Take 1 tablet by mouth twice daily with meals"),
    ("Ramipril", "5 mg", "capsule", "Take 1 capsule by mouth once daily"),
    ("Amlodipine", "5 mg", "tablet", "Take 1 tablet by mouth once daily"),
    ("Levothyroxine", "50 mcg", "tablet", "Take 1 tablet by mouth every morning before breakfast"),
    ("Salbutamol", "100 mcg", "inhaler", "Inhale 2 puffs every 4 to 6 hours as needed"),
    ("Amoxicillin", "500 mg", "capsule", "Take 1 capsule by mouth three times daily for 7 days"),
    ("Rosuvastatin", "10 mg", "tablet", "Take 1 tablet by mouth once daily"),
    ("Pantoprazole", "40 mg", "tablet", "Take 1 tablet by mouth once daily before breakfast"),
    ("Sertraline", "50 mg", "tablet", "Take 1 tablet by mouth once daily"),
]
PHARMACY = "Main Street Sample Pharmacy"
DATE_FORMATS = ["%Y-%m-%d", "%b %d, %Y", "%d-%b-%Y"]

_FONT_CANDIDATES = {
    "typed": [
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "DejaVuSansMono.ttf",
        "cour.ttf",  # Windows
    ],
    "bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "arialbd.ttf",  # Windows
    ],
    "hand": [
        "/usr/share/fonts/truetype/freefont/FreeSerifItalic.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        "DejaVuSerif-Italic.ttf",
        "timesi.ttf",  # Windows
    ],
}


def _font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES[kind]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _phone(rng: random.Random) -> str:
    return f"{rng.choice(['416', '647', '905', '289'])}-555-01{rng.randint(0, 99):02d}"


def _health_card(rng: random.Random) -> str:
    return f"FAKE-{rng.randint(0, 9999):04d}-{rng.randint(0, 999):03d}-{rng.randint(0, 999):03d}"


def _random_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


class _Page:
    """A blank page with a cursor, drawing helpers and fax-style degradation."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.img = Image.new("L", (PAGE_W, PAGE_H), 255)
        self.draw = ImageDraw.Draw(self.img)
        self.y = 70
        self._banner()

    def _banner(self) -> None:
        f = _font("bold", 22)
        text = "SYNTHETIC TEST DOCUMENT - NOT A REAL PRESCRIPTION - FAKE DATA"
        self.draw.text((70, 25), text, font=f, fill=0)
        self.draw.text((70, PAGE_H - 50), text, font=f, fill=0)

    def line(self, text: str, kind: str = "typed", size: int = 30, gap: int = 14, x: int = 90) -> None:
        jitter = self.rng.randint(-3, 3) if kind == "hand" else 0
        self.draw.text((x + jitter, self.y + jitter), text, font=_font(kind, size), fill=0)
        self.y += size + gap

    def label_value(self, label: str, value: str, hand: bool = False) -> None:
        f_label = _font("typed", 28)
        self.draw.text((90, self.y), label, font=f_label, fill=0)
        kind, size = ("hand", 36) if hand else ("typed", 28)
        dy = -4 if hand else 0
        x = max(390, 90 + int(self.draw.textlength(label, font=f_label)) + 30)
        self.draw.text((x + self.rng.randint(-4, 4), self.y + dy), value, font=_font(kind, size), fill=0)
        self.y += 48

    def rule(self) -> None:
        self.y += 6
        self.draw.line((80, self.y, PAGE_W - 80, self.y), fill=0, width=2)
        self.y += 20

    def signature(self, present: bool) -> None:
        self.draw.text((90, self.y + 30), "Signature:", font=_font("typed", 28), fill=0)
        base_y = self.y + 70
        self.draw.line((300, base_y, 800, base_y), fill=0, width=2)
        if present:
            pts = []
            x = 320.0
            while x < 720:
                pts.append((x, base_y - 25 + 22 * math.sin(x / self.rng.uniform(9, 16)) + self.rng.uniform(-6, 6)))
                x += self.rng.uniform(5, 11)
            self.draw.line(pts, fill=0, width=3)
        self.y += 110

    def checkbox(self, label: str, checked: bool, x: int) -> None:
        self.draw.rectangle((x, self.y, x + 30, self.y + 30), outline=0, width=3)
        if checked:
            self.draw.line((x + 4, self.y + 4, x + 26, self.y + 26), fill=0, width=4)
            self.draw.line((x + 26, self.y + 4, x + 4, self.y + 26), fill=0, width=4)
        self.draw.text((x + 45, self.y), label, font=_font("typed", 28), fill=0)

    def degrade(self) -> Image.Image:
        """Make the page look faxed: slight skew, speckle, streaks, 1-bit."""
        rng = self.rng
        img = self.img.rotate(rng.uniform(-2.5, 2.5), resample=Image.BICUBIC, fillcolor=255, expand=False)
        px = img.load()
        for _ in range(rng.randint(400, 1500)):
            px[rng.randrange(PAGE_W), rng.randrange(PAGE_H)] = 0
        draw = ImageDraw.Draw(img)
        for _ in range(rng.randint(0, 2)):
            y = rng.randrange(PAGE_H)
            draw.line((0, y, PAGE_W, y), fill=rng.randint(90, 180), width=1)
        return img.convert("1")


def _clinic(rng: random.Random) -> dict:
    return {
        "clinic_name": rng.choice(CLINIC_NAMES),
        "prescriber_name": f"Dr. {rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
        "prescriber_registration_no": f"FAKE-R{rng.randint(10000, 99999)}",
        "prescriber_phone": _phone(rng),
        "prescriber_fax": _phone(rng),
    }


def _letterhead(page: _Page, c: dict) -> None:
    page.line(c["clinic_name"], kind="bold", size=40, gap=8)
    page.line("100 Example Avenue, Toronto ON  M0M 0M0", size=24, gap=6)
    page.line(f"Tel: {c['prescriber_phone']}    Fax: {c['prescriber_fax']}", size=24, gap=6)
    page.rule()


def _empty_answer() -> dict:
    return {name: None for name in FIELD_NAMES}


def _new_prescription(rng: random.Random) -> tuple[Image.Image, dict]:
    page = _Page(rng)
    c = _clinic(rng)
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    dob = _random_date(rng, date(1940, 1, 1), date(2005, 12, 31))
    written = _random_date(rng, date(2026, 6, 1), date(2026, 11, 30))
    drug, strength, form, sig = rng.choice(DRUGS)
    qty = str(rng.choice([30, 60, 90, 100, 21, 1]))
    refills = str(rng.randint(0, 5))

    # Each optional element may be missing, which is the realistic hard case.
    def present(p_missing: float = 0.1) -> bool:
        return rng.random() >= p_missing

    a = _empty_answer()
    a.update({k: c[k] for k in ("clinic_name", "prescriber_name", "prescriber_phone", "prescriber_fax")})

    _letterhead(page, c)
    page.line("PRESCRIPTION", kind="bold", size=36, gap=24)

    name_style = rng.random()
    page.label_value("Patient:", f"{last.upper()}, {first}" if name_style < 0.5 else f"{first} {last}")
    a["patient_name"] = f"{first} {last}"
    if present():
        page.label_value("DOB:", dob.strftime(rng.choice(DATE_FORMATS)))
        a["patient_dob"] = dob.isoformat()
    if present(0.2):
        hc = _health_card(rng)
        page.label_value("Health card:", hc)
        a["patient_health_card"] = hc
    if present(0.3):
        ph = _phone(rng)
        page.label_value("Patient tel:", ph)
        a["patient_phone"] = ph
    page.label_value("Date:", written.strftime(rng.choice(DATE_FORMATS)))
    a["date_written"] = written.isoformat()
    page.rule()

    page.line("Rx", kind="bold", size=44, gap=10)
    a["drug_name"] = drug
    if present(0.08):
        a["strength"] = strength
        page.line(f"{drug} {strength} {form}", kind="hand", size=40, gap=18, x=130)
    else:
        page.line(f"{drug} {form}", kind="hand", size=40, gap=18, x=130)
    a["dosage_form"] = form
    if present(0.05):
        page.line(f"Sig: {sig}", kind="hand", size=34, gap=18, x=130)
        a["directions"] = sig
    if present(0.12):
        page.line(f"Mitte: {qty}", kind="hand", size=34, gap=18, x=130)
        a["quantity"] = qty
    page.line(f"Refills: {refills}", kind="hand", size=34, gap=30, x=130)
    a["refills"] = refills
    page.rule()

    page.label_value("Prescriber:", c["prescriber_name"])
    if present(0.1):
        page.label_value("Reg. no.:", c["prescriber_registration_no"])
        a["prescriber_registration_no"] = c["prescriber_registration_no"]
    signed = present(0.15)
    page.signature(signed)
    a["signature_present"] = "yes" if signed else "no"
    return page.degrade(), {"document_type": "new_prescription", "fields": a}


def _refill_response(rng: random.Random) -> tuple[Image.Image, dict]:
    page = _Page(rng)
    c = _clinic(rng)
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    drug, strength, form, _ = rng.choice(DRUGS)
    approved = rng.random() < 0.75
    refills = str(rng.randint(1, 5)) if approved else None

    a = _empty_answer()
    page.line(PHARMACY, kind="bold", size=40, gap=8)
    page.line("REFILL AUTHORIZATION REQUEST - please complete and fax back", size=26, gap=6)
    page.rule()
    page.label_value("To:", c["prescriber_name"])
    page.label_value("Clinic:", c["clinic_name"])
    page.label_value("Clinic fax:", c["prescriber_fax"])
    page.label_value("Patient:", f"{first} {last}")
    page.label_value("Medication:", f"{drug} {strength} {form}")
    page.rule()
    page.line("PRESCRIBER RESPONSE", kind="bold", size=32, gap=20)
    page.checkbox("Approved", approved, 90)
    page.checkbox("Denied", not approved, 450)
    page.y += 60
    if approved:
        page.label_value("Refills authorized:", refills, hand=True)
    else:
        page.label_value("Reason:", rng.choice(["Patient must book appointment", "Medication changed"]), hand=True)
    signed = rng.random() >= 0.15
    page.signature(signed)

    a.update({
        "patient_name": f"{first} {last}",
        "prescriber_name": c["prescriber_name"],
        "prescriber_fax": c["prescriber_fax"],
        "clinic_name": c["clinic_name"],
        "drug_name": drug,
        "strength": strength,
        "dosage_form": form,
        "refills": refills,
        "refill_decision": "approved" if approved else "denied",
        "signature_present": "yes" if signed else "no",
    })
    return page.degrade(), {"document_type": "refill_authorization_response", "fields": a}


def _other(rng: random.Random) -> tuple[Image.Image, dict]:
    page = _Page(rng)
    c = _clinic(rng)
    _letterhead(page, c)
    page.line("FAX COVER SHEET", kind="bold", size=36, gap=24)
    page.label_value("To:", PHARMACY)
    page.label_value("From:", c["clinic_name"])
    page.label_value("Pages:", "1 (including cover)")
    page.rule()
    for text in rng.choice([
        ["Please note our office will be closed", "for the holiday on Dec 26.", "Urgent requests: call the main line."],
        ["Our clinic fax number is changing.", "Please update your records.", "Thank you."],
    ]):
        page.line(text, size=30)
    a = _empty_answer()
    a["clinic_name"] = c["clinic_name"]
    return page.degrade(), {"document_type": "other", "fields": a}


GENERATORS = [(_new_prescription, 0.6), (_refill_response, 0.25), (_other, 0.15)]


def generate(n: int = 60, seed: int = 42, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or synthetic_dir()
    (out_dir / "answers").mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    # How long ago each fax "arrived", so the inbox has realistic queue ages.
    manifest = {"seed": seed, "files": {}, "received_minutes_ago": {}}
    arrival_rng = random.Random(seed + 1)  # separate stream so fax content doesn't change
    makers, weights = zip(*GENERATORS)
    for i in range(1, n + 1):
        maker = rng.choices(makers, weights=weights)[0]
        img, answer = maker(rng)
        name = f"fax_{i:03d}.png"
        path = out_dir / name
        img.save(path, optimize=True)
        manifest["files"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        # Spread across roughly the last 5 hours, oldest first.
        manifest["received_minutes_ago"][name] = max(1, int((n - i) * 300 / n) + arrival_rng.randint(0, 4))
        (out_dir / "answers" / f"fax_{i:03d}.json").write_text(json.dumps(answer, indent=2))
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    out = generate(args.n, args.seed)
    print(f"Wrote {args.n} synthetic faxes to {out}")


if __name__ == "__main__":
    main()
