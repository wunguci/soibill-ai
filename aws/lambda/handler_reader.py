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
import re
import sys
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
_LONG_DIGITS = re.compile(r"\d{8,}")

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


def _warm_ocr() -> None:
    """Load the OCR model during Lambda init (3.7). Skipped outside Lambda; never raises."""
    if not os.environ.get("AWS_LAMBDA_FUNCTION_NAME") or os.environ.get("SOIBILL_WARM_OCR") == "0":
        return
    try:
        ocr.warm_up()
    except Exception as exc:  # noqa: BLE001 - lazy load on first request instead
        detail = str(exc)[:200] if isinstance(exc, OSError) else None  # a path, never OCR text
        log.warning("ocr_warmup_failed", extra={"error_type": type(exc).__name__, "error_detail": detail})


_warm_ocr()
_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)


# --- Helpers -------------------------------------------------------------------------------


def _check_required_env() -> list[str]:
    """Names of required variables that are missing or empty (never their values)."""
    return [name for name in config.REQUIRED_READER_ENV if not os.environ.get(name, "").strip()]


def _error(code: str) -> dict[str, str]:
    return {"error_code": code, "message": _MESSAGES.get(code, "Không xử lý được yêu cầu.")}


def _ms(start: float, end: float) -> int:
    return max(0, int((end - start) * 1000))


def _mask_long_digits(text: str) -> str:
    """Keep the last 4 digits of any run of 8+ digits so no full account number leaves (8.7)."""
    return _LONG_DIGITS.sub(lambda m: "*" * (len(m.group()) - 4) + m.group()[-4:], text)


def _safe_lines(lines: list[OcrLine]) -> list[OcrLine]:
    return [
        OcrLine(l.line_id, _mask_long_digits(l.text), l.bbox, l.confidence) for l in lines
    ]


def _finish_timings(timings: dict[str, int], t0: float) -> dict[str, int]:
    out = {k: max(0, int(timings.get(k, 0))) for k in ("validate", "store", "ocr", "extract", "verify")}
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
