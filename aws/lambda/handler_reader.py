"""Lambda: handler_reader (Reader_Handler, layer 1 of SoiBill).

Invoked directly by the Orchestrator Lambda with ``{"image_key": "uploads/<random>"}``.
Sequence: env check -> S3 read -> validate -> OCR -> extract -> verify.

Returns either a BillReading dict (five top-level keys) or, for image
rejections, ``STORAGE_ERROR`` and ``CONFIG_ERROR``, ``{"error_code", "message"}``.
No exception escapes ``handler``. The reader writes nothing to S3 and decides
nothing about RECEIVED / NOT_FOUND / TAMPERED_SUSPECTED.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

_T_IMPORT = time.perf_counter()

try:  # the container image sets PYTHONPATH; this fallback serves a source checkout
    import soibill  # noqa: F401
except ImportError:  # pragma: no cover
    _src = Path(__file__).resolve().parents[2] / "src"
    if _src.is_dir():
        sys.path.insert(0, str(_src))

from soibill import config  # noqa: E402
from soibill.bill_reader import extractor, ocr, verifier  # noqa: E402
from soibill.bill_reader.extractor import ExtractorError  # noqa: E402
from soibill.bill_reader.models import (  # noqa: E402
    READER_STATUS_EXTRACTOR_UNAVAILABLE,
    READER_STATUS_OCR_EMPTY,
    READER_STATUS_OCR_FAILED,
    READER_STATUS_OK,
    READER_STATUS_SCHEMA_INVALID,
    BillReading,
    ImageSize,
    OcrLine,
    all_unreadable_fields,
)
from soibill.bill_reader.ocr import OcrError  # noqa: E402
from soibill.utils.image_utils import MAX_BYTES, ImageError, PreparedImage, validate_and_prepare  # noqa: E402
from soibill.utils.json_utils import reading_to_dict  # noqa: E402
from soibill.utils.logger import get_logger  # noqa: E402
from soibill.utils.text_mask import mask_long_digits  # noqa: E402

log = get_logger("soibill.handler_reader")

UPLOAD_PREFIX = "uploads/"
S3_TIMEOUT_S = 5.0

# Non-accusatory messages (10.11).
_MESSAGES = {
    "CONFIG_ERROR": "Cấu hình dịch vụ chưa đầy đủ.",
    "STORAGE_ERROR": "Không đọc được ảnh từ kho lưu trữ.",
    "IMAGE_UNREADABLE": "Không đọc được ảnh.",
    "UNSUPPORTED_FORMAT": "Định dạng ảnh không được hỗ trợ (chỉ PNG hoặc JPG).",
    "IMAGE_TOO_LARGE": "Ảnh lớn hơn 10 MB.",
}

_MISSING_KEY_CODES = frozenset({"NoSuchKey", "404", "NotFound"})

_S3_CLIENT: Any = None
_COLD = True


# --- S3 client (lazy, injectable) ---------------------------------------------------------


def set_s3_client(client: Any) -> None:
    """Inject an S3 client (tests); ``None`` resets to the lazy boto3 client."""
    global _S3_CLIENT
    _S3_CLIENT = client


def _get_s3_client() -> Any:
    global _S3_CLIENT
    if _S3_CLIENT is None:
        import boto3  # lazy
        from botocore.config import Config

        _S3_CLIENT = boto3.client(
            "s3",
            region_name=config.aws_region() or "us-east-1",
            config=Config(
                connect_timeout=S3_TIMEOUT_S,
                read_timeout=S3_TIMEOUT_S,
                retries={"max_attempts": 1, "mode": "standard"},
            ),
        )
    return _S3_CLIENT


# --- Cold start ----------------------------------------------------------------------------


# Lambda gives the init phase 10 s and kills it after that; init also gets boosted CPU, unlike the
# time between requests. The OCR runtime import, the engine build and the first inference took
# 9.75-10 s together on AWS, so one daemon thread does all three and init waits for it only until
# ``_INIT_BUDGET_S`` after this module was imported. The runtime start-up and the imports before that
# also count against the 10 s, so 8 s was too much: the first cold start after a deploy (engine build
# 7 s instead of 1-2 s) hit `Init Duration: 9999 ms, Status: timeout` on 2026-11-30. If the thread is not
# done by then, init returns anyway and the first request waits for it BEFORE it reads S3 (the thread
# would starve the S3 read); that wait is bounded by the time left in the request.
_INIT_BUDGET_S = 5.0
_WARM_DONE = threading.Event()
_WARM_LOCK = threading.Lock()
_WARM_THREAD: threading.Thread | None = None
_WAIT_RESERVE_S = 6.0  # time kept for OCR (5 s) and the extractor after the wait
_LAMBDA_TIMEOUT_S = 15.0  # reader timeout in aws/template.yaml, used when there is no context


def _import_ocr_runtime() -> None:
    import onnxruntime  # noqa: F401
    import rapidocr  # noqa: F401


def _warm_worker(t_init: float) -> None:
    """Import the OCR runtime, build the engine, run one inference; log ``reader_init``. Never raises."""
    stats: dict[str, Any] = {"import_ms": int(_STARTUP_MS)}
    stage = "ocr_import"
    try:
        t = time.perf_counter()
        _import_ocr_runtime()
        stats["ocr_import_ms"] = _ms(t, time.perf_counter())
        stage = "engine"
        t = time.perf_counter()
        ocr.get_model()
        stats["engine_ms"] = _ms(t, time.perf_counter())
        stage = "warm"
        t = time.perf_counter()
        ocr.warm_up()
        stats["warm_ms"] = _ms(t, time.perf_counter())
        stats["warm_ok"] = True
    except Exception as exc:  # noqa: BLE001 - the first request loads the model lazily instead
        detail = str(exc)[:200] if isinstance(exc, OSError) else None  # a path, never OCR text
        stats.update({"warm_ok": False, "failed_stage": stage})
        try:
            log.warning("ocr_warmup_failed", extra={"error_type": type(exc).__name__, "error_detail": detail})
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            stats["total_ms"] = _ms(t_init, time.perf_counter())
            log.info("reader_init", extra=stats)
        except Exception:  # noqa: BLE001
            pass
        _WARM_DONE.set()  # always, or every request would wait for the full budget


def _warm_ocr() -> bool:
    """Start the OCR warm-up thread (3.7). Only in Lambda; at most one thread; never raises."""
    global _WARM_THREAD
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME") or os.environ.get("SOIBILL_WARM_OCR") == "0":
        return False
    with _WARM_LOCK:
        if _WARM_THREAD is not None:
            return False
        try:
            _WARM_DONE.clear()
            _WARM_THREAD = threading.Thread(
                target=_warm_worker, args=(_T_IMPORT,), name="ocr-warm", daemon=True
            )
            _WARM_THREAD.start()
            _WARM_DONE.wait(max(0.0, _INIT_BUDGET_S - (time.perf_counter() - _T_IMPORT)))
        except Exception as exc:  # noqa: BLE001
            _WARM_THREAD = None
            _WARM_DONE.set()
            log.warning("ocr_warmup_failed", extra={"error_type": type(exc).__name__, "error_detail": None})
            return False
    return True


def _remaining_s(context: Any, t0: float) -> float:
    getter = getattr(context, "get_remaining_time_in_millis", None)
    if callable(getter):
        try:
            return max(0.0, float(getter()) / 1000.0)
        except Exception:  # noqa: BLE001
            pass
    return max(0.0, _LAMBDA_TIMEOUT_S - (time.perf_counter() - t0))


def _wait_for_warm(context: Any, t0: float) -> tuple[bool, int]:
    """Wait for the warm-up thread, keeping ``_WAIT_RESERVE_S`` of the Lambda time. (ready, waited_ms)."""
    if _WARM_THREAD is None or _WARM_DONE.is_set():
        return True, 0
    budget = max(0.0, _remaining_s(context, t0) - _WAIT_RESERVE_S)
    t = time.perf_counter()
    ready = _WARM_DONE.wait(budget)
    return ready, _ms(t, time.perf_counter())


_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)


# --- Helpers -------------------------------------------------------------------------------


def _check_required_env() -> list[str]:
    """Names of required variables that are missing or empty (never their values)."""
    return [name for name in config.REQUIRED_READER_ENV if not os.environ.get(name, "").strip()]


def _error(code: str) -> dict[str, str]:
    return {"error_code": code, "message": _MESSAGES.get(code, "Không xử lý được yêu cầu.")}


def _ms(start: float, end: float) -> int:
    return max(0, int((end - start) * 1000))


def _safe_lines(lines: list[OcrLine]) -> list[OcrLine]:
    return [
        OcrLine(l.line_id, mask_long_digits(l.text), l.bbox, l.confidence) for l in lines
    ]


def _finish_timings(timings: dict[str, int], t0: float) -> dict[str, int]:
    out = {k: max(0, int(timings.get(k, 0))) for k in ("validate", "store", "ocr_wait", "ocr", "extract", "verify")}
    out["total"] = max(_ms(t0, time.perf_counter()), sum(out.values()))
    return out


def _build_billreading(
    fields: dict, lines: list[OcrLine], size: ImageSize, status: str, timings: dict[str, int]
) -> dict[str, Any]:
    reading = BillReading(
        fields=fields,
        ocr_lines=_safe_lines(lines),
        image_size=size,
        reader_status=status,
        timings_ms=timings,
    )
    return reading_to_dict(reading)


def _terminal_unreadable(
    reader_status: str, image_size: ImageSize, timings: dict[str, int], lines: list[OcrLine] | None = None
) -> dict[str, Any]:
    """BillReading with all nine fields UNREADABLE for a non-OK ``reader_status``."""
    return _build_billreading(all_unreadable_fields(), lines or [], image_size, reader_status, timings)


def _read_object(key: str) -> bytes | str:
    """Read the object within 5 s. Returns bytes or an error code (STORAGE_ERROR / IMAGE_UNREADABLE)."""
    bucket = config.upload_bucket()
    if not bucket:
        return "STORAGE_ERROR"

    def _get() -> bytes:
        resp = _get_s3_client().get_object(Bucket=bucket, Key=key)
        body = resp["Body"]
        try:
            return body.read(MAX_BYTES + 1)  # one byte past the cap is enough to reject
        finally:
            close = getattr(body, "close", None)
            if close:
                close()

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="s3")
    try:
        future = executor.submit(_get)
        try:
            return future.result(timeout=S3_TIMEOUT_S)
        except FutureTimeout:
            log.warning("s3_read_failed", extra={"image_key": key, "result": "timeout"})
            return "STORAGE_ERROR"
        except Exception as exc:  # noqa: BLE001
            response = getattr(exc, "response", None)
            code = str(response.get("Error", {}).get("Code", "")) if isinstance(response, dict) else ""
            if code in _MISSING_KEY_CODES:
                log.info("s3_read_failed", extra={"image_key": key, "result": "missing"})
                return "IMAGE_UNREADABLE"
            log.warning("s3_read_failed", extra={"image_key": key, "result": code or type(exc).__name__})
            return "STORAGE_ERROR"
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _valid_key(event: Any) -> str | None:
    key = event.get("image_key") if isinstance(event, dict) else None
    if not isinstance(key, str) or not key.startswith(UPLOAD_PREFIX) or len(key) == len(UPLOAD_PREFIX):
        return None
    return key


# --- Entry point ---------------------------------------------------------------------------


def handler(event: Any, context: Any = None) -> dict[str, Any]:
    global _COLD
    cold, _COLD = _COLD, False
    t0 = time.perf_counter()
    if cold:
        log.info("invocation", extra={"cold_start": True, "startup_ms": _STARTUP_MS})
    else:
        log.info("invocation", extra={"cold_start": False})

    stage = "config"
    timings: dict[str, int] = {}
    size: ImageSize | None = None
    try:
        missing = _check_required_env()
        if missing:
            log.error("config_error", extra={"missing_env": missing})
            return _error("CONFIG_ERROR")

        stage = "store"
        ready, timings["ocr_wait"] = _wait_for_warm(context, t0)
        key = _valid_key(event)
        if key is None:
            log.info("image_rejected", extra={"error_code": "IMAGE_UNREADABLE", "cause": "bad_key"})
            return _error("IMAGE_UNREADABLE")
        t = time.perf_counter()
        raw = _read_object(key)
        timings["store"] = _ms(t, time.perf_counter())
        if isinstance(raw, str):
            return _error(raw)
        log.info("s3_read", extra={"image_key": key, "result": "ok"})

        stage = "validate"
        t = time.perf_counter()
        prepared = validate_and_prepare(raw)
        timings["validate"] = _ms(t, time.perf_counter())
        if isinstance(prepared, ImageError):
            log.info("image_rejected", extra={"error_code": prepared.value, "size": len(raw)})
            return _error(prepared.value)
        assert isinstance(prepared, PreparedImage)
        size = ImageSize(prepared.width, prepared.height)

        stage = "ocr"
        if not ready:  # the engine is still loading; answer before the Lambda timeout
            log.warning("ocr_warmup_wait_exceeded", extra={"ocr_wait_ms": timings["ocr_wait"]})
            return _done(_terminal_unreadable(READER_STATUS_OCR_FAILED, size, _finish_timings(timings, t0)), t0, cold)
        t = time.perf_counter()
        lines = ocr.recognize(prepared, timeout_s=config.ocr_timeout_s())
        timings["ocr"] = _ms(t, time.perf_counter())
        if isinstance(lines, OcrError):
            return _done(_terminal_unreadable(READER_STATUS_OCR_FAILED, size, _finish_timings(timings, t0)), t0, cold)
        if not lines:
            return _done(_terminal_unreadable(READER_STATUS_OCR_EMPTY, size, _finish_timings(timings, t0)), t0, cold)

        stage = "extract"
        t = time.perf_counter()
        extracted = extractor.extract(prepared.data, lines)
        timings["extract"] = _ms(t, time.perf_counter())
        if isinstance(extracted, ExtractorError):
            status = (
                READER_STATUS_SCHEMA_INVALID
                if extracted is ExtractorError.SCHEMA_INVALID
                else READER_STATUS_EXTRACTOR_UNAVAILABLE
            )
            return _done(_terminal_unreadable(status, size, _finish_timings(timings, t0), lines), t0, cold)

        stage = "verify"
        t = time.perf_counter()
        fields = verifier.verify_all(extracted, lines)
        timings["verify"] = _ms(t, time.perf_counter())
        result = _build_billreading(fields, lines, size, READER_STATUS_OK, _finish_timings(timings, t0))
        return _done(result, t0, cold)
    except Exception as exc:  # noqa: BLE001 - safety net (5.6); type only, never the message
        log.error("handler_failure", extra={"stage": stage, "error_type": type(exc).__name__})
        try:
            if size is not None:
                status = READER_STATUS_OCR_FAILED if stage == "ocr" else READER_STATUS_EXTRACTOR_UNAVAILABLE
                return _terminal_unreadable(status, size, _finish_timings(timings, t0))
        except Exception:  # noqa: BLE001
            pass
        return _error({"config": "CONFIG_ERROR", "store": "STORAGE_ERROR"}.get(stage, "IMAGE_UNREADABLE"))


def _done(result: dict[str, Any], t0: float, cold: bool) -> dict[str, Any]:
    log.info(
        "bill_read",
        extra={
            "reader_status": result["reader_status"],
            "timings_ms": result["timings_ms"],
            "cold_start": cold,
        },
    )
    return result


# Last statement of the module: ``_warm_ocr`` waits for the thread during init, and the thread uses
# helpers defined above, so every name must exist before it starts.
_warm_ocr()
