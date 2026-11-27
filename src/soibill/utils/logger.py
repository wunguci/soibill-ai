"""Logger with account number and name masking.

Shared by every SoiBill layer. Call sites pass structured fields through
``extra``; the handler writes one JSON object per line (CloudWatch friendly)::

    log = get_logger(__name__)
    log.info("bill_read", extra={"receiver_name": name, "timings_ms": {...}})

Values stored under a sensitive key are masked before the line is written.
Image bytes, raw OCR ``text`` and raw model responses are always redacted.
Never put accusatory wording ("fake bill", "scam", "fraud") in log messages.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from typing import Any

__all__ = [
    "mask_account_number",
    "mask_person_name",
    "MaskingFilter",
    "JsonFormatter",
    "get_logger",
]

MASK_CHAR = "*"
REDACTED = "[redacted]"

# Keys whose values are account numbers (digits are masked, last 4 kept).
ACCOUNT_KEYS = frozenset(
    {
        "account",
        "account_number",
        "account_no",
        "sender_account",
        "receiver_account",
        "receiver_account_last4",
        "sender_account_last4",
        "ledger_account",
    }
)
# Keys whose values are person names.
NAME_KEYS = frozenset({"sender_name", "receiver_name", "ledger_name", "person_name"})
# Keys that must never reach the log, whatever the value.
FORBIDDEN_KEYS = frozenset(
    {
        "image",
        "image_bytes",
        "image_data",
        "prepared_image",
        "text",
        "ocr_text",
        "raw_text",
        "raw_response",
        "response_body",
        "haiku_response",
        "raw_haiku_response",
        "nova_response",
        "raw_nova_response",
        "llm_response",
    }
)

_DIGIT = re.compile(r"\d")
_STANDARD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()
) | {"message", "asctime", "taskName"}
_DONE_FLAG = "_soibill_masked"


def mask_account_number(digits: str | None) -> str:
    """Keep the last 4 digits, replace every other digit by ``*``.

    Length is preserved. With 4 digits or fewer every digit becomes ``*``.
    Non-digit characters are left alone, so the function also works on free
    text with an embedded account number: no run of 5 or more digits survives.
    Empty or missing input gives ``""``.
    """
    if digits is None:
        return ""
    s = digits if isinstance(digits, str) else str(digits)
    positions = [m.start() for m in _DIGIT.finditer(s)]
    if not positions:
        return s
    masked_positions = set(positions if len(positions) <= 4 else positions[:-4])
    return "".join(MASK_CHAR if i in masked_positions else c for i, c in enumerate(s))


def mask_person_name(name: str | None) -> str:
    """First character of each word plus exactly three ``*``, single spaces.

    Diacritics on the first character are kept. Empty or missing input gives ``""``.
    """
    if not name:
        return ""
    s = name if isinstance(name, str) else str(name)
    return " ".join(w[0] + MASK_CHAR * 3 for w in s.split())


def _mask_value(key: str, value: Any) -> Any:
    k = key.lower()
    if k in FORBIDDEN_KEYS:
        return REDACTED
    if isinstance(value, (bytes, bytearray, memoryview)):
        return REDACTED
    if k in ACCOUNT_KEYS:
        return mask_account_number(value if isinstance(value, str) else (None if value is None else str(value)))
    if k in NAME_KEYS:
        return mask_person_name(value if isinstance(value, str) else (None if value is None else str(value)))
    if isinstance(value, dict):
        return {str(sk): _mask_value(str(sk), sv) for sk, sv in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_value(key, v) for v in value]
    return value


class MaskingFilter(logging.Filter):
    """Mask sensitive structured fields on a record, once."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.__dict__.get(_DONE_FLAG):
            return True
        for key in list(record.__dict__):
            if key in _STANDARD_ATTRS or key == _DONE_FLAG:
                continue
            record.__dict__[key] = _mask_value(key, record.__dict__[key])
        record.__dict__[_DONE_FLAG] = True
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: level, logger, message, plus extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key == _DONE_FLAG:
                continue
            payload[key] = value
        if record.exc_info:
            # Exception type only: messages can echo raw model or OCR content.
            payload["error_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, ensure_ascii=False, default=str)


def get_logger(name: str) -> logging.Logger:
    """Return a logger that masks sensitive fields and emits JSON lines.

    Safe to call repeatedly with the same name (no duplicate handlers).
    """
    logger = logging.getLogger(name)
    if not any(isinstance(f, MaskingFilter) for f in logger.filters):
        logger.addFilter(MaskingFilter())
    if not any(getattr(h, "_soibill", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler._soibill = True  # type: ignore[attr-defined]
        handler.addFilter(MaskingFilter())  # covers records from child loggers
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    return logger
