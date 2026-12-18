"""OCR wrapper around RapidOCR (PaddleOCR PP-OCRv5 models running on ONNX Runtime, CPU only).

Why RapidOCR: it is pip-installable (no system binary), runs on CPU, returns a box and a
confidence for every text line, and on the demo scans it read GSTINs and handwriting-style
notes more accurately than Tesseract 5.

When OCR is invoked (see pipeline.py): only for image uploads, PDF pages without a usable
text layer, and image regions embedded inside otherwise-digital PDF pages.

Resource bounds: one engine per process, created lazily; `OCR_SEMAPHORE` limits concurrent
OCR calls per worker process (settings.ocr_concurrency). Failures raise `OcrUnavailable`,
which the worker treats as a *transient* error (retried with backoff, then Failed).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import numpy as np

from ..config import settings

log = logging.getLogger(__name__)

_engine = None
_engine_lock = threading.Lock()
OCR_SEMAPHORE = threading.BoundedSemaphore(max(1, settings.ocr_concurrency))


class OcrUnavailable(RuntimeError):
    """OCR engine could not be loaded or failed while running (treated as transient)."""


@dataclass
class OcrLine:
    text: str
    confidence: float
    # axis-aligned box in pixel coordinates of the image passed to OCR
    x0: float
    y0: float
    x1: float
    y1: float
    tilt_deg: float  # angle of the top edge of the detected polygon


def _get_engine():
    global _engine
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is None:
            try:
                from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

                _engine = RapidOCR(
                    params={
                        "Global.log_level": "error",
                        "Det.ocr_version": OCRVersion.PPOCRV5,
                        "Det.model_type": ModelType.MOBILE,
                        "Rec.ocr_version": OCRVersion.PPOCRV5,
                        "Rec.model_type": ModelType.MOBILE,
                        "Rec.lang_type": LangRec.EN,
                        **({"EngineConfig.onnxruntime.intra_op_num_threads": settings.onnx_threads,
                            "EngineConfig.onnxruntime.inter_op_num_threads": 1} if settings.onnx_threads > 0 else {}),
                    }
                )
            except Exception as exc:  # pragma: no cover - depends on environment
                raise OcrUnavailable(f"OCR engine could not be loaded: {exc}") from exc
    return _engine


def warm_up() -> None:
    """Load (and on first use download) all OCR models: detection, angle classifier and
    recognition. RapidOCR loads them lazily on the first call that needs them, so we OCR a
    small synthetic text image. Run at Docker build time and at worker start."""
    import cv2

    img = np.full((80, 360, 3), 255, dtype=np.uint8)
    cv2.putText(img, "Invoice 123", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    _run(img)


def _detect_boxes(img: np.ndarray) -> list[tuple[float, float]]:
    """Text-box (width, height) pairs from the detector only (no recognition: cheap)."""
    engine = _get_engine()
    with OCR_SEMAPHORE:
        try:
            result = engine(img, use_det=True, use_cls=False, use_rec=False)
        except Exception as exc:
            raise OcrUnavailable(f"OCR failed: {exc}") from exc
    if result is None or result.boxes is None:
        return []
    out = []
    for box in result.boxes:
        pts = np.asarray(box, dtype=float)
        out.append((float(np.ptp(pts[:, 0])), float(np.ptp(pts[:, 1]))))
    return out


def _run(img: np.ndarray) -> list[OcrLine]:
    if not settings.ocr_enabled:
        raise OcrUnavailable("OCR is disabled by configuration (OCR_ENABLED=false)")
    engine = _get_engine()
    with OCR_SEMAPHORE:
        try:
            result = engine(img, use_det=True, use_cls=True, use_rec=True)
        except Exception as exc:
            raise OcrUnavailable(f"OCR failed: {exc}") from exc
    lines: list[OcrLine] = []
    if result is None or result.boxes is None or result.txts is None:
        return lines
    for box, txt, score in zip(result.boxes, result.txts, result.scores):
        pts = np.asarray(box, dtype=float)
        xs, ys = pts[:, 0], pts[:, 1]
        dx, dy = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
        tilt = float(np.degrees(np.arctan2(dy, dx))) if dx else 90.0
        text = str(txt).strip()
        if not text:
            continue
        lines.append(
            OcrLine(text, float(score), float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()), tilt)
        )
    return lines


def _score(lines: list[OcrLine]) -> float:
    return sum(len(l.text) * l.confidence for l in lines if l.confidence >= 0.6)


def detect_rotation(img: np.ndarray) -> int:
    """Return the clockwise rotation (0/90/180/270) that makes the page upright.

    Cheap check first (text detector only, no recognition): if most text boxes are taller
    than wide, the page is turned sideways. Only then OCR a downscaled copy at 90 and 270
    degrees and keep the orientation with the higher confidence-weighted character count.
    Upside-down lines are handled per line by the engine's angle classifier.
    """
    small = _downscale(img, 1100)
    boxes = _detect_boxes(small)
    if not boxes:
        return 0
    vertical = sum(1 for w, h in boxes if h > 1.3 * w)
    if vertical <= 0.5 * len(boxes):
        return 0
    best, best_score = 0, -1.0
    for angle in (90, 270):
        s = _score(_run(rotate(small, angle)))
        if s > best_score:
            best, best_score = angle, s
    return best


def rotate(img: np.ndarray, angle_cw: int) -> np.ndarray:
    """Rotate clockwise by a multiple of 90 degrees."""
    k = (angle_cw // 90) % 4
    return np.ascontiguousarray(np.rot90(img, k=-k)) if k else img


def _downscale(img: np.ndarray, max_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return img
    import cv2

    return cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def ocr_image(img: np.ndarray) -> list[OcrLine]:
    return _run(img)


def skew_angle(lines: list[OcrLine], img_w: int) -> float:
    """Median slant (degrees) of long text lines; photographed pages are often 1-3 degrees off."""
    tilts = [l.tilt_deg for l in lines if (l.x1 - l.x0) > 0.15 * img_w and abs(l.tilt_deg) < 10]
    return float(np.median(tilts)) if len(tilts) >= 5 else 0.0


def deskew(img: np.ndarray, angle: float) -> np.ndarray:
    import cv2

    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))


# ---------------------------------------------------------------- ink analysis

def ink_is_colored(img: np.ndarray, line: OcrLine) -> bool:
    """True when the strokes of a text line are coloured (e.g. blue pen) rather than black/grey.

    Background colour is estimated from the crop border; "ink" pixels are those far from it.
    Coloured ink on a light background is a common signal for handwritten annotations.
    """
    h, w = img.shape[:2]
    x0, y0 = max(0, int(line.x0)), max(0, int(line.y0))
    x1, y1 = min(w, int(line.x1)), min(h, int(line.y1))
    crop = img[y0:y1, x0:x1].astype(np.int32)
    if crop.size == 0 or crop.shape[0] < 4 or crop.shape[1] < 4:
        return False
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.abs(crop - bg).sum(axis=2)
    ink = crop[dist > 120]
    if len(ink) < 15:
        return False
    mx, mn = ink.max(axis=1), ink.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1)
    bg_light = bg.mean() > 170
    return bool(bg_light and np.median(sat) > 0.28)


def second_pass_on_ink(img: np.ndarray, lines: list[OcrLine]) -> list[OcrLine]:
    """Re-read pen strokes that the full-page pass did not recognise.

    Printed text reads best at ~200 DPI, but large loose handwriting is often detected better
    when downscaled. Only the unexplained ink regions are re-OCR'd (cheap, bounded), and only
    confident results are kept; the rest remain flagged for review by `unread_ink_marks`.
    """
    import cv2

    h, w = img.shape[:2]
    found: list[OcrLine] = []
    for (x0, y0, x1, y1) in unread_ink_marks(img, lines)[:20]:
        pad_x, pad_y = int(0.25 * (x1 - x0)) + 20, 20
        cx0, cy0 = max(0, x0 - pad_x), max(0, y0 - pad_y)
        cx1, cy1 = min(w, x1 + pad_x), min(h, y1 + pad_y)
        crop = np.ascontiguousarray(img[cy0:cy1, cx0:cx1])
        for scale in (0.5, 0.7):
            small = cv2.resize(crop, (max(8, int(crop.shape[1] * scale)), max(8, int(crop.shape[0] * scale))), interpolation=cv2.INTER_AREA)
            got = [l for l in _run(small) if l.confidence >= settings.ocr_review_confidence and len(l.text) >= 2]
            if got:
                for l in got:
                    found.append(OcrLine(l.text, l.confidence, cx0 + l.x0 / scale, cy0 + l.y0 / scale,
                                         cx0 + l.x1 / scale, cy0 + l.y1 / scale, l.tilt_deg))
                break
    # drop second-pass lines that duplicate text already found in the first pass
    out = []
    for l in found:
        if not any(abs(l.x0 - o.x0) < 15 and abs(l.y0 - o.y0) < 15 for o in lines + out):
            out.append(l)
    return out


def unread_ink_marks(img: np.ndarray, lines: list[OcrLine], min_area_frac: float = 0.0004) -> list[tuple[int, int, int, int]]:
    """Find coloured pen strokes that OCR did not turn into text (scribbles, struck-out marks).

    Returns pixel boxes. These become `needs_review` flags so nothing illegible is guessed.
    """
    import cv2

    h, w = img.shape[:2]
    arr = img.astype(np.int32)
    mx, mn = arr.max(axis=2), arr.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1)
    mask = ((sat > 0.15) & (mx < 210) & (mx > 40)).astype(np.uint8)
    for l in lines:  # remove strokes already explained by recognised text
        pad = 6
        mask[max(0, int(l.y0) - pad): int(l.y1) + pad, max(0, int(l.x0) - pad): int(l.x1) + pad] = 0
    if mask.sum() == 0:
        return []
    mask = cv2.dilate(mask, np.ones((15, 15), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < min_area_frac * w * h or bh > 0.2 * h or bw > 0.6 * w:
            continue
        boxes.append((int(x), int(y), int(x + bw), int(y + bh)))
    return boxes
