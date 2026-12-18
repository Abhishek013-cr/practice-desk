"""Turn uploaded bytes into per-page text segments with normalised bounding boxes.

Per-page strategy (this is the "clean text vs dense tables vs difficult images" decision):
* native  - the PDF page has a usable text layer: use PyMuPDF words/spans directly
            (exact text, exact coordinates, no OCR cost). Dense tables are handled by the
            same geometric layout step, so they need no special extractor.
* ocr     - the page has (almost) no text layer, or the text layer is garbage: render at
            OCR_DPI and OCR the whole page (with 90/180/270 rotation detection).
* mixed   - the page has a text layer *and* embedded images: keep native text and OCR only
            the image regions (e.g. a photographed handwritten register pasted in a PDF).
Images (PNG/JPEG) are always OCR'd after EXIF transpose and rotation detection.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

import numpy as np

from ..config import settings
from . import ocr

log = logging.getLogger(__name__)

HANDWRITING_FONT_RE = re.compile(r"caveat|hand|script|brush|marker|comic|kalam|indie|shadows|dancing|pacifico|satisfy", re.I)


class UnreadableDocument(Exception):
    """The file cannot be parsed at all (corrupt, truncated, encrypted). Permanent failure."""


@dataclass
class PageInput:
    page_number: int
    width: float
    height: float
    method: str  # native | ocr | mixed
    rotation_applied: int = 0
    segments: list[dict] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)
    deskew_degrees: float = 0.0  # small straightening applied after rotation (page viewer repeats it)


# ----------------------------------------------------------------------------- helpers

def _norm(b, w, h):
    return [round(max(0.0, b[0] / w), 5), round(max(0.0, b[1] / h), 5), round(min(1.0, b[2] / w), 5), round(min(1.0, b[3] / h), 5)]


def _center_inside(b, boxes, pad=0.003):
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return any(x0 - pad <= cx <= x1 + pad and y0 - pad <= cy <= y1 + pad for x0, y0, x1, y1 in boxes)


def ocr_segments(img: np.ndarray, map_box, page_number: int, lines=None) -> tuple[list[dict], list[dict]]:
    """OCR an RGB image. `map_box(x0,y0,x1,y1)` maps pixel boxes to normalised page boxes."""
    lines = ocr.ocr_image(img) if lines is None else lines
    lines += ocr.second_pass_on_ink(img, lines)
    segs, flags = [], []
    img_w = img.shape[1]
    for l in lines:
        bbox = map_box(l.x0, l.y0, l.x1, l.y1)
        # coloured ink, or a clearly slanted *long* line (short boxes give noisy angles)
        annotation = ocr.ink_is_colored(img, l) or (abs(l.tilt_deg) > 3.0 and (l.x1 - l.x0) > 0.12 * img_w)
        seg = {
            "text": l.text,
            "bbox": bbox,
            "source": "ocr",
            "confidence": round(l.confidence, 3),
            "kind": "annotation" if annotation else "text",
        }
        if l.confidence < settings.ocr_reject_confidence:
            flags.append({
                "type": "illegible_text",
                "severity": "review",
                "page": page_number,
                "bbox": bbox,
                "confidence": seg["confidence"],
                "message": "Text region could not be read reliably; the OCR guess is withheld. Check the original.",
                "ocr_candidate": l.text,
            })
            seg["text"] = "[illegible]"
            seg["review"] = True
        elif l.confidence < settings.ocr_review_confidence:
            flags.append({
                "type": "low_confidence_text",
                "severity": "review",
                "page": page_number,
                "bbox": bbox,
                "confidence": seg["confidence"],
                "message": f"Uncertain reading (confidence {seg['confidence']:.2f}); verify against the original.",
                "ocr_candidate": l.text,
            })
            seg["review"] = True
        if annotation and not seg.get("review") and len(re.sub(r"[^A-Za-z0-9]", "", l.text)) < 4:
            # a 1-3 character pen fragment is not a readable note: flag it instead of quoting it
            flags.append({
                "type": "fragmentary_handwriting",
                "severity": "review",
                "page": page_number,
                "bbox": bbox,
                "confidence": seg["confidence"],
                "message": "Only a fragment of a handwritten note could be read; review the original.",
                "ocr_candidate": l.text,
            })
            seg["review"] = True
        elif annotation and not seg.get("review"):
            flags.append({
                "type": "handwritten_annotation",
                "severity": "info",
                "page": page_number,
                "bbox": bbox,
                "confidence": seg["confidence"],
                "message": f"Handwritten/pen annotation recognised: \"{l.text}\"",
                "text": l.text,
            })
        segs.append(seg)
    for box in ocr.unread_ink_marks(img, lines):
        flags.append({
            "type": "unreadable_mark",
            "severity": "review",
            "page": page_number,
            "bbox": map_box(*box),
            "confidence": None,
            "message": "Pen mark with no recognisable text (scribble, signature or struck-out note). Not transcribed; review the original.",
        })
    return segs, flags


def _ocr_full_image(img: np.ndarray, page_number: int):
    angle = ocr.detect_rotation(img)
    if angle:
        img = ocr.rotate(img, angle)
    lines = ocr.ocr_image(img)
    skew = ocr.skew_angle(lines, img.shape[1])
    if abs(skew) > 0.5:  # straighten slanted photos so table rows line up, then read again
        img = ocr.deskew(img, skew)
        lines = ocr.ocr_image(img)
    else:
        skew = 0.0
    h, w = img.shape[:2]
    segs, flags = ocr_segments(img, lambda x0, y0, x1, y1: _norm((x0, y0, x1, y1), w, h), page_number, lines)
    if angle:
        flags.append({
            "type": "rotation_corrected",
            "severity": "info",
            "page": page_number,
            "bbox": [0, 0, 1, 1],
            "confidence": None,
            "message": f"Page was rotated; corrected by {angle} degrees clockwise before OCR.",
        })
    return segs, flags, angle, img, round(skew, 3)


# ----------------------------------------------------------------------------- PDF

def _native_segments(page, W, H) -> list[dict]:
    import pymupdf

    segs = []
    rot = page.rotation
    mat = page.rotation_matrix
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            _cos, sin = line.get("dir", (1, 0))
            rotated_text = abs(sin) > 0.035
            current: list[dict] = []

            def flush():
                if not current:
                    return
                text = "".join(s["text"] for s in current).strip()
                if not text:
                    current.clear()
                    return
                r = pymupdf.Rect(current[0]["bbox"])
                for s in current[1:]:
                    r |= pymupdf.Rect(s["bbox"])
                if rot:
                    r = r * mat
                fonts = " ".join(s.get("font", "") for s in current)
                annotation = rotated_text or bool(HANDWRITING_FONT_RE.search(fonts))
                segs.append({
                    "text": re.sub(r"\s+", " ", text),
                    "bbox": _norm((r.x0, r.y0, r.x1, r.y1), W, H),
                    "source": "native",
                    "confidence": None,
                    "kind": "annotation" if annotation else "text",
                    "size": round(current[0].get("size", 0), 2),
                    "font": current[0].get("font", ""),
                })
                current.clear()

            for span in line.get("spans", []):
                if not span.get("text"):
                    continue
                if current:
                    gap = span["bbox"][0] - current[-1]["bbox"][2]
                    if gap > 1.5 * max(span.get("size", 8), 4):
                        flush()
                current.append(span)
            flush()
    return segs


def read_pdf(data: bytes) -> list[PageInput]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise UnreadableDocument(f"The PDF is damaged or truncated and cannot be opened ({exc.__class__.__name__}).") from exc
    if doc.needs_pass:
        raise UnreadableDocument("The PDF is password-protected.")
    if doc.page_count == 0:
        raise UnreadableDocument("The PDF has no pages.")
    if doc.page_count > settings.max_pdf_pages:
        raise UnreadableDocument(f"The PDF has {doc.page_count} pages; the limit is {settings.max_pdf_pages}.")

    pages: list[PageInput] = []
    for index in range(doc.page_count):
        try:
            page = doc[index]
            rect = page.rect
            W, H = rect.width, rect.height
            native = _native_segments(page, W, H)
        except Exception as exc:
            raise UnreadableDocument(f"Page {index + 1} cannot be parsed ({exc.__class__.__name__}).") from exc
        chars = sum(len(s["text"].replace(" ", "")) for s in native)
        bad = sum(s["text"].count("�") for s in native)
        page_area = W * H
        image_rects = []
        for info in page.get_image_info():
            r = pymupdf.Rect(info["bbox"]) & rect
            if not r.is_empty and r.width * r.height / page_area > 0.02:
                image_rects.append(r)
        pn = index + 1
        if chars < 25 or (chars and bad / chars > 0.2):
            pix = page.get_pixmap(dpi=settings.ocr_dpi)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
            segs, flags, angle, img, skew = _ocr_full_image(np.ascontiguousarray(img), pn)
            if angle in (90, 270):
                W, H = H, W
            pages.append(PageInput(pn, W, H, "ocr", angle, segs, flags, skew))
            continue
        if image_rects:
            segs, flags = list(native), []
            native_boxes = [s["bbox"] for s in native]
            for r in image_rects:
                scale = settings.ocr_dpi / 72.0
                pix = page.get_pixmap(dpi=settings.ocr_dpi, clip=r)
                img = np.ascontiguousarray(
                    np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
                )

                def map_box(x0, y0, x1, y1, r=r, scale=scale):
                    return _norm((r.x0 + x0 / scale, r.y0 + y0 / scale, r.x0 + x1 / scale, r.y0 + y1 / scale), W, H)

                o_segs, o_flags = ocr_segments(img, map_box, pn)
                segs.extend(s for s in o_segs if not _center_inside(s["bbox"], native_boxes))
                flags.extend(o_flags)
            pages.append(PageInput(pn, W, H, "mixed", 0, segs, flags))
            continue
        pages.append(PageInput(pn, W, H, "native", 0, native, []))
    return pages


# ----------------------------------------------------------------------------- images

def load_image(data: bytes) -> np.ndarray:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = settings.max_image_megapixels * 1_000_000
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
    except Exception as exc:
        raise UnreadableDocument(f"The image cannot be decoded ({exc.__class__.__name__}).") from exc
    if im.width < 50 or im.height < 50:
        raise UnreadableDocument("The image is too small to contain readable text.")
    return np.asarray(im)


def read_image(data: bytes) -> list[PageInput]:
    img = load_image(data)
    segs, flags, angle, img, skew = _ocr_full_image(img, 1)
    h, w = img.shape[:2]
    return [PageInput(1, float(w), float(h), "ocr", angle, segs, flags, skew)]


def read_document(data: bytes, content_type: str) -> list[PageInput]:
    if content_type == "application/pdf":
        return read_pdf(data)
    if content_type in ("image/png", "image/jpeg"):
        return read_image(data)
    raise UnreadableDocument(f"Unsupported content type {content_type}")
