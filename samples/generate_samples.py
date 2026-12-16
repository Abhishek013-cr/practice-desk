"""Generate synthetic, publicly shareable documents with layouts that differ from the fixtures.

    python samples/generate_samples.py

Creates in samples/:
* harbor_service_invoice.pdf  - inline "Seller:" labels, "Hours | Rate | Line Total" columns,
                                ISO dates, a row with a missing quantity, "Grand Total" with GST.
* harbor_lease_agreement.pdf  - 6-page lease; the deposit-refund clause is on page 5 while
                                page 1 also talks about the deposit in general terms.
* harbor_receipt_photo.png    - "photographed" receipt (image only, slight noise) with a
                                different vocabulary (Bill No., Rs., Net Payable).
All names and numbers are fictional.
"""
from __future__ import annotations

import random
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent


def invoice():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 60
    page.insert_text((50, y), "Harbor Rigging Services", fontsize=18, fontname="hebo")
    page.insert_text((400, y), "SERVICE INVOICE", fontsize=14, fontname="hebo")
    y += 30
    for label in ["Seller: Harbor Rigging Services Pvt Ltd", "Seller GSTIN: 27HRSPL4821K1ZQ", "Invoice #: HR-9921", "Invoice Date: 2026-11-28", "Currency: INR"]:
        page.insert_text((50, y), label, fontsize=10)
        y += 15
    y += 10
    page.insert_text((50, y), "Billed to: Harbor Retail Co", fontsize=10)
    page.insert_text((320, y), "Site: Pier 7 loading bay", fontsize=10)
    y += 35
    cols = [50, 300, 370, 450]
    for x, h in zip(cols, ["Service performed", "Hours", "Rate", "Line Total"]):
        page.insert_text((x, y), h, fontsize=10, fontname="hebo")
    rows = [("Crane operator shift", "8", "1,450.00", "11,600.00"), ("Rigging inspection", "3", "900.00", "2,700.00"),
            ("Safety harness rental", "", "", "1,200.00"), ("Site supervisor", "6", "1,100.00", "6,600.00")]
    for r in rows:
        y += 20
        for x, v in zip(cols, r):
            if v:
                page.insert_text((x, y), v, fontsize=10)
    y += 40
    for label, val in [("Total before tax", "22,100.00"), ("CGST 9%", "1,989.00"), ("SGST 9%", "1,989.00"), ("Grand Total", "26,078.00")]:
        page.insert_text((300, y), label, fontsize=10, fontname="hebo" if "Grand" in label else "helv")
        page.insert_text((450, y), val, fontsize=10)
        y += 16
    y += 30
    page.insert_text((50, y), "Payment due within 15 days of the invoice date. Fictional sample for testing.", fontsize=9)
    doc.save(OUT / "harbor_service_invoice.pdf")


LEASE = [
    ("1. Parties and premises", ["1.1 This lease is between Bayview Properties (landlord) and Harbor Retail Co (tenant) for Unit 12, Dock Street.",
                                  "1.2 The tenant pays a security deposit equal to two months of rent before the start date. Deposit handling is described later in this lease."]),
    ("2. Term", ["2.1 The lease runs for 24 months from 1 January 2027.", "2.2 Either party may renew by written notice 60 days before expiry."]),
    ("3. Rent", ["3.1 Monthly rent is INR 85,000 payable by the 5th of each month.", "3.2 Late rent attracts interest at 1.5% per month."]),
    ("4. Maintenance", ["4.1 The landlord maintains the structure and common areas.", "4.2 The tenant maintains interior fittings and reports damage within 7 days."]),
    ("5. Insurance", ["5.1 The tenant insures stock and fittings.", "5.2 The landlord insures the building."]),
    ("6. Use of premises", ["6.1 The premises may be used only for retail storage and sale of packaged goods."]),
    ("7. Security deposit", ["7.1 The deposit is held without interest.", "7.2 Deductions are limited to unpaid rent and documented damage.",
                             "7.3 The landlord shall refund the security deposit, less permitted deductions, within 45 days after the tenant vacates and returns the keys."]),
    ("8. Termination", ["8.1 Either party may terminate with 90 days written notice after the first 12 months."]),
    ("9. Governing law", ["9.1 This lease is governed by the laws of the fictional State of Demo."]),
]


def lease():
    doc = pymupdf.open()
    per_page = [[0], [1, 2], [3, 4], [5], [6], [7, 8]]
    for idx, sections in enumerate(per_page, 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 50), "Commercial Lease Agreement - Bayview Properties / Harbor Retail Co", fontsize=11, fontname="hebo")
        y = 90
        for s in sections:
            title, clauses = LEASE[s]
            page.insert_text((50, y), title, fontsize=12, fontname="hebo")
            y += 22
            for c in clauses:
                rect = pymupdf.Rect(50, y, 545, y + 60)
                page.insert_textbox(rect, c, fontsize=10)
                y += 48
            y += 10
        filler = ("General: notices must be in writing. Headings are for convenience only. "
                  "This page intentionally contains routine text so the key clause is not on the first page.")
        page.insert_textbox(pymupdf.Rect(50, y + 10, 545, y + 80), filler, fontsize=9)
        page.insert_text((480, 810), f"Page {idx} of 6", fontsize=8)
    doc.save(OUT / "harbor_lease_agreement.pdf")


def receipt():
    random.seed(7)
    W, H = 900, 1200
    im = Image.new("RGB", (W, H), (246, 244, 238))
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 30)
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 40)
    except OSError:
        try:
            font = ImageFont.truetype("arial.ttf", 30)
            big = ImageFont.truetype("arialbd.ttf", 40)
        except OSError:
            font = big = ImageFont.load_default()
    lines = [("LOTUS PAPER MART", big), ("Vendor: Lotus Paper Mart", font), ("Bill No. LPM-77", font), ("Date: 03/12/2026", font),
             ("Customer: Harbor Retail Co", font), ("", font), ("Item          Qty   Price    Amount", font),
             ("A4 paper      4     260.00   1,040.00", font), ("Stapler pins  2     50.00    100.00", font),
             ("Glue sticks   5     20.00    100.00", font), ("", font), ("Net Payable Rs. 1,240.00", big)]
    y = 80
    for text, f in lines:
        d.text((70, y), text, fill=(35, 35, 35), font=f)
        y += 70
    noise = Image.effect_noise((W, H), 18).convert("RGB")
    im = Image.blend(im, noise, 0.06).filter(ImageFilter.GaussianBlur(0.6))
    im.save(OUT / "harbor_receipt_photo.png")


if __name__ == "__main__":
    invoice()
    lease()
    receipt()
    print("samples written to", OUT)
