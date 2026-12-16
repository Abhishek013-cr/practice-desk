"""Invoice / credit-note field extraction and reconciliation.

* Line items come from any detected table whose header maps to a description column plus at
  least one of quantity / unit price / amount (synonym lists below, no fixed layout).
* Totals come from labelled rows ("Subtotal", "Net taxable value", "IGST", "Handling",
  "Amount due", "Printed total", ...), matched by keywords, amount read after the label.
* Missing values are `null`, never 0. Reported totals are preserved exactly as printed;
  mismatches are reported as warnings, never corrected.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .layout import group_rows

HEADER_FIELDS = [
    ("unit_price", re.compile(r"unit\s*price|unit\s*cost|\brate\b|\bprice\b|\bmrp\b", re.I)),
    ("quantity", re.compile(r"\bqty\b|quantity|\bunits?\b|\bhours?\b|\bhrs\b|qty/uom", re.I)),
    ("tax_rate", re.compile(r"^(gst|igst|cgst|sgst|vat|tax)(\s*(%|rate))?$|tax\s*%|tax\s*rate", re.I)),
    ("amount", re.compile(r"amount|taxable|line\s*total|\btotal\b|\bvalue\b|\bnet\b", re.I)),
    ("description", re.compile(r"description|particulars|\bitem\b|goods|services?|product|details", re.I)),
    ("sku", re.compile(r"\bsku\b|item\s*code|\bcode\b|part\s*no", re.I)),
    ("hsn", re.compile(r"\bhsn\b|\bsac\b", re.I)),
]

MONEY_RE = re.compile(r"\(?-?\s*(?:INR|Rs\.?|₹|\$|USD|EUR|€|£|GBP)?\s*-?\d[\d,]*(?:\.\d{1,2})?\)?")
DATE_RE = re.compile(
    r"\b(\d{1,2}[\s\-/.](?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s\-/.,]+\d{4}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}"
    r"|\d{4}-\d{2}-\d{2}|\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})\b",
    re.I,
)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

TOTAL_LABELS = [  # order matters: the first matching label wins for a row
    ("page_subtotal", re.compile(r"page\s+sub-?total", re.I)),
    ("subtotal", re.compile(r"sub-?total|net\s+taxable\s+value|total\s+taxable|taxable\s+value|net\s+amount|total\s+before\s+tax|total\s+excl", re.I)),
    ("total", re.compile(r"amount\s+due|grand\s+total|total\s+due|balance\s+due|amount\s+payable|net\s+payable|invoice\s+total|printed\s+total|total\s+amount|total\s+payable|^total\b", re.I)),
    ("tax", re.compile(r"\b(igst|cgst|sgst|utgst|vat|gst|sales\s+tax|tax)\b(?!\s*able)", re.I)),
    ("charge", re.compile(r"handling|freight|shipping|carriage|packing|delivery\s+charge|round(ing)?\s*off|discount", re.I)),
]

INVOICE_NO_PATTERNS = [
    re.compile(r"\b(?:invoice|inv|bill|credit\s+note|debit\s+note|document|doc)\s*(?:no\.?|number|num|#)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9\-/]{1,30})", re.I),
    re.compile(r"^\s*(?:tax\s+)?(?:invoice|credit\s+note|debit\s+note|bill)\s*[#:]?\s*([A-Z0-9][A-Z0-9\-/]*\d[A-Z0-9\-/]*)\s*$", re.I),
    re.compile(r"^\s*([A-Z]{1,6}(?:-[A-Z0-9]+)+)\s*\|", re.I),
]
ORIGINAL_REF_RE = re.compile(r"original\s+invoice\s*(?:no\.?|number)?\s*[:\-]\s*([A-Z0-9][A-Z0-9\-/]+)", re.I)
CURRENCY_LABEL_RE = re.compile(r"currency\s*[:\-]\s*([A-Z]{3})", re.I)
ISO_CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY", "CHF"]
SYMBOLS = {"₹": "INR", "Rs.": "INR", "€": "EUR", "£": "GBP", "$": "USD"}


# ----------------------------------------------------------------------------- parsing helpers

def parse_number(text: str | None) -> Decimal | None:
    if text is None:
        return None
    t = text.strip()
    if not t:
        return None
    neg = t.startswith("(") and t.endswith(")")
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", t)
    if not m:
        return None
    raw = m.group(0)
    try:
        val = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None
    if neg and val > 0:
        val = -val
    if "-" in t[: t.find(raw[0]) + 1] and val > 0 and not raw.startswith("-"):
        val = -val
    return val


def parse_quantity(text: str | None) -> tuple[Decimal | None, str | None]:
    if not text or not text.strip():
        return None, None
    m = re.match(r"^\s*(-?[\d,]*\.?\d+)\s*([A-Za-z]{1,6})?\s*$", text.strip())
    if not m:
        return None, None
    try:
        return Decimal(m.group(1).replace(",", "")), (m.group(2).upper() if m.group(2) else None)
    except InvalidOperation:
        return None, None


def parse_date(text: str) -> str | None:
    t = text.strip().replace(",", " ")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", t)
    if m:
        return t
    m = re.match(r"(\d{1,2})[\s\-/.]+([A-Za-z]{3,9})[\s\-/.]+(\d{4})$", t)
    if m and m.group(2)[:3].lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2)[:3].lower()]:02d}-{int(m.group(1)):02d}"
    m = re.match(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{4})$", t)
    if m and m.group(1)[:3].lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(1)[:3].lower()]:02d}-{int(m.group(2)):02d}"
    m = re.match(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$", t)
    if m:  # day-first (Indian convention); documented assumption
        d, mo = int(m.group(1)), int(m.group(2))
        if mo > 12 and d <= 12:
            d, mo = mo, d
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{m.group(3)}-{mo:02d}-{d:02d}"
    return None


def _num(d: Decimal | None):
    return float(d) if d is not None else None


def _close(a: Decimal, b: Decimal, tol: Decimal = Decimal("0.05")) -> bool:
    """Money comparison with an absolute rounding tolerance (never proportional: a 75.00
    difference on a 273,877.48 invoice must be reported)."""
    return abs(a - b) <= tol


def map_header(header: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, cell in enumerate(header):
        for field, rx in HEADER_FIELDS:
            if field not in mapping and rx.search(cell):
                mapping[field] = idx
                break
    return mapping


def _anchor(document_id, page_no, bbox, line_id, text, confidence=None):
    return {"document_id": document_id, "page": page_no, "bbox": bbox, "line_id": line_id, "text": text, "confidence": confidence}


# ----------------------------------------------------------------------------- main

def is_line_item_table(table: dict) -> bool:
    m = map_header(table["header"]) if table.get("has_header") else {}
    return "description" in m and any(k in m for k in ("amount", "quantity", "unit_price"))


def extract_line_items(pages: list[dict], document_id: str) -> list[dict]:
    items = []
    for page in pages:
        for table in page["tables"]:
            if not is_line_item_table(table):
                continue
            m = map_header(table["header"])
            for row in table["rows"]:
                cells = row["cells"]

                def cell(field):
                    i = m.get(field)
                    return cells[i] if i is not None and i < len(cells) and cells[i] else None

                desc = cell("description")
                if desc and re.search(r"^(sub-?total|total|grand total)\b", desc, re.I):
                    continue
                qty, unit = parse_quantity(cell("quantity"))
                price = parse_number(cell("unit_price"))
                amount = parse_number(cell("amount"))
                if desc is None and amount is None:
                    continue
                arithmetic = None
                if qty is not None and price is not None and amount is not None:
                    arithmetic = _close(qty * price, amount, max(Decimal("0.05"), abs(qty) * Decimal("0.005")))
                items.append({
                    "row_id": row["id"],
                    "sku": cell("sku"),
                    "hsn": cell("hsn"),
                    "description": desc,
                    "quantity": _num(qty),
                    "unit": unit,
                    "unit_price": _num(price),
                    "amount": _num(amount),
                    "tax_rate": cell("tax_rate"),
                    "raw_cells": dict(zip(table["header"], cells)),
                    "arithmetic_ok": arithmetic,
                    "anchor": _anchor(document_id, page["page_number"], row["bbox"], row["id"], " | ".join(c for c in cells if c), row.get("min_confidence")),
                })
    return items


ITEM_LINE_RE = re.compile(
    r"^(?P<desc>[A-Za-z][\w ./&,()-]{1,60}?)\s+(?P<qty>\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z]{1,4})?\s+(?P<price>[\d,]+\.\d{2})\s+(?P<amount>-?[\d,]+\.\d{2})$")
HEADER_WORDS_RE = re.compile(r"\b(item|description|particulars|qty|quantity|price|rate|amount)\b", re.I)


def extract_text_row_items(pages: list[dict], document_id: str) -> list[dict]:
    """Fallback when no table was detected (e.g. a photographed receipt where OCR returns each
    row as one line): after a header line naming >= 3 columns, parse rows shaped like
    "<description> <qty> <unit price> <amount>"."""
    items = []
    for page in pages:
        in_table = False
        for l in page["lines"]:
            t = l["text"].strip()
            if len(set(m.lower() for m in HEADER_WORDS_RE.findall(t))) >= 3:
                in_table = True
                continue
            if not in_table:
                continue
            m = ITEM_LINE_RE.match(t)
            if not m:
                if items and t:
                    in_table = False
                continue
            qty, price, amount = Decimal(m.group("qty")), parse_number(m.group("price")), parse_number(m.group("amount"))
            items.append({
                "row_id": l["id"], "sku": None, "hsn": None, "description": m.group("desc").strip(),
                "quantity": _num(qty), "unit": (m.group("unit") or "").upper() or None, "unit_price": _num(price), "amount": _num(amount),
                "tax_rate": None, "raw_cells": {"line": t}, "arithmetic_ok": _close(qty * price, amount, max(Decimal("0.05"), qty * Decimal("0.005"))),
                "anchor": _anchor(document_id, page["page_number"], l["bbox"], l["id"], t, l.get("confidence")),
            })
    return items


def _label_rows(page: dict) -> list[dict]:
    """Rows of non-table text on a page (label and amount may be separate segments)."""
    segs = [l for l in page["lines"] if l.get("kind") not in ("table_row", "table_header")]
    rows = []
    for row in group_rows(segs):
        rows.append({
            "text": " ".join(s["text"] for s in row),
            "bbox": [min(s["bbox"][0] for s in row), min(s["bbox"][1] for s in row), max(s["bbox"][2] for s in row), max(s["bbox"][3] for s in row)],
            "line_id": row[0].get("id"),
            "confidence": min((s["confidence"] for s in row if s.get("confidence") is not None), default=None),
        })
    return rows


def extract_totals(pages: list[dict], document_id: str) -> dict:
    found: dict[str, list] = {"page_subtotal": [], "subtotal": [], "tax": [], "charge": [], "total": []}
    for page in pages:
        for row in _label_rows(page):
            text = row["text"]
            for kind, rx in TOTAL_LABELS:
                m = rx.search(text)
                if not m:
                    continue
                after = text[m.end():]
                amounts = [a for a in MONEY_RE.findall(after) if re.search(r"\d", a)]
                amounts = [a for a in amounts if ("," in a or "." in a)] or amounts
                if not amounts:
                    break
                value = parse_number(amounts[0])
                if value is None:
                    break
                found[kind].append({
                    "label": text[: m.end()].strip(" :") if kind != "tax" else text[: m.end() + 30].split(amounts[0])[0].strip(" :"),
                    "value": _num(value),
                    "raw": amounts[0].strip(),
                    "anchor": _anchor(document_id, page["page_number"], row["bbox"], row["line_id"], text, row["confidence"]),
                })
                break
    return found


def _first_match(pages, patterns, limit_pages=1):
    for page in pages[:limit_pages]:
        for l in page["lines"]:
            for rx in patterns:
                m = rx.search(l["text"])
                if m:
                    return m.group(1).strip(" .;,"), l, page["page_number"]
    return None, None, None


def _field(value, line, page_no, document_id, raw=None):
    if value is None:
        return None
    return {"value": value, "raw": raw if raw is not None else value,
            "anchor": _anchor(document_id, page_no, line["bbox"], line.get("id"), line["text"], line.get("confidence"))}


def extract_header_fields(pages: list[dict], document_id: str) -> dict:
    inv_no, l, pn = _first_match(pages, INVOICE_NO_PATTERNS[:1])
    if inv_no is None:
        inv_no, l, pn = _first_match(pages, INVOICE_NO_PATTERNS[1:])
    fields = {"invoice_number": _field(inv_no, l, pn, document_id)}

    date_val = None
    for page in pages[:1]:
        candidates = sorted(page["lines"], key=lambda x: (0 if re.search(r"\bdate\b", x["text"], re.I) else 1, x["bbox"][1]))
        for line in candidates:
            m = DATE_RE.search(line["text"])
            if m:
                iso = parse_date(m.group(1))
                if iso:
                    date_val = _field(iso, line, page["page_number"], document_id, raw=m.group(1))
                    break
    fields["invoice_date"] = date_val

    cur = None
    for page in pages:
        for line in page["lines"]:
            m = CURRENCY_LABEL_RE.search(line["text"])
            if m:
                cur = _field(m.group(1).upper(), line, page["page_number"], document_id)
                break
        if cur:
            break
    if cur is None:
        counts: dict[str, tuple[int, dict, int]] = {}
        for page in pages:
            for line in page["lines"]:
                for code in ISO_CURRENCIES:
                    if re.search(rf"\b{code}\b", line["text"]):
                        n, first, fpn = counts.get(code, (0, line, page["page_number"]))
                        counts[code] = (n + 1, first, fpn)
                for sym, code in SYMBOLS.items():
                    if sym in line["text"]:
                        n, first, fpn = counts.get(code, (0, line, page["page_number"]))
                        counts[code] = (n + 1, first, fpn)
        if counts:
            code, (n, line, fpn) = max(counts.items(), key=lambda kv: kv[1][0])
            cur = _field(code, line, fpn, document_id)
    fields["currency"] = cur

    ref, l, pn = _first_match(pages, [ORIGINAL_REF_RE])
    fields["original_invoice_ref"] = _field(ref, l, pn, document_id)
    return fields


def reconcile(items: list[dict], totals: dict) -> tuple[list[dict], list[str]]:
    checks, warnings = [], []
    D = lambda v: Decimal(str(v))  # noqa: E731
    amounts = [D(i["amount"]) for i in items if i["amount"] is not None]
    missing = [i for i in items if i["amount"] is None]
    items_sum = sum(amounts, Decimal("0"))

    bad_rows = [i for i in items if i["arithmetic_ok"] is False]
    checks.append({
        "check": "row_arithmetic",
        "status": "mismatch" if bad_rows else ("ok" if any(i["arithmetic_ok"] for i in items) else "not_applicable"),
        "message": (f"{len(bad_rows)} row(s) where quantity x unit price != amount" if bad_rows else "quantity x unit price matches amount on every row where all three are present"),
        "rows": [i["row_id"] for i in bad_rows],
    })
    for i in bad_rows:
        warnings.append(f"Row '{i['description']}' (page {i['anchor']['page']}): {i['quantity']} x {i['unit_price']} != printed amount {i['amount']}.")
    if missing:
        warnings.append(f"{len(missing)} line item(s) have no amount; they are reported as missing (null), not zero.")

    # page subtotals vs rows on that page
    for ps in totals["page_subtotal"]:
        page_sum = sum((D(i["amount"]) for i in items if i["amount"] is not None and i["anchor"]["page"] == ps["anchor"]["page"]), Decimal("0"))
        ok = _close(page_sum, D(ps["value"]))
        checks.append({"check": "page_subtotal", "page": ps["anchor"]["page"], "status": "ok" if ok else "mismatch",
                       "expected": float(page_sum), "found": ps["value"], "difference": float(D(ps["value"]) - page_sum)})
        if not ok:
            warnings.append(f"Page {ps['anchor']['page']} subtotal {ps['raw']} differs from the sum of its rows ({page_sum:,.2f}).")

    subtotal = totals["subtotal"][-1] if totals["subtotal"] else None
    if subtotal and amounts:
        ok = _close(items_sum, D(subtotal["value"]))
        checks.append({"check": "rows_vs_subtotal", "status": "ok" if ok else "mismatch", "expected": float(items_sum),
                       "found": subtotal["value"], "difference": float(D(subtotal["value"]) - items_sum)})
        if not ok:
            warnings.append(f"Sum of line items ({items_sum:,.2f}) does not match '{subtotal['label']}' {subtotal['raw']} (difference {D(subtotal['value']) - items_sum:,.2f}).")

    total = totals["total"][-1] if totals["total"] else None
    if total:
        base = D(subtotal["value"]) if subtotal else (items_sum if amounts else None)
        if base is not None:
            taxes = sum((D(t["value"]) for t in totals["tax"]), Decimal("0"))
            charges = sum((D(c["value"]) for c in totals["charge"]), Decimal("0"))
            expected = base + taxes + charges
            ok = _close(expected, D(total["value"]))
            parts = [f"{'subtotal' if subtotal else 'sum of line items'} {base:,.2f}"]
            if taxes:
                parts.append(f"tax {taxes:,.2f}")
            if charges:
                parts.append(f"charges {charges:,.2f}")
            checks.append({"check": "computed_vs_reported_total", "status": "ok" if ok else "mismatch", "expected": float(expected),
                           "found": total["value"], "difference": float(D(total["value"]) - expected), "formula": " + ".join(parts)})
            if not ok:
                formula = " + ".join(parts) + (f" = {expected:,.2f}" if len(parts) > 1 else "")
                warnings.append(
                    f"Reported total '{total['label']}' {total['raw']} differs from {formula} "
                    f"(difference {D(total['value']) - expected:,.2f}). The printed total is kept as reported; review before posting."
                )
    else:
        checks.append({"check": "computed_vs_reported_total", "status": "not_applicable", "message": "No reported total found on the document."})
        if items:
            warnings.append("No reported total was found; nothing to reconcile against.")
    return checks, warnings


def extract_invoice(pages: list[dict], document_id: str, parties: list[dict], doc_type: str) -> dict | None:
    items = extract_line_items(pages, document_id) or extract_text_row_items(pages, document_id)
    totals = extract_totals(pages, document_id)
    invoice_like = doc_type in ("invoice", "credit_note", "debit_note")
    # other documents (receiving logs, registers...) only count as invoices when they carry
    # priced rows and a printed total; otherwise their tables stay generic tables.
    if not invoice_like and not (any(i["amount"] is not None for i in items) and totals["total"]):
        return None
    fields = extract_header_fields(pages, document_id)
    supplier = next((p for p in parties if p["role"] == "supplier"), None)
    bill_to = next((p for p in parties if p["role"] == "bill_to"), None)
    checks, warnings = reconcile(items, totals)
    reported = totals["total"][-1] if totals["total"] else None
    return {
        "document_kind": doc_type,
        "vendor": {"value": supplier["name"], "gstin": supplier["gstin"], "anchor": supplier["anchor"]} if supplier else None,
        "bill_to": {"value": bill_to["name"], "anchor": bill_to["anchor"]} if bill_to else None,
        "invoice_number": fields["invoice_number"],
        "invoice_date": fields["invoice_date"],
        "currency": fields["currency"],
        "original_invoice_ref": fields["original_invoice_ref"] if doc_type in ("credit_note", "debit_note") else None,
        "line_items": items,
        "line_item_count": len(items),
        "line_items_sum": float(sum((Decimal(str(i["amount"])) for i in items if i["amount"] is not None), Decimal("0"))) if items else None,
        "subtotal": totals["subtotal"][-1] if totals["subtotal"] else None,
        "taxes": totals["tax"],
        "charges": totals["charge"],
        "page_subtotals": totals["page_subtotal"],
        "reported_total": reported,
        "reconciliation": checks,
        "warnings": warnings,
    }
