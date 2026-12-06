#!/usr/bin/env python3
"""make_claims.py - Synthetic Indian health claim document generator.

Generates FAKE claim files for testing the claims review prototype:
  - hospital bill (one page, image)
  - discharge summary (one page, image)
  - policy clause sheet (one page, image, per claim)
  - answer_key.json with every field value AND the exact quote string
    that appears in the document (for the "quote or drop" check)

Clean and "messy scan" variants (skew, blur, noise, stain, jpeg artifacts).

All names, hospitals, policy numbers and amounts are invented.
No real patient data anywhere.

Usage (Windows PowerShell):
    py -m pip install pillow
    py make_claims.py
    py make_claims.py --out my_claims --seed 42

Output (default folder: synthetic_claims):
    synthetic_claims/
      answer_key.json
      claim_001_arjun_mehta/
        bill_clean.png
        bill_messy.png
        discharge_summary_clean.png
        discharge_summary_messy.png
        policy_clauses_clean.png
        claim_001_clean.pdf        (all three clean pages in one PDF)
      claim_002_priya_nair/ ...
      claim_003_rohan_iyer/ ...

Only dependency: Pillow. Python 3.9+.
"""

from __future__ import annotations

import argparse
import datetime
import io
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

# ---------------------------------------------------------------- config

PAGE_W, PAGE_H = 1240, 1754          # A4 at ~150 dpi
MARGIN = 90
INK = (25, 25, 25)
GRAY = (110, 110, 110)
RULE = (60, 60, 60)
HEADER_BG = (232, 236, 242)

FONT_CANDIDATES = {
    "regular": [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ],
    "bold": [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ],
}

_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = ("bold" if bold else "regular", size)
    if key in _font_cache:
        return _font_cache[key]
    for path in FONT_CANDIDATES[key[0]]:
        try:
            font = ImageFont.truetype(path, size)
            _font_cache[key] = font
            return font
        except (OSError, IOError):
            continue
    # Last resort: Pillow built-in bitmap font (small, but never crashes).
    print("WARNING: no TrueType font found, using Pillow default font.")
    font = ImageFont.load_default()
    _font_cache[key] = font
    return font


# ---------------------------------------------------------------- helpers

def inr(amount: float) -> str:
    """Format a number Indian style: Rs. 1,23,456.00"""
    whole, _, frac = f"{amount:.2f}".partition(".")
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        parts = []
        while len(rest) > 2:
            parts.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.insert(0, rest)
        whole = ",".join(parts + [last3])
    return f"Rs. {whole}.{frac}"


def wrap_text(draw: ImageDraw.ImageDraw, s: str, font, max_w: int) -> list[str]:
    words = s.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


class Page:
    """One A4 page; records every string drawn so the answer key can be
    self-checked (every quote must really be on the page)."""

    def __init__(self) -> None:
        self.img = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
        self.draw = ImageDraw.Draw(self.img)
        self.drawn: list[str] = []

    def text(self, x, y, s, size=22, bold=False, fill=INK):
        font = load_font(size, bold)
        self.draw.text((x, y), s, font=font, fill=fill)
        self.drawn.append(s)

    def text_right(self, x_right, y, s, size=22, bold=False, fill=INK):
        font = load_font(size, bold)
        w = self.draw.textlength(s, font=font)
        self.draw.text((x_right - w, y), s, font=font, fill=fill)
        self.drawn.append(s)

    def text_center(self, y, s, size=22, bold=False, fill=INK):
        font = load_font(size, bold)
        w = self.draw.textlength(s, font=font)
        self.draw.text(((PAGE_W - w) / 2, y), s, font=font, fill=fill)
        self.drawn.append(s)

    def hline(self, y, x0=MARGIN, x1=PAGE_W - MARGIN, width=2, fill=RULE):
        self.draw.line([(x0, y), (x1, y)], fill=fill, width=width)

    def paragraph(self, x, y, s, max_w, size=22, line_h=30, fill=INK, bold=False):
        font = load_font(size, bold)
        for line in wrap_text(self.draw, s, font, max_w):
            self.draw.text((x, y), line, font=font, fill=fill)
            self.drawn.append(line)
            y += line_h
        return y


