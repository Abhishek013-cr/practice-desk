"""Party / role extraction: who is the supplier, bill-to party, consignee, manufacturer,
distributor or GST registrant on a document, with the GSTIN *printed in that same block*.

Generic rules, no vendor names:
* A heading such as "SUPPLIER / BILLED FROM", "BILL TO", "CONSIGNEE / SHIP TO" or
  "REGISTRANT PROFILE" opens a party block; the lines beneath it (same column, see layout.py)
  belong to that party until the next heading.
* Inside a block, "Legal name:" / "Name:" (or the first non-label line) is the party name and a
  "GSTIN..." label (or a GSTIN-shaped token) is that party's GSTIN.
* Inline labels anywhere ("Manufacturer: X", "Distributor: X", "Sold by: X") create a party
  with that role, but never borrow a GSTIN from another block.
Nothing is inferred across documents here; relationships are resolved at answer time, only
when evidence links them by exact name.
"""
from __future__ import annotations

import re

GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")

ROLE_HEADINGS = [
    ("bill_to", re.compile(r"\b(bill(ed)?\s+to|buyer|customer|invoice\s+to|sold\s+to)\b", re.I)),
    ("ship_to", re.compile(r"\b(ship(ped)?\s+to|consignee|deliver(y)?\s+to)\b", re.I)),
    ("supplier", re.compile(r"\b(supplier|seller|vendor|billed\s+from|bill\s+from|sold\s+by|service\s+provider|consignor)\b|^from:?$", re.I)),
    ("registrant", re.compile(r"\b(registrant|taxpayer\s+details|registration\s+details)\b", re.I)),
    ("manufacturer", re.compile(r"\bmanufacturer\b", re.I)),
    ("distributor", re.compile(r"\bdistributor\b", re.I)),
]

INLINE_ROLES = [
    ("manufacturer", re.compile(r"^(manufacturer|manufactured\s+by|made\s+by|mfr\.?)\s*[:\-]\s*(.+)$", re.I)),
    ("distributor", re.compile(r"^(distributor|distributed\s+by)\s*[:\-]\s*(.+)$", re.I)),
    ("supplier", re.compile(r"^(supplier|seller|vendor|sold\s+by)\s*[:\-]\s*(.+)$", re.I)),
    ("bill_to", re.compile(r"^(bill(ed)?\s+to|buyer|customer|sold\s+to)\s*[:\-]\s*(.+)$", re.I)),
]
# "<role> GSTIN: value" on its own line, e.g. "Seller GSTIN: 27ABCDE1234F1Z5"
ROLE_GSTIN_RE = re.compile(r"^(?P<role>supplier|seller|vendor|buyer|customer|bill(?:ed)?\s+to|manufacturer|distributor)\s+(?:gstin|gst\s*no\.?)\s*[:\-]\s*(?P<value>\S+)", re.I)
ROLE_WORD_TO_ROLE = {"supplier": "supplier", "seller": "supplier", "vendor": "supplier", "buyer": "bill_to", "customer": "bill_to",
                     "bill to": "bill_to", "billed to": "bill_to", "manufacturer": "manufacturer", "distributor": "distributor"}

NAME_KEYS = re.compile(r"^(legal\s+name|registered\s+name|business\s+name|company\s+name|company|name)\s*[:\-]\s*(.+)$", re.I)
TRADE_KEYS = re.compile(r"^(trade\s+name|brand)\s*[:\-]\s*(.+)$", re.I)
GSTIN_KEYS = re.compile(r"^(gstin[^:]*|gst\s*(no\.?|number|reg[^:]*))\s*[:\-]\s*(\S+)", re.I)
ACTIVITY_KEYS = re.compile(r"^(main\s+activity|nature\s+of\s+business|activity|business\s+activity)\s*[:\-]\s*(.+)$", re.I)
LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z /.&()-]{1,40}:\s*")

ROLE_LABELS = {
    "supplier": "Supplier / seller",
    "bill_to": "Bill-to party (buyer)",
    "ship_to": "Consignee / ship-to",
    "manufacturer": "Manufacturer",
    "distributor": "Distributor",
    "registrant": "GST registrant",
}


def gstin_format_ok(value: str | None) -> bool:
    return bool(value and GSTIN_RE.fullmatch(value.strip()))


FILLER_RE = re.compile(r"\b(details?|information|info|profile|address|party|name|and|of|the|to|from|by)\b|[/|:&,.()\-]", re.I)


def _role_of_heading(text: str) -> str | None:
    """Role for a *block heading* made only of role words ("SUPPLIER / BILLED FROM", "Bill to",
    "Registrant profile"). Titles like "Vendor Service Agreement" are not party blocks."""
    t = text.strip()
    for role, rx in ROLE_HEADINGS:
        if rx.search(t):
            rest = FILLER_RE.sub(" ", rx.sub(" ", t))
            for _, other in ROLE_HEADINGS:
                rest = other.sub(" ", rest)
            if len(rest.split()) == 0:
                return role
            return None
    return None


