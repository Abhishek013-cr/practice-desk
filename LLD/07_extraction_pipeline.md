# LLD 07 — Extraction pipeline

Code: `backend/app/extraction/` (`pages.py` → `layout.py` → `entities.py`, `invoice.py`, orchestrated by `pipeline.py`).

```mermaid
flowchart TD
  B[bytes + sniffed type] --> T{PDF or image?}
  T -->|image| IMG[EXIF transpose, size checks] --> R
  T -->|PDF| P[PyMuPDF open; damaged/encrypted -> permanent failure]
  P --> PG{per page}
  PG -->|text layer >= 25 chars, no big images| N[native: spans -> segments with exact bbox]
  PG -->|no usable text layer| R[render 200 DPI -> rotation check -> OCR -> deskew if slanted -> re-OCR]
  PG -->|text layer + embedded images| MX[native text + OCR of image regions only]
  N & R & MX --> L[layout: rows, tables, XY-cut reading order, headings, paragraphs, page furniture]
  L --> E[parties & GSTIN] --> I[invoice fields, line items, totals, reconciliation]
  L --> F[annotations + review flags]
  I & E & F --> J[JSON (schema 06)]
```

## Clean text vs dense tables vs difficult images
| Input | Path | Cost |
|---|---|---|
| Clean digital page | Native PyMuPDF text: exact characters and coordinates | ~5–10 ms/page (24-page agreement: 0.14–0.27 s total) |
| Dense table (e.g. 173-row GST register) | Same native text; tables recovered geometrically (rows = vertically overlapping segments; a table = ≥2 consecutive rows with ≥3 cells; columns from the header row, each cell assigned to the column it overlaps most; sparse rows that align with the columns are kept; wrapped description lines merge into the row above) | same as native |
| Scanned / photographed / rotated / handwritten | OCR (RapidOCR, PP-OCRv5 English det+rec, ONNX CPU) with the same layout step on OCR boxes | ~5–15 s/page on a laptop CPU (measured on fixtures) |
| Mixed PDF (digital cover + photographed page, or images inside digital pages) | Each page decided separately; image regions OCR'd and merged, OCR lines overlapping native text dropped | OCR cost only for image area |

One layout algorithm serves all three because both native text and OCR produce the same thing: text segments with boxes.

## OCR details (`ocr.py`)
* **When invoked:** only for image uploads, PDF pages with < 25 text characters (or > 20 % replacement characters), and embedded image regions > 2 % of a page.
* **Rotation:** text-detector-only pass on a 1100 px thumbnail; if most boxes are taller than wide, OCR at 90° and 270° and keep the more confident one. 180° lines are handled by the engine's angle classifier.
* **Deskew:** median slant of long lines > 0.5° → rotate and OCR again (photographed pages).
* **Second pass on handwriting:** coloured pen strokes not covered by any recognised line are re-OCR'd at 0.5×/0.7× scale (large loose handwriting reads better smaller); only results with confidence ≥ 0.80 are kept.
* **Handwriting / annotation tag:** stroke colour differs from black/grey (saturation of ink pixels vs the box background), or a long slanted line; native PDF text in a handwriting font or rotated is tagged too.
* **Never guess:** confidence < 0.50 → `[illegible]` + flag; 0.50–0.80 → flag, guess kept only as `ocr_candidate`; pen strokes with no text → `unreadable_mark` flag with bbox; 1–3 character handwriting fragments → `fragmentary_handwriting` flag.
* **Bounds & failures:** one engine per worker process, a semaphore (`OCR_CONCURRENCY`, default 1) serialises calls; per-firm running-job cap bounds OCR share. Engine load/run errors raise `OcrUnavailable` → transient job error → bounded retry with backoff → Failed with reason `extraction`. `OCR_ENABLED=false` turns OCR pages into clear failures while native PDFs keep working.

## Reading order
Recursive XY-cut over segments and table blocks: split into side-by-side columns where a vertical white gap (≥ 2.5 % page width) separates groups that overlap vertically; otherwise split at horizontal gaps ≥ one line height; a row of side-by-side headings is bound to the columns below it ("SUPPLIER / BILLED FROM | REFERENCE / DISPATCH"). Tables are emitted row by row, cells joined with ` | ` in column order, header first. Running headers/footers repeated on most pages are flagged `repeated` and indexed only once.

## Semantic extraction
* **Document type:** keyword rules on the title line, then the top of page 1, then page text.
* **Parties:** headings made only of role words open a party block (Supplier/Seller/Vendor/Billed from; Bill to/Buyer; Consignee/Ship to; Registrant); inside the block `Legal name:`/`Name:` or the first non-label line is the name and a `GSTIN…:` label (or GSTIN-shaped token) is that party's GSTIN. Inline labels (`Manufacturer: X`, `Seller: X`, `Billed to: X`) create parties without borrowing any GSTIN; `<Role> GSTIN: X` lines attach to that role.
* **Invoice:** header synonyms map table columns to description / quantity (+unit) / unit price / amount / tax rate / SKU / HSN; label regexes find invoice number, date (ISO-normalised, day-first for numeric dates), currency (label → ISO codes → symbols), original invoice reference for credit notes; totals by labelled rows (page subtotal, subtotal, tax lines, charges, reported total). Fallback for receipts where OCR returns a whole row as one line: `<desc> <qty> <price> <amount>` after a header line.
* **Reconciliation:** row `qty × price = amount` (±0.05 or 0.5 % of qty), page subtotal vs page rows, rows vs subtotal, `subtotal (or rows) + taxes + charges` vs reported total with an absolute tolerance of 0.05. Mismatches become warnings; values are never changed.
