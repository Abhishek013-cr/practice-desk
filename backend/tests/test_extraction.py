"""Extraction pipeline tests (no database). Evaluation checks E1-E5, E13, E18, E21."""
from __future__ import annotations

from collections import Counter

import pytest

from app.extraction.pages import UnreadableDocument
from app.extraction.pipeline import extract_document

from .conftest import SAMPLES, fixture_path

CT = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}
_cache: dict = {}


def run(path):
    key = str(path)
    if key not in _cache:
        _cache[key] = extract_document(path.read_bytes(), CT[path.suffix[1:].lower()], "doc-test", path.name)
    return _cache[key]


def assert_anchor(a, pages):
    assert a["document_id"] == "doc-test"
    assert 1 <= a["page"] <= pages
    x0, y0, x1, y1 = a["bbox"]
    assert 0 <= x0 <= x1 <= 1 and 0 <= y0 <= y1 <= 1


def test_e1_selectable_text_invoice():
    r = run(fixture_path("04_OCR_And_Recovery", "01_text_invoice.pdf"))
    inv = r["invoice"]
    assert r["ocr_pages"] == []                                   # native text, no OCR
    assert inv["invoice_number"]["value"] == "JT-2026-014"
    assert inv["invoice_date"]["value"] == "2026-12-02"
    assert inv["currency"]["value"] == "INR"
    assert inv["vendor"]["value"] == "Northbay Supplies"
    assert [(i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in inv["line_items"]] == [
        ("Dock labels", 3.0, 1240.0, 3720.0), ("Cable trays", 7.0, 850.0, 5950.0), ("Safety tags", 6.0, 320.0, 1920.0)]
    assert inv["reported_total"]["value"] == 11890.0
    assert all(c["status"] in ("ok", "not_applicable") for c in inv["reconciliation"])  # 11,590 + 300 handling = 11,890


def test_e2_e3_e4_scanned_invoice_ocr_handwriting_and_discrepancy():
    r = run(fixture_path("04_OCR_And_Recovery", "03_scanned_invoice.png"))
    inv = r["invoice"]
    assert r["ocr_pages"] == [1]
    assert inv["invoice_number"]["value"] == "QP-2026-031"
    assert inv["vendor"]["value"].startswith("Quartz Paper Co")
    assert [i["amount"] for i in inv["line_items"]] == [2160.0, 600.0, 480.0]
    assert inv["reported_total"]["value"] == 3250.0                # kept exactly as printed
    check = next(c for c in inv["reconciliation"] if c["check"] == "computed_vs_reported_total")
    assert check["status"] == "mismatch" and check["difference"] == pytest.approx(10.0)
    assert any("3,250.00" in w for w in inv["warnings"])
    assert any("Recheck freight" in a["text"] for a in r["annotations"])           # handwriting recognised
    assert any(f["type"] == "unreadable_mark" for f in r["review_flags"])          # squiggle flagged, not guessed


def test_e4_timber_scan_reconciliation_discrepancy():
    r = run(fixture_path("01_Juniper_Transit", "02_timber_handwritten_scan.pdf"))
    inv = r["invoice"]
    supplier = next(p for p in r["parties"] if p["role"] == "supplier")
    assert supplier["name"] == "Cedarline Timber Company" and supplier["gstin"] == "05DEMOX0205T1ZX"
    assert inv["line_item_count"] == 24 and inv["line_items_sum"] == pytest.approx(232036.0)
    assert inv["reported_total"]["value"] == pytest.approx(273877.48)
    check = next(c for c in inv["reconciliation"] if c["check"] == "computed_vs_reported_total")
    assert check["status"] == "mismatch" and check["difference"] == pytest.approx(75.0)
    assert any("Recheck freight - hold for review" in (a.get("text") or "") for a in r["annotations"])


def test_rotated_jpeg_is_corrected():
    r = run(fixture_path("04_OCR_And_Recovery", "timber_invoice_handwritten_rotated.jpg"))
    assert r["pages"][0]["rotation_applied"] in (90, 270)
    supplier = next(p for p in r["parties"] if p["role"] == "supplier")
    assert supplier["gstin"] == "05DEMOX0205T1ZX"
    assert r["invoice"]["line_item_count"] == 16


def test_e5_dense_register_173_rows():
    r = run(fixture_path("02_Meridian_Venue_Works", "04_GST_sectionwise_invoice_register.pdf"))
    rows = [row for p in r["pages"] for t in p["tables"] for row in t["rows"]]
    assert len(rows) == 173
    header = r["pages"][0]["tables"][0]["header"]
    assert header[:3] == ["#", "Section", "Period"] and header[-3:] == ["Taxable INR", "Tax INR", "Gross INR"]
    sections = Counter(row["cells"][1] for row in rows)
    assert sections == {"B2B": 119, "CREDIT": 21, "AMEND": 20, "B2C": 13}
    assert [int(row["cells"][0]) for row in rows] == list(range(1, 174))         # order preserved across pages
    tax_lines = [row for row in rows if row["cells"][6] == "MVW-0514"]
    assert len(tax_lines) == 3                                                   # multiple tax lines per invoice
    assert all(row["cells"][9].startswith("-") for row in rows if row["cells"][1] == "CREDIT")


def test_credit_note_original_reference():
    r = run(fixture_path("02_Meridian_Venue_Works", "02_credit_note_with_original_reference.pdf"))
    inv = r["invoice"]
    assert r["doc_type"] == "credit_note"
    assert inv["original_invoice_ref"]["value"] == "RM-071"
    assert inv["reported_total"]["value"] == pytest.approx(-2102.76)


def test_supplier_and_manufacturer_extracted_separately():
    r = run(fixture_path("02_Meridian_Venue_Works", "01_steel_distributor_invoice.pdf"))
    roles = {p["role"]: p for p in r["parties"]}
    assert roles["supplier"]["name"] == "Rivetlane Metals Distribution"
    assert roles["supplier"]["gstin"] == "05DEMOX0071R1ZX"
    assert roles["manufacturer"]["name"] == "Arcbeam Rolling Works"
    assert roles["manufacturer"]["gstin"] is None                   # never borrowed from the supplier block
    reg = run(fixture_path("02_Meridian_Venue_Works", "03_manufacturer_registration_scan.pdf"))
    registrant = next(p for p in reg["parties"] if p["role"] == "registrant")
    assert registrant["name"] == "Arcbeam Rolling Works" and registrant["gstin"] == "05DEMOX0105A1ZX"


def test_e13_corrupted_pdf_fails_cleanly():
    with pytest.raises(UnreadableDocument):
        extract_document(fixture_path("04_OCR_And_Recovery", "corrupted_invoice_expected_failure.pdf").read_bytes(), "application/pdf", "x", "bad.pdf")


def test_e18_every_field_row_and_flag_has_a_source_anchor():
    for path in [fixture_path("01_Juniper_Transit", "01_steel_tax_invoice.pdf"), fixture_path("04_OCR_And_Recovery", "03_scanned_invoice.png")]:
        r = run(path)
        n = r["page_count"]
        inv = r["invoice"]
        for key in ("invoice_number", "invoice_date", "currency", "reported_total"):
            assert_anchor(inv[key]["anchor"], n)
        for item in inv["line_items"]:
            assert_anchor(item["anchor"], n)
        for p in r["parties"]:
            assert_anchor(p["anchor"], n)
        for f in r["review_flags"]:
            assert f["document_id"] == "doc-test" and 1 <= f["page"] <= n and len(f["bbox"]) == 4
        for page in r["pages"]:
            for line in page["lines"]:
                assert line["id"].startswith(f"p{page['page_number']}-")


def test_e21_unfamiliar_service_invoice_layout():
    path = SAMPLES / "harbor_service_invoice.pdf"
    if not path.exists():
        pytest.skip("run samples/generate_samples.py first")
    inv = run(path)["invoice"]
    assert inv["invoice_number"]["value"] == "HR-9921" and inv["invoice_date"]["value"] == "2026-11-28"
    assert inv["vendor"]["value"] == "Harbor Rigging Services Pvt Ltd" and inv["vendor"]["gstin"] == "27HRSPL4821K1ZQ"
    harness = next(i for i in inv["line_items"] if i["description"] == "Safety harness rental")
    assert harness["quantity"] is None and harness["unit_price"] is None and harness["amount"] == 1200.0   # missing != 0
    assert all(c["status"] == "ok" for c in inv["reconciliation"] if c["check"] != "row_arithmetic")


def test_e21_unfamiliar_photographed_receipt():
    path = SAMPLES / "harbor_receipt_photo.png"
    if not path.exists():
        pytest.skip("run samples/generate_samples.py first")
    inv = run(path)["invoice"]
    assert inv["vendor"]["value"] == "Lotus Paper Mart"
    assert inv["line_items_sum"] == pytest.approx(1240.0) and inv["reported_total"]["value"] == pytest.approx(1240.0)
