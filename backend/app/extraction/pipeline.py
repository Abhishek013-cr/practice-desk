"""Extraction pipeline: bytes -> structured, source-anchored JSON (schema: LLD/06_output_schema.md).

    read pages (native / OCR / mixed)  ->  layout per page  ->  stable ids for lines & rows
      ->  document type  ->  parties & GSTINs  ->  invoice fields, line items, reconciliation
      ->  warnings + review flags

Every line, table row, field and flag carries {document_id, page (1-based), bbox (0..1)}.
"""
from __future__ import annotations

import re
import time

from .entities import extract_parties
from .invoice import extract_invoice, is_line_item_table
from .layout import build_layout
from .pages import PageInput, read_document

SCHEMA_VERSION = "1.0"

DOC_TYPE_RULES = [
    ("credit_note", re.compile(r"\bcredit\s+note\b", re.I)),
    ("debit_note", re.compile(r"\bdebit\s+note\b", re.I)),
    ("gst_registration", re.compile(r"\b(gst|tax)\s+registration\b|\bregistration\s+(record|certificate)\b", re.I)),
    ("register", re.compile(r"\bregister\b|\bledger\b", re.I)),
    ("agreement", re.compile(r"\bagreement\b|\bcontract\b", re.I)),
    ("invoice", re.compile(r"\binvoice\b|\bbill\b", re.I)),
    ("notice", re.compile(r"\bnotice\b", re.I)),
    ("receiving_record", re.compile(r"\breceiving\b|\breceipt\b|\bpacket\b", re.I)),
]


def classify(pages: list[dict]) -> str:
    """Document type from the title area of page 1 (top lines / headings), then the full page."""
    if not pages:
        return "other"
    first = pages[0]
    title = next((l["text"] for l in first["lines"] if len(l["text"]) > 3), "")
    top = [l["text"] for l in first["lines"] if l["bbox"][1] < 0.2][:6]
    for scope in (title, " ".join(top), first["text"][:1500]):
        for name, rx in DOC_TYPE_RULES:
            if rx.search(scope):
                return name
    return "other"


def _page_to_dict(p: PageInput, document_id: str) -> dict:
    layout = build_layout(p.segments)
    pn = p.page_number
    lines = []
    for i, l in enumerate(layout["lines"]):
        l["id"] = f"p{pn}-l{i + 1}"
        lines.append({
            "id": l["id"],
            "text": l["text"],
            "bbox": [round(v, 5) for v in l["bbox"]],
            "source": l.get("source"),
            "confidence": l.get("confidence"),
            "kind": l.get("kind", "text"),
            "review": bool(l.get("review")),
        })
    tables = []
    for ti, t in enumerate(layout["tables"]):
        rows = []
        for ri, r in enumerate(t["rows"]):
            r["id"] = f"p{pn}-t{ti + 1}-r{ri + 1}"
            rows.append({
                "id": r["id"],
                "cells": r["cells"],
                "cell_bboxes": r["cell_bboxes"],
                "bbox": r["bbox"],
                "min_confidence": r["min_confidence"],
            })
        tables.append({"id": f"p{pn}-t{ti + 1}", "header": t["header"], "has_header": t["has_header"], "bbox": t["bbox"], "rows": rows})
    blocks = []
    for b in layout["blocks"]:
        if b["type"] == "table":
            blocks.append({"type": "table", "table_id": tables[b["table_index"]]["id"], "bbox": b["bbox"]})
        else:
            blocks.append({
                "type": b["type"],
                "level": b.get("level"),
                "text": b["text"],
                "bbox": b["bbox"],
                "line_ids": [l["id"] for l in b["lines"]],
                "kind": "annotation" if all(l.get("kind") == "annotation" for l in b["lines"]) else "text",
            })
    flags = []
    for fi, f in enumerate(p.flags):
        f = dict(f)
        f["id"] = f"p{pn}-f{fi + 1}"
        f["document_id"] = document_id
        flags.append(f)
    text = "\n".join(l["text"] for l in lines)
    return {
        "page_number": pn,
        "width": p.width,
        "height": p.height,
        "method": p.method,
        "rotation_applied": p.rotation_applied,
        "deskew_degrees": p.deskew_degrees,
        "text": text,
        "lines": lines,
        "blocks": blocks,
        "tables": tables,
        "flags": flags,
    }


def mark_page_furniture(pages: list[dict]) -> None:
    """Running headers/footers (same text, digits ignored, in the top 12% / bottom 10% of most
    pages) are flagged `repeated` after their first occurrence so they are not indexed again and
    again (they would otherwise match every query that names the parties)."""
    if len(pages) < 2:
        return
    def key(l):
        return re.sub(r"\d+", "#", l["text"].lower()).strip()
    counts: dict[str, int] = {}
    for p in pages:
        for k in {key(l) for l in p["lines"] if l["kind"] in ("text", "annotation") and (l["bbox"][1] < 0.12 or l["bbox"][3] > 0.90)}:
            counts[k] = counts.get(k, 0) + 1
    threshold = max(2, len(pages) // 2)
    seen: set[str] = set()
    for p in pages:
        for l in p["lines"]:
            k = key(l)
            if counts.get(k, 0) >= threshold and (l["bbox"][1] < 0.12 or l["bbox"][3] > 0.90):
                l["repeated"] = k in seen
                seen.add(k)


def extract_document(data: bytes, content_type: str, document_id: str, filename: str) -> dict:
    started = time.time()
    raw_pages = read_document(data, content_type)
    pages = [_page_to_dict(p, document_id) for p in raw_pages]
    mark_page_furniture(pages)
    doc_type = classify(pages)
    parties = extract_parties(pages, document_id)
    invoice = extract_invoice(pages, document_id, parties, doc_type)

    review_flags = [f for p in pages for f in p["flags"] if f["severity"] == "review"]
    annotations = [f for p in pages for f in p["flags"] if f["type"] == "handwritten_annotation"]
    for p in pages:  # native-PDF annotations (handwriting fonts / rotated text) are reported too
        for l in p["lines"]:
            if l["kind"] == "annotation" and l["source"] == "native":
                annotations.append({"type": "handwritten_annotation", "severity": "info", "page": p["page_number"], "bbox": l["bbox"],
                                    "text": l["text"], "document_id": document_id, "id": l["id"],
                                    "message": f"Annotation-style text (handwriting font or rotated): \"{l['text']}\""})

    warnings = []
    if invoice:
        warnings.extend(invoice["warnings"])
    if review_flags:
        warnings.append(f"{len(review_flags)} region(s) need manual review (illegible, uncertain or unrecognised marks).")
    ocr_pages = [p["page_number"] for p in pages if p["method"] in ("ocr", "mixed")]

    tables_summary = []
    for p in pages:
        for t in p["tables"]:
            tables_summary.append({"table_id": t["id"], "page": p["page_number"], "rows": len(t["rows"]),
                                   "columns": len(t["header"]), "header": t["header"], "line_items": is_line_item_table(t)})

    return {
        "schema_version": SCHEMA_VERSION,
        "document_id": document_id,
        "filename": filename,
        "content_type": content_type,
        "doc_type": doc_type,
        "page_count": len(pages),
        "ocr_pages": ocr_pages,
        "processing_seconds": round(time.time() - started, 2),
        "parties": parties,
        "invoice": invoice,
        "tables_summary": tables_summary,
        "annotations": annotations,
        "review_flags": review_flags,
        "warnings": warnings,
        "pages": pages,
    }
