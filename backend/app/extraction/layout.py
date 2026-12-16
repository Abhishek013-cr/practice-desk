"""Geometric layout analysis shared by native-PDF text and OCR output.

Input: "segments" — short runs of text with a normalised bounding box (0..1 of the page).
Output: reading-ordered blocks (headings, paragraphs, tables) and structured tables.

Algorithm (deliberately simple and explainable):
1. Group segments into *rows* (segments whose vertical extents overlap).
2. A run of >= 2 consecutive rows that each have >= 3 separate cells is a *table*.
   Columns come from the header row; every cell is assigned to the column it overlaps most.
3. Everything else is ordered with a recursive XY-cut: split into side-by-side columns when
   there is a clear vertical white gap, otherwise split at large horizontal gaps, so a
   two-column "Supplier | Reference" block is read column by column, not line-interleaved.
4. Lines inside a region become paragraphs; numbered / ALL-CAPS / larger-font lines become headings.
"""
from __future__ import annotations

import re
from statistics import median

NUMERIC_RE = re.compile(r"^[\s(+\-–]*[₹$€£]?\s*[\d,]+(\.\d+)?\s*%?\)?\s*[A-Za-z]{0,5}$")
NUMBERED_HEADING_RE = re.compile(r"^(\d{1,2}\.(?:\d{1,2}\.?)*)\s+([A-Z][^.]{1,90})$")


def is_numeric(text: str) -> bool:
    return bool(NUMERIC_RE.match(text.strip()))


def _h(s):
    return s["bbox"][3] - s["bbox"][1]


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


# ----------------------------------------------------------------------------- rows

def group_rows(segments: list[dict]) -> list[list[dict]]:
    rows: list[list[dict]] = []
    for seg in sorted(segments, key=lambda s: (s["bbox"][1] + s["bbox"][3]) / 2):
        y0, y1 = seg["bbox"][1], seg["bbox"][3]
        placed = False
        if rows:
            row = rows[-1]
            ry0 = median(s["bbox"][1] for s in row)
            ry1 = median(s["bbox"][3] for s in row)
            overlap = min(y1, ry1) - max(y0, ry0)
            if overlap >= 0.5 * min(y1 - y0, ry1 - ry0):
                row.append(seg)
                placed = True
        if not placed:
            rows.append([seg])
    for row in rows:
        row.sort(key=lambda s: s["bbox"][0])
    return rows


# ----------------------------------------------------------------------------- tables

def _row_box(row):
    return _union([s["bbox"] for s in row])


def detect_tables(rows: list[list[dict]], line_h: float) -> tuple[list[dict], set[int]]:
    """Return (tables, ids of segments consumed by tables)."""
    tables: list[dict] = []
    used: set[int] = set()
    i = 0
    while i < len(rows):
        if len(rows[i]) < 3:
            i += 1
            continue
        run = [i]
        j = i + 1
        while j < len(rows):
            gap = _row_box(rows[j])[1] - _row_box(rows[run[-1]])[3]
            if gap > 4.0 * line_h:
                break
            if len(rows[j]) >= 3:
                run.append(j)
                j += 1
                continue
            # a sparse row (blank cells, e.g. missing quantity) that sits in the table's columns
            if len(rows[j]) == 2 and gap < 1.8 * line_h and _aligned(rows[j], rows[run[0]]) and not TOTALS_HINT.search(rows[j][0]["text"]):
                run.append(j)
                j += 1
                continue
            # a short row sandwiched between table rows is a wrapped-cell continuation
            if (
                j + 1 < len(rows)
                and len(rows[j + 1]) >= 3
                and _row_box(rows[j + 1])[1] - _row_box(rows[j])[3] < 2.0 * line_h
                and not any(is_numeric(s["text"]) for s in rows[j])
            ):
                run.append(j)
                j += 1
                continue
            break
        multi = [k for k in run if len(rows[k]) >= 3]
        if len(multi) >= 2:
            tables.append(_build_table([rows[k] for k in run]))
            for k in run:
                used.update(id(s) for s in rows[k])
            i = j
        else:
            i += 1
    return tables, used


