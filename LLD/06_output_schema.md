# LLD 06 — Extraction output schema (JSON export)

Returned by `GET /api/workspaces/{ws}/documents/{id}/extraction` (and "Export JSON" in the UI). Built in `backend/app/extraction/pipeline.py`. `schema_version: "1.0"`.

**Conventions**
* `page` is 1-based. `bbox` = `[x0, y0, x1, y1]` normalised to 0..1 of the page *as displayed* (after any rotation/deskew recorded on the page); the page image endpoint renders the same orientation.
* Every field, line item, party and flag has an **anchor**: `{document_id, page, bbox, line_id, text, confidence}` — `text` is the verbatim source line (a verifiable text anchor).
* Missing values are `null`, never `0`. Printed totals are kept as printed (`raw`) — never corrected.
* `confidence` is the OCR confidence (0..1) for OCR text, `null` for native PDF text.

```jsonc
{
  "schema_version": "1.0",
  "document_id": "uuid", "filename": "02_timber_handwritten_scan.pdf", "content_type": "application/pdf",
  "doc_type": "invoice",            // invoice | credit_note | debit_note | gst_registration | register | agreement | notice | receiving_record | other
  "page_count": 2, "ocr_pages": [1, 2], "processing_seconds": 28.4,
  "parties": [{
    "role": "supplier",             // supplier | bill_to | ship_to | manufacturer | distributor | registrant
    "role_label": "Supplier / seller", "name": "Cedarline Timber Company",
    "gstin": "05DEMOX0205T1ZX", "gstin_format_valid": true,   // GSTIN only from this party's own block / label
    "heading": "SUPPLIER / BILLED FROM", "pages": [1, 2],
    "anchor": {"document_id": "…", "page": 1, "bbox": [0.04,0.13,0.31,0.15], "line_id": "p1-l5", "text": "Legal name: Cedarline Timber Company"},
    "gstin_anchor": {…}, "trade_name": null, "activity": null, "block_text": "…"
  }],
  "invoice": {                      // null for non-invoice documents
    "document_kind": "invoice",
    "vendor": {"value": "Cedarline Timber Company", "gstin": "05DEMOX0205T1ZX", "anchor": {…}},
    "bill_to": {"value": "Juniper Transit", "anchor": {…}},
    "invoice_number": {"value": "CT-205", "raw": "CT-205", "anchor": {…}},
    "invoice_date": {"value": "2026-12-02", "raw": "02 DEC 2026", "anchor": {…}},
    "currency": {"value": "INR", "anchor": {…}},
    "original_invoice_ref": null,   // credit/debit notes: e.g. {"value": "RM-071", …}
    "line_items": [{
      "row_id": "p1-t1-r1", "sku": "CT-001", "hsn": "4407", "description": "Kiln-dried pine board / lot 07",
      "quantity": 10.0, "unit": "EA", "unit_price": 353.0, "amount": 3530.0, "tax_rate": "18%",
      "raw_cells": {"SKU": "CT-001", "Description of goods": "…"}, "arithmetic_ok": true, "anchor": {…}
    }],
    "line_item_count": 24, "line_items_sum": 232036.0,
    "subtotal": {"label": "Net taxable value", "value": 232036.0, "raw": "232,036.00", "anchor": {…}},
    "taxes":   [{"label": "IGST", "value": 41766.48, "raw": "41,766.48", "anchor": {…}}],
    "charges": [], "page_subtotals": [{…}],
    "reported_total": {"label": "Amount due", "value": 273877.48, "raw": "273,877.48", "anchor": {…}},
    "reconciliation": [
      {"check": "row_arithmetic", "status": "ok"},
      {"check": "page_subtotal", "page": 1, "status": "ok", "expected": 139876.0, "found": 139876.0, "difference": 0.0},
      {"check": "rows_vs_subtotal", "status": "ok", …},
      {"check": "computed_vs_reported_total", "status": "mismatch", "expected": 273802.48, "found": 273877.48,
       "difference": 75.0, "formula": "subtotal 232,036.00 + tax 41,766.48"}],
    "warnings": ["Reported total 'Amount due' 273,877.48 differs from subtotal 232,036.00 + tax 41,766.48 = 273,802.48 (difference 75.00). The printed total is kept as reported; review before posting."]
  },
  "tables_summary": [{"table_id": "p1-t1", "page": 1, "rows": 16, "columns": 7, "header": […], "line_items": true}],
  "annotations": [{"type": "handwritten_annotation", "page": 2, "bbox": […], "text": "Recheck freight - hold for review", "confidence": 0.97, …}],
  "review_flags": [{"id": "p1-f3", "type": "unreadable_mark", "severity": "review", "page": 1, "bbox": […],
                    "message": "Pen mark with no recognisable text … review the original.", "ocr_candidate": null}],
  "warnings": ["…", "3 region(s) need manual review (illegible, uncertain or unrecognised marks)."],
  "pages": [{
    "page_number": 1, "width": 595.3, "height": 841.9, "method": "ocr",   // native | ocr | mixed
    "rotation_applied": 0, "deskew_degrees": 0.0,
    "text": "page transcription in reading order",
    "lines":  [{"id": "p1-l1", "text": "TAX INVOICE / DELIVERY CHALLAN", "bbox": […], "source": "ocr", "confidence": 0.99,
                "kind": "text", "review": false}],   // kind: text | annotation | table_header | table_row
    "blocks": [{"type": "heading", "level": 1, "text": "…", "line_ids": ["p1-l1"]}, {"type": "table", "table_id": "p1-t1"}],
    "tables": [{"id": "p1-t1", "header": ["SKU", "Description of goods", "HSN", "Qty/UOM", "Rate INR", "GST", "Taxable INR"],
                "has_header": true, "bbox": […],
                "rows": [{"id": "p1-t1-r1", "cells": ["CT-001", "…"], "cell_bboxes": [[…]], "bbox": […], "min_confidence": 1.0}]}],
    "flags": [ … same shape as review_flags / annotations … ]
  }]
}
```

Flag types: `handwritten_annotation` (info), `low_confidence_text` (0.50 ≤ conf < 0.80; guess kept only as `ocr_candidate`), `illegible_text` (conf < 0.50; shown as `[illegible]`), `fragmentary_handwriting`, `unreadable_mark` (pen strokes with no recognisable text), `rotation_corrected` (info).