def _clean(v: str) -> str:
    return re.sub(r"\s+", " ", v).strip(" ;,|")


def extract_parties(pages: list[dict], document_id: str) -> list[dict]:
    parties: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(role, name, line, page_no, heading, block_lines, gstin=None, gstin_line=None, extra=None):
        name = _clean(name)
        if not name or len(name) < 2:
            return
        key = (role, name.lower())
        if key in seen:
            for p in parties:
                if (p["role"], p["name"].lower()) == key and page_no not in p["pages"]:
                    p["pages"].append(page_no)
            return
        seen.add(key)
        rec = {
            "role": role,
            "role_label": ROLE_LABELS[role],
            "name": name,
            "gstin": gstin,
            "gstin_format_valid": gstin_format_ok(gstin) if gstin else None,
            "heading": heading,
            "pages": [page_no],
            "anchor": {"document_id": document_id, "page": page_no, "bbox": line["bbox"], "line_id": line.get("id"), "text": line["text"]},
            "gstin_anchor": (
                {"document_id": document_id, "page": page_no, "bbox": gstin_line["bbox"], "line_id": gstin_line.get("id"), "text": gstin_line["text"]}
                if gstin_line else None
            ),
            "block_text": " ".join(l["text"] for l in block_lines)[:400],
        }
        if extra:
            rec.update(extra)
        parties.append(rec)

    for page in pages:
        pn = page["page_number"]
        blocks = page["blocks"]
        lines_by_id = {l["id"]: l for l in page["lines"]}
        current_role, current_heading, block_lines = None, None, []

        def close_block():
            if not current_role or not block_lines:
                return
            name_line = name = gstin = gstin_line = trade = activity = None
            for l in block_lines:
                t = l["text"].strip()
                m = NAME_KEYS.match(t)
                if m and name is None:
                    name, name_line = m.group(2), l
                    continue
                m = TRADE_KEYS.match(t)
                if m:
                    trade = _clean(m.group(2))
                    continue
                m = GSTIN_KEYS.match(t)
                if m and gstin is None:
                    gstin, gstin_line = m.group(3).strip(" .;,"), l
                    continue
                m = ACTIVITY_KEYS.match(t)
                if m:
                    activity = _clean(m.group(2))
            if gstin is None:
                for l in block_lines:
                    g = GSTIN_RE.search(l["text"])
                    if g:
                        gstin, gstin_line = g.group(0), l
                        break
            if name is None:
                for l in block_lines:
                    t = l["text"].strip()
                    if not LABEL_RE.match(t) and not t[:1].isdigit() and not GSTIN_RE.search(t) and len(t) > 2:
                        name, name_line = t, l
                        break
            if name:
                extra = {}
                if trade:
                    extra["trade_name"] = trade
                if activity:
                    extra["activity"] = activity
                add(current_role, name, name_line, pn, current_heading, block_lines, gstin, gstin_line, extra)

        for b in blocks:
            if b["type"] == "heading":
                close_block()
                current_role = _role_of_heading(b["text"])
                current_heading = b["text"]
                block_lines = []
                continue
            if b["type"] == "paragraph":
                if current_role:
                    block_lines.extend(lines_by_id[i] for i in b["line_ids"] if i in lines_by_id)
            else:  # a table ends a party block
                close_block()
                current_role, block_lines = None, []
        close_block()

        # inline "Role: Name" labels anywhere on the page
        for l in page["lines"]:
            t = l["text"].strip()
            for role, rx in INLINE_ROLES:
                m = rx.match(t)
                if m:
                    value = m.group(m.lastindex)
                    if GSTIN_RE.fullmatch(value.strip()):
                        continue
                    add(role, value, l, pn, "inline label", [l])
                    break
        # attach "<role> GSTIN: X" lines to that role's party (only if it has no GSTIN yet)
        for l in page["lines"]:
            m = ROLE_GSTIN_RE.match(l["text"].strip())
            if not m:
                continue
            role = ROLE_WORD_TO_ROLE.get(re.sub(r"\s+", " ", m.group("role").lower()))
            for p in parties:
                if p["role"] == role and not p["gstin"]:
                    p["gstin"] = m.group("value").strip(" .;,")
                    p["gstin_format_valid"] = gstin_format_ok(p["gstin"])
                    p["gstin_anchor"] = {"document_id": document_id, "page": pn, "bbox": l["bbox"], "line_id": l.get("id"), "text": l["text"]}
                    break
    return parties