TOTALS_HINT = re.compile(r"\b(sub-?total|total|tax|gst|vat|amount due|balance|payable)\b", re.I)


def _aligned(row, anchor) -> bool:
    """Every segment of `row` starts inside (or right under) one of the anchor row's cells."""
    spans = [(s["bbox"][0] - 0.02, s["bbox"][2] + 0.06) for s in anchor]
    return all(any(a <= seg["bbox"][0] <= b or a <= seg["bbox"][2] <= b for a, b in spans) for seg in row)


def _looks_like_header(row) -> bool:
    texts = [s["text"] for s in row]
    numeric = sum(1 for t in texts if is_numeric(t))
    return numeric <= max(0, len(texts) // 4)


def _build_table(rows: list[list[dict]]) -> dict:
    header_row = rows[0] if _looks_like_header(rows[0]) else None
    anchor = header_row or max(rows, key=len)
    left = min(s["bbox"][0] for r in rows for s in r)
    right = max(s["bbox"][2] for r in rows for s in r)
    bounds = [left]
    for a, b in zip(anchor, anchor[1:]):
        bounds.append((a["bbox"][2] + b["bbox"][0]) / 2)
    bounds.append(right)
    spans = list(zip(bounds[:-1], bounds[1:]))
    ncol = len(spans)

    def col_of(seg):
        x0, x1 = seg["bbox"][0], seg["bbox"][2]
        best, best_ov = 0, -1.0
        for c, (a, b) in enumerate(spans):
            ov = min(x1, b) - max(x0, a)
            if ov > best_ov:
                best, best_ov = c, ov
        return best

    out_rows = []
    data_rows = rows[1:] if header_row else rows
    for row in data_rows:
        cells = [""] * ncol
        boxes: list[list | None] = [None] * ncol
        conf = []
        for seg in row:
            c = col_of(seg)
            cells[c] = (cells[c] + " " + seg["text"]).strip()
            boxes[c] = seg["bbox"] if boxes[c] is None else _union([boxes[c], seg["bbox"]])
            if seg.get("confidence") is not None:
                conf.append(seg["confidence"])
        filled = sum(1 for c in cells if c)
        if filled < 3 and out_rows and not any(is_numeric(c) for c in cells if c):
            # wrapped description (no numbers): merge into the previous row
            prev = out_rows[-1]
            for c in range(ncol):
                if cells[c]:
                    prev["cells"][c] = (prev["cells"][c] + " " + cells[c]).strip()
                    prev["cell_bboxes"][c] = boxes[c] if prev["cell_bboxes"][c] is None else _union([prev["cell_bboxes"][c], boxes[c]])
            prev["bbox"] = _union([prev["bbox"], _row_box(row)])
            continue
        out_rows.append({
            "cells": cells,
            "cell_bboxes": boxes,
            "bbox": _row_box(row),
            "min_confidence": min(conf) if conf else None,
            "segments": row,
        })
    header = [s["text"] for s in header_row] if header_row else [f"col{c + 1}" for c in range(ncol)]
    all_boxes = [_row_box(r) for r in rows]
    return {"header": header, "has_header": header_row is not None, "rows": out_rows, "bbox": _union(all_boxes)}


# ----------------------------------------------------------------------------- XY-cut

def _split_columns(items, min_gap):
    xs = sorted(items, key=lambda it: it["bbox"][0])
    groups, cur, cur_x1 = [], [xs[0]], xs[0]["bbox"][2]
    for it in xs[1:]:
        if it["bbox"][0] - cur_x1 >= min_gap:
            groups.append(cur)
            cur = [it]
        else:
            cur.append(it)
        cur_x1 = max(cur_x1, it["bbox"][2])
    groups.append(cur)
    return groups


def _split_rows(items, min_gap):
    ys = sorted(items, key=lambda it: it["bbox"][1])
    groups, cur, cur_y1 = [], [ys[0]], ys[0]["bbox"][3]
    for it in ys[1:]:
        if it["bbox"][1] - cur_y1 >= min_gap:
            groups.append(cur)
            cur = [it]
        else:
            cur.append(it)
        cur_y1 = max(cur_y1, it["bbox"][3])
    groups.append(cur)
    return groups


def xy_order(items: list[dict], line_h: float, depth: int = 0) -> list[list[dict]]:
    """Return reading-ordered *regions* (lists of items)."""
    if len(items) <= 1 or depth > 12:
        return [items] if items else []
    cols = _split_columns(items, 0.025)
    if len(cols) > 1 and all(len(c) >= 2 for c in cols):
        y_ranges = [(_union([i["bbox"] for i in c])[1], _union([i["bbox"] for i in c])[3]) for c in cols]
        overlapping = all(min(a[1], b[1]) - max(a[0], b[0]) > 0 for a, b in zip(y_ranges, y_ranges[1:]))
        if overlapping:
            out = []
            for c in cols:
                out.extend(xy_order(c, line_h, depth + 1))
            return out
    bands = [b for b, _ in _bind_column_headings(_split_rows(items, 1.0 * line_h))]
    if len(bands) > 1:
        out = []
        for b in bands:
            out.extend(xy_order(b, line_h, depth + 1))
        return out
    # Leaf. Look closer (tighter row gaps) only to find "headings over columns" patterns such
    # as "SUPPLIER | BILL TO" with values right underneath; other rows stay one region so
    # paragraphs are not broken apart.
    fine = _bind_column_headings(_split_rows(items, 0.3 * line_h))
    if any(bound for _, bound in fine):
        out, pending = [], []
        for band, bound in fine:
            if bound:
                if pending:
                    out.append(pending)
                    pending = []
                out.extend(xy_order(band, line_h, depth + 1))
            else:
                pending = pending + band
        if pending:
            out.append(pending)
        return out
    return [items]


def _is_heading_item(it) -> bool:
    return it["kind"] == "seg" and heading_level(it["seg"]["text"]) is not None


def _bind_column_headings(bands):
    """Keep a row of side-by-side headings together with the columns directly below them.

    Returns (band, bound) pairs; bound=True when a heading row was merged with its columns.
    """
    out, k = [], 0
    while k < len(bands):
        band = bands[k]
        if k + 1 < len(bands) and len(band) >= 2 and all(_is_heading_item(it) for it in band):
            cols = _split_columns(band + bands[k + 1], 0.025)
            if len(cols) == len(band) and all(len(c) >= 2 for c in cols):
                out.append((band + bands[k + 1], True))
                k += 2
                continue
        out.append((band, False))
        k += 1
    return out


# ----------------------------------------------------------------------------- headings & paragraphs

def heading_level(text: str, size_ratio: float = 1.0) -> int | None:
    t = text.strip()
    m = NUMBERED_HEADING_RE.match(t)
    if m and len(t) <= 90 and not t.endswith("."):
        return m.group(1).strip(".").count(".") + 1
    letters = [ch for ch in t if ch.isalpha()]
    words = t.split()
    if len(letters) >= 3 and 1 <= len(words) <= 8 and sum(ch.isupper() for ch in letters) / len(letters) > 0.85:
        return 1
    if size_ratio >= 1.3 and len(words) <= 12:
        return 1
    return None


def build_layout(segments: list[dict], median_size: float | None = None) -> dict:
    """Order segments, detect tables and paragraphs. Returns blocks/tables/lines."""
    segments = [s for s in segments if s["text"].strip()]
    if not segments:
        return {"blocks": [], "tables": [], "lines": []}
    line_h = median(_h(s) for s in segments) or 0.01
    rows = group_rows(segments)
    tables, used = detect_tables(rows, line_h)

    items: list[dict] = []
    for t_index, t in enumerate(tables):
        items.append({"kind": "table", "bbox": t["bbox"], "table_index": t_index})
    for s in segments:
        if id(s) not in used:
            items.append({"kind": "seg", "bbox": s["bbox"], "seg": s})

    regions = xy_order(items, line_h)
    blocks: list[dict] = []
    ordered_lines: list[dict] = []
    sizes = [s.get("size") for s in segments if s.get("size")]
    med_size = median_size or (median(sizes) if sizes else None)

    for region in regions:
        tbls = [it for it in region if it["kind"] == "table"]
        segs = [it["seg"] for it in region if it["kind"] == "seg"]
        # tables and loose segments of one region are emitted in vertical order
        events = [(t["bbox"][1], "table", t) for t in tbls]
        if segs:
            for line in _region_lines(segs):
                events.append((line["bbox"][1], "line", line))
        events.sort(key=lambda e: e[0])
        para: list[dict] = []

        def flush():
            if para:
                blocks.append({
                    "type": "paragraph",
                    "text": " ".join(p["text"] for p in para),
                    "bbox": _union([p["bbox"] for p in para]),
                    "lines": list(para),
                })
                para.clear()

        for _, kind, obj in events:
            if kind == "table":
                flush()
                tbl = tables[obj["table_index"]]
                blocks.append({"type": "table", "table_index": obj["table_index"], "bbox": tbl["bbox"]})
                if tbl["has_header"]:
                    ordered_lines.append({
                        "text": " | ".join(tbl["header"]),
                        "bbox": tbl["bbox"],
                        "source": "layout",
                        "confidence": None,
                        "kind": "table_header",
                    })
                for r in tbl["rows"]:
                    ordered_lines.append({
                        "text": " | ".join(c for c in r["cells"] if c),
                        "bbox": r["bbox"],
                        "source": r["segments"][0].get("source", "native"),
                        "confidence": r["min_confidence"],
                        "kind": "table_row",
                    })
                continue
            line = obj
            ordered_lines.append(line)
            ratio = (line.get("size") / med_size) if (line.get("size") and med_size) else 1.0
            level = heading_level(line["text"], ratio)
            if level is not None and line.get("kind") != "annotation":
                flush()
                blocks.append({"type": "heading", "level": level, "text": line["text"], "bbox": line["bbox"], "lines": [line]})
                continue
            if para:
                prev = para[-1]
                gap = line["bbox"][1] - prev["bbox"][3]
                same_kind = prev.get("kind") == line.get("kind")
                if gap > 0.9 * line_h or not same_kind or line.get("kind") == "annotation":
                    flush()
            para.append(line)
        flush()

    return {"blocks": blocks, "tables": tables, "lines": ordered_lines}


def _region_lines(segs: list[dict]) -> list[dict]:
    """Merge segments of a region that share a row into display lines (left to right)."""
    out = []
    for row in group_rows(segs):
        # keep visually separate pieces (large gap) as separate lines to preserve cell meaning
        cur = [row[0]]
        for s in row[1:]:
            gap = s["bbox"][0] - cur[-1]["bbox"][2]
            if gap > 0.04 or s.get("kind") != cur[-1].get("kind"):
                out.append(_merge(cur))
                cur = [s]
            else:
                cur.append(s)
        out.append(_merge(cur))
    return out


def _merge(segs):
    if len(segs) == 1:
        return dict(segs[0])
    conf = [s["confidence"] for s in segs if s.get("confidence") is not None]
    return {
        "text": " ".join(s["text"] for s in segs),
        "bbox": _union([s["bbox"] for s in segs]),
        "source": segs[0].get("source"),
        "confidence": min(conf) if conf else None,
        "kind": segs[0].get("kind", "text"),
        "size": segs[0].get("size"),
        "review": any(s.get("review") for s in segs),
    }