def draw_signature(page: Page, x, y, w, rng: random.Random):
    """A squiggle that looks a bit like a signature. Pure decoration."""
    pts = []
    cx, cy = x, y + 18
    for _ in range(w // 6):
        cx += 6
        cy = max(y + 4, min(y + 36, cy + rng.randint(-9, 9)))
        pts.append((cx, cy))
    page.draw.line(pts, fill=(25, 25, 90), width=2)


def hospital_header(page: Page, h: dict, doc_title: str) -> int:
    y = 60
    page.text_center(y, h["name"], size=34, bold=True)
    page.text_center(y + 48, h["address"], size=20, fill=GRAY)
    page.text_center(y + 78, f"Phone: {h['phone']}   Email: {h['email']}   GSTIN: {h['gstin']}",
                     size=20, fill=GRAY)
    page.hline(y + 118)
    page.text_center(y + 134, doc_title, size=28, bold=True)
    page.hline(y + 178)
    return y + 200


# ---------------------------------------------------------------- renderers

def render_bill(c: dict) -> tuple[Image.Image, list[str]]:
    p = Page()
    y = hospital_header(p, c["hospital"], "HOSPITAL BILL / TAX INVOICE")

    left = [
        ("Bill No", c["bill_number"]),
        ("Bill Date", c["bill_date"]),
        ("Patient Name", c["patient_name"]),
        ("Age / Gender", f"{c['age']} years / {c['gender']}"),
        ("UHID", c["uhid"]),
    ]
    right = [
        ("Admission Date", c["admission_date"]),
        ("Discharge Date", c["discharge_date"]),
        ("Room Type", c["room_type"]),
        ("Treating Doctor", c["doctor"]),
        ("Policy No", c["policy_number"]),
    ]
    for i, (label, value) in enumerate(left):
        p.text(MARGIN, y + i * 32, f"{label}: {value}", size=21)
    for i, (label, value) in enumerate(right):
        p.text(640, y + i * 32, f"{label}: {value}", size=21)
    y += 5 * 32 + 26

    # table header
    p.draw.rectangle([MARGIN, y, PAGE_W - MARGIN, y + 42], fill=HEADER_BG)
    p.text(MARGIN + 10, y + 8, "S.No", size=20, bold=True)
    p.text(170, y + 8, "Description", size=20, bold=True)
    p.text_right(800, y + 8, "Qty", size=20, bold=True)
    p.text_right(930, y + 8, "Rate", size=20, bold=True)
    p.text_right(PAGE_W - MARGIN - 10, y + 8, "Amount", size=20, bold=True)
    p.drawn += ["S.No", "Description", "Qty", "Rate", "Amount"]
    y += 42

    for i, item in enumerate(c["line_items"], start=1):
        p.text(MARGIN + 10, y + 8, str(i), size=20)
        p.text(170, y + 8, item["description"], size=20)
        p.text_right(800, y + 8, str(item["qty"]), size=20)
        p.text_right(930, y + 8, inr(item["rate"]), size=20)
        p.text_right(PAGE_W - MARGIN - 10, y + 8, inr(item["amount"]), size=20)
        p.hline(y + 40, width=1, fill=(200, 200, 200))
        y += 40
    p.hline(y)

    y += 14
    p.text_right(PAGE_W - MARGIN - 10, y, inr(c["subtotal"]), size=21)
    p.text(640, y, "Subtotal", size=21, bold=True)
    y += 34
    if c["discount"]:
        p.text(640, y, "Less: Discount", size=21)
        p.text_right(PAGE_W - MARGIN - 10, y, inr(c["discount"]), size=21)
        y += 34
    p.draw.rectangle([620, y - 4, PAGE_W - MARGIN, y + 36], fill=HEADER_BG)
    p.text(640, y + 4, "Grand Total", size=23, bold=True)
    p.text_right(PAGE_W - MARGIN - 10, y + 4, inr(c["grand_total"]), size=23, bold=True)
    y += 70

    p.text(MARGIN, y, "Payment Mode: Cashless (pre-authorised)", size=20)
    p.text(MARGIN, y + 30, "Remarks: Bills generated at discharge. Please quote Bill No in correspondence.", size=20)

    draw_signature(p, PAGE_W - MARGIN - 240, PAGE_H - 210, 200, c["rng"])
    p.text(PAGE_W - MARGIN - 250, PAGE_H - 150, "Authorised Signatory", size=20)
    p.text(MARGIN, PAGE_H - 150, "This is a computer generated bill.", size=18, fill=GRAY)
    return p.img, p.drawn


def render_discharge(c: dict) -> tuple[Image.Image, list[str]]:
    p = Page()
    y = hospital_header(p, c["hospital"], "DISCHARGE SUMMARY")

    rows = [
        ("Patient Name", c["patient_name"]),
        ("Age / Gender", f"{c['age']} years / {c['gender']}"),
        ("UHID", c["uhid"]),
        ("Date of Admission", c["admission_date"]),
        ("Date of Discharge", c["discharge_date"]),
        ("Consultant", c["doctor"]),
        ("Primary Diagnosis", c["diagnosis_primary"]),
        ("Secondary Diagnosis", c["diagnosis_secondary"]),
        ("Procedure", c["procedure"]),
    ]
    for label, value in rows:
        p.text(MARGIN, y, f"{label}:", size=22, bold=True)
        font = load_font(22)
        for line in wrap_text(p.draw, value, font, PAGE_W - MARGIN - 430):
            p.text(430, y, line, size=22)
            y += 36
    y += 18

    max_w = PAGE_W - 2 * MARGIN
    for heading, body in [
        ("History", c["history"]),
        ("Course in Hospital", c["course"]),
        ("Condition at Discharge", c["condition_at_discharge"]),
    ]:
        p.text(MARGIN, y, heading, size=23, bold=True)
        y += 34
        y = p.paragraph(MARGIN, y, body, max_w, size=21, line_h=30)
        y += 16

    p.text(MARGIN, y, "Discharge Advice", size=23, bold=True)
    y += 36
    for advice in c["advice"]:
        p.text(MARGIN + 10, y, "- " + advice, size=21)
        y += 32
    y += 10
    p.text(MARGIN, y, f"Follow-up: {c['follow_up']}", size=21)

    draw_signature(p, PAGE_W - MARGIN - 240, PAGE_H - 210, 200, c["rng"])
    p.text(PAGE_W - MARGIN - 250, PAGE_H - 150, c["doctor"], size=20)
    p.text(PAGE_W - MARGIN - 250, PAGE_H - 118, "Consultant", size=18, fill=GRAY)
    return p.img, p.drawn


def render_policy(c: dict, clauses: list[dict]) -> tuple[Image.Image, list[str]]:
    p = Page()
    y = 60
    p.text_center(y, "Swasthya Shield Gold", size=34, bold=True)
    p.text_center(y + 46, "Policy Wording - Extract for Claim Review", size=22, fill=GRAY)
    p.hline(y + 90)
    y += 110
    p.text(MARGIN, y, f"Policy No: {c['policy_number']}", size=22, bold=True)
    p.text(640, y, f"Policy Inception Date: {c['policy_inception']}", size=22, bold=True)
    y += 34
    p.text(MARGIN, y, f"Insured Person: {c['patient_name']}", size=22)
    p.text(640, y, f"Sum Insured: {inr(500000)} per policy year", size=22)
    y += 50

    max_w = PAGE_W - 2 * MARGIN
    for cl in clauses:
        p.text(MARGIN, y, f"{cl['id']} - {cl['title']}", size=22, bold=True)
        y += 32
        y = p.paragraph(MARGIN + 16, y, cl["text"], max_w - 16, size=20, line_h=28)
        y += 18

    p.text(MARGIN, PAGE_H - 120,
           "This extract lists the clauses used by the claim review prototype. Fake policy, synthetic data.",
           size=18, fill=GRAY)
    return p.img, p.drawn


# ---------------------------------------------------------------- messy scan

def make_messy(img: Image.Image, rng: random.Random) -> Image.Image:
    img = img.convert("RGB")
    img = img.rotate(rng.uniform(-2.2, 2.2), Image.BICUBIC, expand=False,
                     fillcolor=(255, 255, 255))
    img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.72, 0.9))
    img = img.filter(ImageFilter.GaussianBlur(radius=rng.uniform(0.5, 1.1)))

    if rng.random() < 0.7:  # coffee / tea stain
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        cx, cy = rng.randint(100, PAGE_W - 300), rng.randint(100, PAGE_H - 300)
        rw, rh = rng.randint(80, 220), rng.randint(60, 180)
        od.ellipse([cx, cy, cx + rw, cy + rh], fill=(145, 95, 30, rng.randint(18, 34)))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    px = img.load()  # scanner speckle
    for _ in range((PAGE_W * PAGE_H) // 700):
        x, y = rng.randrange(PAGE_W), rng.randrange(PAGE_H)
        v = rng.randint(0, 130)
        px[x, y] = (v, v, v)

    buf = io.BytesIO()  # jpeg artifacts, like a phone photo re-saved
    img.save(buf, "JPEG", quality=45)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


# ---------------------------------------------------------------- data

POLICY_CLAUSES = [
    {"id": "C1.1", "title": "Scope of cover",
     "text": "This policy covers inpatient hospitalisation expenses for a continuous stay of at least 24 hours in a hospital, up to the sum insured."},
    {"id": "C2.1", "title": "Sum insured",
     "text": "The sum insured is Rs. 5,00,000 per policy year per insured person. Claims above the sum insured are payable only up to the sum insured."},
    {"id": "C3.1", "title": "Pre-existing diseases",
     "text": "Pre-existing diseases are covered only after a waiting period of 36 months of continuous coverage from the policy inception date."},
    {"id": "C3.2", "title": "Room rent limit",
     "text": "Room rent is covered up to Rs. 5,000 per day. If the actual room rent exceeds this limit, associated medical expenses are payable in the same proportion."},
    {"id": "C4.1", "title": "Specific procedures waiting period",
     "text": "Cataract, joint replacement and hernia surgeries are covered only after a waiting period of 24 months from the policy inception date."},
    {"id": "C5.1", "title": "Non-payable items",
     "text": "Attendant food charges, toiletries, and items listed in Annexure I of the policy wording are not payable."},
    {"id": "C6.1", "title": "Co-payment",
     "text": "A co-payment of 10% applies to every claim for insured persons aged above 60 years at the time of admission."},
    {"id": "C7.1", "title": "Claim documents",
     "text": "Every claim must include the final hospital bill with break-up, the discharge summary, and the policy copy. Incomplete documents may delay settlement."},
]

HOSPITALS = {
    "sunrise": {"name": "Sunrise Multispeciality Hospital",
                "address": "3rd Floor, FC Road, Shivajinagar, Pune, Maharashtra 411005",
                "phone": "020-4890 1122", "email": "billing@sunrisehospital.example.in",
                "gstin": "27AAACS1234A1Z5"},
    "lakeview": {"name": "Lakeview Hospital",
                 "address": "18 Marine Drive, Ernakulam, Kochi, Kerala 682011",
                 "phone": "0484-301 7788", "email": "accounts@lakeviewhospital.example.in",
                 "gstin": "32AAACL5678B1Z3"},
    "hillcare": {"name": "Hillcare Childrens Hospital",
                 "address": "42 Residency Road, Ashok Nagar, Bengaluru, Karnataka 560025",
                 "phone": "080-4123 9900", "email": "billing@hillcare.example.in",
                 "gstin": "29AAACH9012C1Z8"},
}


def build_claims(rng: random.Random) -> list[dict]:
    """Three fixed scenarios. Amounts are computed so the printed bill,
    the totals and the answer key can never disagree."""
    claims = []

    def claim(**kw):
        items = kw.pop("line_items")
        for it in items:
            it["amount"] = it["qty"] * it["rate"]
        subtotal = sum(it["amount"] for it in items)
        discount = kw.pop("discount", 0)
        kw.update(line_items=items, subtotal=subtotal, discount=discount,
                  grand_total=subtotal - discount, rng=rng)
        claims.append(kw)
        return kw

    claim(
        claim_id="CLM-2026-0001", folder="claim_001_arjun_mehta",
        hospital=HOSPITALS["sunrise"],
        patient_name="Arjun Mehta", age=34, gender="Male", uhid="UH-26-104382",
        policy_number="POL-SG-88123456", policy_inception="10-04-2024",
        admission_date="12-09-2026", discharge_date="16-09-2026",
        bill_number="BILL/2026/09182", bill_date="16-09-2026",
        room_type="Deluxe", doctor="Dr. Kavita Deshpande",
        diagnosis_primary="Acute appendicitis",
        diagnosis_secondary="None",
        procedure="Laparoscopic appendectomy (13-09-2026)",
        history="Presented with pain in the right lower abdomen for 2 days with vomiting and low grade fever.",
        course="Admitted and evaluated. Underwent laparoscopic appendectomy on 13-09-2026 under general anaesthesia. Post-operative recovery was uneventful and oral intake was resumed on day 2.",
        condition_at_discharge="Stable. Afebrile, vitals normal, wound healthy.",
        advice=["Continue antibiotics for 5 days as prescribed.",
                "Avoid heavy lifting for 4 weeks.",
                "Keep the wound dry; dressing change after 3 days."],
        follow_up="Surgical OPD after 7 days for suture removal.",
        line_items=[
            {"description": "Room rent (Deluxe) - per day", "qty": 4, "rate": 6500},
            {"description": "Surgeon fee - Laparoscopic appendectomy", "qty": 1, "rate": 45000},
            {"description": "Anaesthetist fee", "qty": 1, "rate": 12000},
            {"description": "Operation theatre charges", "qty": 1, "rate": 18000},
            {"description": "Medicines and consumables", "qty": 1, "rate": 8500},
            {"description": "Laboratory investigations", "qty": 1, "rate": 6200},
            {"description": "Radiology - USG abdomen", "qty": 1, "rate": 1800},
            {"description": "Attendant food charges", "qty": 1, "rate": 2400},
            {"description": "Nursing charges", "qty": 4, "rate": 1000},
        ],
        discount=2000,
        expected_flags=[
            {"clause_id": "C3.2", "clause_title": "Room rent limit",
             "evidence": "Room rent (Deluxe) - per day",
             "reason": "Room rent of Rs. 6,500 per day exceeds the policy limit of Rs. 5,000 per day.",
             "expected_wording": "possible issue, see clause C3.2"},
            {"clause_id": "C5.1", "clause_title": "Non-payable items",
             "evidence": "Attendant food charges",
             "reason": "Attendant food charges are listed as non-payable.",
             "expected_wording": "possible issue, see clause C5.1"},
        ],
    )

    claim(
        claim_id="CLM-2026-0002", folder="claim_002_priya_nair",
        hospital=HOSPITALS["lakeview"],
        patient_name="Priya Nair", age=58, gender="Female", uhid="UH-26-087731",
        policy_number="POL-SG-77129834", policy_inception="15-01-2025",
        admission_date="09-02-2026", discharge_date="10-02-2026",
        bill_number="BILL/2026/04417", bill_date="10-02-2026",
        room_type="Single", doctor="Dr. Suresh Menon",
        diagnosis_primary="Senile cataract, right eye",
        diagnosis_secondary="Type 2 diabetes mellitus - known case for 8 years, on oral medication",
        procedure="Phacoemulsification with foldable IOL implantation, right eye (09-02-2026)",
        history="Complained of gradual painless blurring of vision in the right eye for 1 year. Known case of type 2 diabetes mellitus for 8 years, on oral hypoglycaemic agents.",
        course="Admitted for day care surgery. Underwent phacoemulsification with foldable intraocular lens implantation in the right eye on 09-02-2026 under local anaesthesia. Blood sugars remained controlled during the stay.",
        condition_at_discharge="Stable. Eye patch in place, no pain, vision improving.",
        advice=["Instill prescribed eye drops 4 times a day for 2 weeks.",
                "Do not rub the operated eye.",
                "Avoid head bath for 5 days."],
        follow_up="Ophthalmology OPD after 1 week and after 4 weeks.",
        line_items=[
            {"description": "Room rent (Single) - per day", "qty": 1, "rate": 4500},
            {"description": "Phacoemulsification with foldable IOL (right eye)", "qty": 1, "rate": 38000},
            {"description": "Surgeon fee", "qty": 1, "rate": 15000},
            {"description": "Operation theatre charges", "qty": 1, "rate": 8000},
            {"description": "Medicines and consumables", "qty": 1, "rate": 3200},
            {"description": "Laboratory investigations", "qty": 1, "rate": 2500},
        ],
        expected_flags=[
            {"clause_id": "C4.1", "clause_title": "Specific procedures waiting period",
             "evidence": "Phacoemulsification with foldable IOL (right eye)",
             "reason": "Cataract surgery on 09-02-2026 is about 13 months after policy inception 15-01-2025, inside the 24-month waiting period.",
             "expected_wording": "possible issue, see clause C4.1"},
            {"clause_id": "C3.1", "clause_title": "Pre-existing diseases",
             "evidence": "known case for 8 years",
             "reason": "Discharge summary records type 2 diabetes for 8 years; policy is about 13 months old, inside the 36-month pre-existing waiting period.",
             "expected_wording": "possible issue, see clause C3.1"},
        ],
    )

    claim(
        claim_id="CLM-2026-0003", folder="claim_003_rohan_iyer",
        hospital=HOSPITALS["hillcare"],
        patient_name="Rohan Iyer", age=7, gender="Male", uhid="UH-26-112940",
        policy_number="POL-SG-66041287", policy_inception="01-06-2022",
        admission_date="03-07-2026", discharge_date="07-07-2026",
        bill_number="BILL/2026/12765", bill_date="07-07-2026",
        room_type="Semi-private", doctor="Dr. Anitha Rao",
        diagnosis_primary="Dengue fever without warning signs",
        diagnosis_secondary="None",
        procedure="Conservative management (no surgery)",
        history="Brought with high grade fever, body ache and reduced appetite for 4 days.",
        course="Admitted and evaluated. Dengue NS1 antigen was positive. Managed with intravenous fluids, antipyretics and daily platelet monitoring. Platelet count recovered to 1.6 lakh before discharge and fever settled.",
        condition_at_discharge="Stable. Afebrile for 48 hours, good oral intake.",
        advice=["Plenty of oral fluids.",
                "Paracetamol only if fever returns; avoid ibuprofen and aspirin.",
                "Watch for warning signs: bleeding, severe abdominal pain, persistent vomiting."],
        follow_up="Paediatric OPD after 5 days with repeat platelet count.",
        line_items=[
            {"description": "Room rent (Semi-private) - per day", "qty": 4, "rate": 4000},
            {"description": "Doctor consultation charges", "qty": 4, "rate": 1500},
            {"description": "Laboratory investigations (Dengue NS1, CBC, platelet)", "qty": 1, "rate": 7800},
            {"description": "IV fluids and medicines", "qty": 1, "rate": 5400},
            {"description": "Nursing charges", "qty": 4, "rate": 1000},
        ],
        expected_flags=[],  # control claim: a good pipeline flags nothing here
    )

    return claims


# ---------------------------------------------------------------- answer key

def build_answer_key(claims: list[dict], drawn: dict[str, dict[str, list[str]]],
                     out_dir: Path) -> dict:
    key = {
        "generator": "make_claims.py v2 (adds diagnosis_secondary, history_text)",
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "note": ("All data is synthetic. 'quote' values must appear word for word "
                 "in the matching clean document; messy scans may break exact "
                 "matching (that is the point of the messy variant)."),
        "policy_clauses": POLICY_CLAUSES,
        "claims": [],
    }
    for c in claims:
        f = c["folder"]
        fields = {
            "patient_name":          {"value": c["patient_name"], "quote": c["patient_name"], "document": "discharge_summary"},
            "age":                   {"value": c["age"], "quote": f"{c['age']} years", "document": "discharge_summary"},
            "gender":                {"value": c["gender"], "quote": c["gender"], "document": "discharge_summary"},
            "uhid":                  {"value": c["uhid"], "quote": c["uhid"], "document": "hospital_bill"},
            "policy_number":         {"value": c["policy_number"], "quote": c["policy_number"], "document": "policy_clauses"},
            "policy_inception_date": {"value": c["policy_inception"], "quote": c["policy_inception"], "document": "policy_clauses"},
            "hospital_name":         {"value": c["hospital"]["name"], "quote": c["hospital"]["name"], "document": "hospital_bill"},
            "admission_date":        {"value": c["admission_date"], "quote": c["admission_date"], "document": "hospital_bill"},
            "discharge_date":        {"value": c["discharge_date"], "quote": c["discharge_date"], "document": "hospital_bill"},
            "treating_doctor":       {"value": c["doctor"], "quote": c["doctor"], "document": "discharge_summary"},
            "diagnosis_primary":     {"value": c["diagnosis_primary"], "quote": c["diagnosis_primary"], "document": "discharge_summary"},
            "procedure":             {"value": c["procedure"], "quote": c["procedure"], "document": "discharge_summary"},
            "bill_number":           {"value": c["bill_number"], "quote": c["bill_number"], "document": "hospital_bill"},
            "grand_total":           {"value": c["grand_total"], "quote": inr(c["grand_total"]), "document": "hospital_bill"},
            "room_type":             {"value": c["room_type"], "quote": c["room_type"], "document": "hospital_bill"},
            # rule R4 (pre-existing waiting, C3.1) reads these two
            "diagnosis_secondary":   {"value": c["diagnosis_secondary"], "quote": c["diagnosis_secondary"], "document": "discharge_summary"},
            "history_text":          {"value": c["history"], "quote": c["history"], "document": "discharge_summary"},
        }
        key["claims"].append({
            "claim_id": c["claim_id"],
            "documents": {
                "hospital_bill":      {"clean": f"{f}/bill_clean.png", "messy": f"{f}/bill_messy.png"},
                "discharge_summary":  {"clean": f"{f}/discharge_summary_clean.png", "messy": f"{f}/discharge_summary_messy.png"},
                "policy_clauses":     {"clean": f"{f}/policy_clauses_clean.png"},
                "combined_pdf":       f"{f}/{f.split('_')[0]}_{f.split('_')[1]}_clean.pdf",
            },
            "fields": fields,
            "bill_line_items": [
                {"description": it["description"], "qty": it["qty"], "rate": it["rate"],
                 "amount": it["amount"], "description_quote": it["description"],
                 "amount_quote": inr(it["amount"])}
                for it in c["line_items"]
            ],
            "expected_flags": c["expected_flags"],
        })

    # self-check: every quote must appear in the page text we actually drew
    problems = []
    for ck, c in zip(key["claims"], claims):
        for name, fld in ck["fields"].items():
            hay = " ".join(drawn[c["claim_id"]][fld["document"]])
            if str(fld["quote"]) not in hay:
                problems.append(f"{c['claim_id']}.{name}: quote not found in {fld['document']}")
        for it in ck["bill_line_items"]:
            hay = " ".join(drawn[c["claim_id"]]["hospital_bill"])
            if it["description_quote"] not in hay or it["amount_quote"] not in hay:
                problems.append(f"{c['claim_id']} line item quote missing: {it['description']}")
    if problems:
        raise SystemExit("SELF-CHECK FAILED (bug in the generator):\n" + "\n".join(problems))
    key["self_check"] = "passed: every quote string appears in its clean document"
    return key


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description="Generate synthetic Indian health claim documents.")
    ap.add_argument("--out", default="synthetic_claims", help="output folder (default: synthetic_claims)")
    ap.add_argument("--seed", type=int, default=7, help="random seed for messiness/signatures (default: 7)")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    claims = build_claims(rng)
    drawn: dict[str, dict[str, list[str]]] = {}

    for c in claims:
        cdir = out / c["folder"]
        cdir.mkdir(parents=True, exist_ok=True)
        drawn[c["claim_id"]] = {}

        bill_img, drawn[c["claim_id"]]["hospital_bill"] = render_bill(c)
        dis_img, drawn[c["claim_id"]]["discharge_summary"] = render_discharge(c)
        pol_img, drawn[c["claim_id"]]["policy_clauses"] = render_policy(c, POLICY_CLAUSES)

        bill_img.save(cdir / "bill_clean.png")
        dis_img.save(cdir / "discharge_summary_clean.png")
        pol_img.save(cdir / "policy_clauses_clean.png")

        make_messy(bill_img, rng).save(cdir / "bill_messy.png")
        make_messy(dis_img, rng).save(cdir / "discharge_summary_messy.png")

        num, rest = c["folder"].split("_", 2)[0:1] + [c["folder"].split("_", 2)[1]]
        pdf_name = f"{num}_{rest.split('_')[0]}_clean.pdf"
        bill_img.save(cdir / pdf_name, save_all=True, append_images=[dis_img, pol_img])
        print(f"wrote {cdir}")

    key = build_answer_key(claims, drawn, out)
    (out / "answer_key.json").write_text(json.dumps(key, indent=2, ensure_ascii=False),
                                         encoding="utf-8")
    print(f"wrote {out / 'answer_key.json'}")
    print()
    print("Done. Next steps:")
    print("  1. Open a clean and a messy PNG side by side.")
    print("  2. Point the page reader at a clean bill, then a messy one.")
    print("  3. Score extracted fields against answer_key.json (quote or drop).")
    print("Note: claim 3 has no expected flags - it is the control case.")


if __name__ == "__main__":
    main()
