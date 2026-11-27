"""Layer 1: OCR_Engine, PaddleOCR PP-OCRv5 with bounding boxes (requirement 3).

Targets the PaddleOCR 3.x API (``paddleocr.PaddleOCR(...).predict(ndarray)``).
Each result item is dict-like with parallel lists ``rec_texts``,
``rec_scores`` and ``rec_polys`` (or ``rec_boxes``). Polygons are converted to
axis-aligned integer boxes, clipped to the prepared image, and invalid boxes
are dropped before ``line_id`` is assigned (gap-free, from 0).

PaddleOCR is imported lazily so this module imports without it. The model
factory is injectable (:func:`set_model_factory`) for tests.
"""

from __future__ import annotations

import io
import logging
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from enum import Enum
from typing import Any, Callable, Iterable

from soibill.bill_reader.models import Bbox, OcrLine
from soibill.utils.bbox_utils import clip_and_validate, reading_order
from soibill.utils.image_utils import PreparedImage

logger = logging.getLogger(__name__)

OCR_TIMEOUT_S = 3.0

# PP-OCRv5 accented Latin recognizer (covers Vietnamese), CPU.
OCR_VERSION = "PP-OCRv5"
OCR_LANG = "latin"
OCR_DEVICE = "cpu"


class OcrError(Enum):
    OCR_TIMEOUT = "OCR_TIMEOUT"
    OCR_RUNTIME_ERROR = "OCR_RUNTIME_ERROR"


_MODEL: Any = None  # module-global, loaded once per execution environment
_MODEL_LOCK = threading.Lock()
_MODEL_FACTORY: Callable[[], Any] | None = None


def _default_factory() -> Any:
    from paddleocr import PaddleOCR  # lazy: heavy and absent in unit tests

    return PaddleOCR(
        lang=OCR_LANG,
        ocr_version=OCR_VERSION,
        device=OCR_DEVICE,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )


def set_model_factory(factory: Callable[[], Any] | None) -> None:
    """Override the model factory (tests) and drop any loaded model."""
    global _MODEL, _MODEL_FACTORY
    with _MODEL_LOCK:
        _MODEL_FACTORY = factory
        _MODEL = None


def get_model() -> Any:
    """Lazy singleton: the model is built once and reused (criterion 3.7)."""
    global _MODEL
    if _MODEL is None:
        with _MODEL_LOCK:
            if _MODEL is None:
                _MODEL = (_MODEL_FACTORY or _default_factory)()
    return _MODEL


def _poly_to_bbox(poly: Any) -> Bbox | None:
    """Axis-aligned box from a polygon ``[[x, y], ...]`` or ``[x0, y0, x1, y1]``."""
    try:
        pts = [[float(v) for v in p] for p in poly]  # polygon points
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
    except (TypeError, ValueError):
        try:
            flat = [float(v) for v in poly]
        except (TypeError, ValueError):
            return None
        if len(flat) != 4:
            return None
        xs, ys = [flat[0], flat[2]], [flat[1], flat[3]]
    if not xs or not ys or not all(math.isfinite(v) for v in xs + ys):
        return None
    return Bbox(
        math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))
    )


def _clean_confidence(score: Any) -> float:
    try:
        value = float(score)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(value):
        return 0.0
    return min(max(value, 0.0), 1.0)


def _assign_line_ids(
    raw: Iterable[tuple[str, Bbox | None, float]], width: int, height: int
) -> list[OcrLine]:
    """Drop invalid boxes, order top-to-bottom/left-to-right, number from 0."""
    kept: list[tuple[str, Bbox, float]] = []
    for text, bbox, conf in raw:
        if bbox is None:
            continue
        clipped = clip_and_validate(bbox, width, height)
        if clipped is not None:
            kept.append((text, clipped, _clean_confidence(conf)))
    order = reading_order([b for _, b, _ in kept])
    return [
        OcrLine(line_id=n, text=kept[i][0], bbox=kept[i][1], confidence=kept[i][2])
        for n, i in enumerate(order)
    ]


def _decode(prepared: PreparedImage) -> Any:
    """Prepared image bytes to a BGR ndarray (PaddleOCR input convention)."""
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(prepared.data)) as img:
        rgb = np.asarray(img.convert("RGB"))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def _result_field(res: Any, key: str) -> Any:
    try:
        value = res[key]
    except (KeyError, TypeError):
        value = None
    if value is None and hasattr(res, "json"):
        value = (res.json.get("res") or {}).get(key)
    return value


def _extract_raw(results: Any) -> list[tuple[str, Bbox | None, float]]:
    raw: list[tuple[str, Bbox | None, float]] = []
    for res in results or []:
        texts = _result_field(res, "rec_texts")
        if texts is None:
            continue
        scores = _result_field(res, "rec_scores")
        geoms = _result_field(res, "rec_polys")
        if geoms is None:
            geoms = _result_field(res, "rec_boxes")
        if geoms is None or scores is None:
            raise ValueError("OCR result lacks rec_scores or rec_polys/rec_boxes")
        for text, score, geom in zip(list(texts), list(scores), list(geoms)):
            raw.append((str(text), _poly_to_bbox(geom), score))
    return raw


def _run(prepared: PreparedImage) -> list[OcrLine]:
    image = _decode(prepared)
    results = get_model().predict(image)
    return _assign_line_ids(_extract_raw(results), prepared.width, prepared.height)


def recognize(
    prepared: PreparedImage, timeout_s: float = OCR_TIMEOUT_S
) -> list[OcrLine] | OcrError:
    """Run OCR within ``timeout_s`` seconds in a worker thread.

    Returns OcrLine entries (possibly empty) or ``OcrError``. A timed-out worker
    cannot be killed; it is abandoned and its result discarded.
    """
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
    try:
        future = executor.submit(_run, prepared)
        try:
            return future.result(timeout=timeout_s)
        except FutureTimeout:
            logger.warning("ocr timeout after %.1fs", timeout_s)
            return OcrError.OCR_TIMEOUT
        except Exception as exc:  # noqa: BLE001 - containment, no OCR text logged
            logger.warning("ocr runtime error: %s", type(exc).__name__)
            return OcrError.OCR_RUNTIME_ERROR
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
