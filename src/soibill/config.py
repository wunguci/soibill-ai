"""Config: env vars, seed, paths.

Giá trị được đọc từ biến môi trường mỗi lần gọi (không lưu cache) để test và
Lambda có thể đổi môi trường. Khóa theo `.env.example`; không có bí mật trong mã.
"""

from __future__ import annotations

import os

EXTRACTOR_MAX_RETRIES_DEFAULT = 1
EXTRACTOR_MAX_RETRIES_MIN = 0
EXTRACTOR_MAX_RETRIES_MAX = 1

# Hằng nội bộ (không phải biến môi trường), xem design.md mục Configuration.
EXTRACTOR_MAX_RETRIES = EXTRACTOR_MAX_RETRIES_DEFAULT


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip()


def aws_region() -> str:
    return _env("AWS_REGION")


def bedrock_reader_model_id() -> str:
    return _env("BEDROCK_READER_MODEL_ID")


def upload_bucket() -> str:
    return _env("UPLOAD_BUCKET")


def global_seed() -> int | None:
    """`GLOBAL_SEED` dạng số nguyên; `None` khi thiếu hoặc không hợp lệ."""
    raw = _env("GLOBAL_SEED")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def resolve_max_retries(value: object = EXTRACTOR_MAX_RETRIES) -> int:
    """Số lần thử lại của Extractor: chỉ nhận số nguyên 0..1, ngoài khoảng về 1."""
    if isinstance(value, bool) or not isinstance(value, int):
        return EXTRACTOR_MAX_RETRIES_DEFAULT
    if EXTRACTOR_MAX_RETRIES_MIN <= value <= EXTRACTOR_MAX_RETRIES_MAX:
        return value
    return EXTRACTOR_MAX_RETRIES_DEFAULT


def extractor_max_retries() -> int:
    return resolve_max_retries(EXTRACTOR_MAX_RETRIES)


LEDGER_FUZZY_WINDOW_S_DEFAULT = 1800
LEDGER_TXN_TIME_TOLERANCE_S_DEFAULT = 300


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def ledger_table() -> str:
    return _env("LEDGER_TABLE")


def ledger_fuzzy_window_s() -> int:
    """Cửa sổ thời gian của Fuzzy_Lookup (giây), mặc định 1800."""
    return _env_int("LEDGER_FUZZY_WINDOW_S", LEDGER_FUZZY_WINDOW_S_DEFAULT)


def ledger_txn_time_tolerance_s() -> int:
    """Dung sai so sánh `datetime` (giây), mặc định 300."""
    return _env_int("LEDGER_TXN_TIME_TOLERANCE_S", LEDGER_TXN_TIME_TOLERANCE_S_DEFAULT)


def layout_distance_limit() -> float | None:
    """Ngưỡng Layout_Distance đã khóa trên tập kiểm định; `None` khi chưa đặt hoặc không hợp lệ."""
    raw = _env("LAYOUT_DISTANCE_LIMIT")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if value != value or not 0.0 <= value <= 1.0:
        return None
    return value


# Biến môi trường bắt buộc cho Reader_Handler (yêu cầu 10.10).
REQUIRED_READER_ENV = (
    "AWS_REGION",
    "BEDROCK_READER_MODEL_ID",
    "UPLOAD_BUCKET",
    "GLOBAL_SEED",
)

# Biến môi trường bắt buộc cho Ledger_Handler (yêu cầu 2.4).
REQUIRED_LEDGER_ENV = (
    "LEDGER_TABLE",
    "AWS_REGION",
)


# --- Bedrock timeout (bill-reader 11.2) -----------------------------------------------------
BEDROCK_TIMEOUT_DEFAULT_S = 3


def bedrock_timeout_s() -> int:
    """Bedrock connect/read timeout in whole seconds from `BEDROCK_TIMEOUT_S` (1 to 12); 3 when unset or invalid."""
    raw = _env("BEDROCK_TIMEOUT_S")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return BEDROCK_TIMEOUT_DEFAULT_S
    return value if 1 <= value <= 12 else BEDROCK_TIMEOUT_DEFAULT_S


# --- OCR (bill-reader 3.8) ------------------------------------------------------------------
OCR_TIMEOUT_DEFAULT_S = 3.0


def ocr_timeout_s() -> float:
    """OCR budget per image in seconds from `OCR_TIMEOUT_S` (1 to 12); 3.0 when unset or invalid.

    The spec value is 3 s. The deployed template may raise it while the real Lambda OCR time is
    measured, because the 2-vCPU Lambda is slower than the development machine.
    """
    raw = _env("OCR_TIMEOUT_S")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return OCR_TIMEOUT_DEFAULT_S
    return value if 1.0 <= value <= 12.0 else OCR_TIMEOUT_DEFAULT_S


# --- Forensics (forensics-service 14.3) -----------------------------------------------------
def forensics_model_path() -> str:
    """Path of the ONNX model from `FORENSICS_MODEL_PATH`; empty when unset."""
    return _env("FORENSICS_MODEL_PATH")


# Required environment variables for the Forensics_Handler.
REQUIRED_FORENSICS_ENV = (
    "AWS_REGION",
    "UPLOAD_BUCKET",
    "FORENSICS_MODEL_PATH",
    "GLOBAL_SEED",
)


# --- Fusion and Orchestrator (fusion-and-ui 16.3, 7.2) ---------------------------------------
# BEDROCK_EXPLAIN_MODEL_ID is not read: the Nova Explainer is out of scope, explanations are
# fixed templates. The key stays in `.env.example`.
DAILY_CHECK_LIMIT_DEFAULT = 200


def fusion_model_path() -> str:
    """Path of the Fusion_Artifact from `FUSION_MODEL_PATH`; empty when unset (rules-only)."""
    return _env("FUSION_MODEL_PATH")


def checks_table() -> str:
    return _env("CHECKS_TABLE")


def allowed_origin() -> str:
    return _env("ALLOWED_ORIGIN")


def alert_topic_arn() -> str:
    """Optional SNS topic ARN from `ALERT_TOPIC_ARN`; empty when unset."""
    return _env("ALERT_TOPIC_ARN")


def daily_check_limit() -> int:
    """`DAILY_CHECK_LIMIT` as an integer from 1 to 100,000; 200 when missing or invalid."""
    raw = _env("DAILY_CHECK_LIMIT")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DAILY_CHECK_LIMIT_DEFAULT
    return value if 1 <= value <= 100_000 else DAILY_CHECK_LIMIT_DEFAULT


def demo_mode() -> bool:
    """True only when `DEMO_MODE` is exactly `true` (case-insensitive); anything else is false."""
    return _env("DEMO_MODE").lower() == "true"


def reader_function() -> str:
    return _env("READER_FUNCTION")


def ledger_function() -> str:
    return _env("LEDGER_FUNCTION")


def consistency_function() -> str:
    return _env("CONSISTENCY_FUNCTION")


def forensics_function() -> str:
    return _env("FORENSICS_FUNCTION")


def fusion_function() -> str:
    return _env("FUSION_FUNCTION")


def followup_function() -> str:
    return _env("FOLLOWUP_FUNCTION")


# Required environment variables of the Orchestrator (requirement 16.5).
REQUIRED_ORCHESTRATOR_ENV = (
    "AWS_REGION",
    "UPLOAD_BUCKET",
    "CHECKS_TABLE",
    "LEDGER_TABLE",
    "ALLOWED_ORIGIN",
)

# Rules-only scorer (requirement 7.2). CHUA HIEU CHINH TREN VAL (not calibrated on val):
# these values are placeholders, not locked on the validation split, and must not be tuned to
# fit a demo. `RULES_ONLY_LOCK_DATE` stays None until they are locked (<= 1% false alarms for
# `risk`, <= 5% for `medium`); do not treat them as measured results.
RULES_VIOLATION_WEIGHT = 0.2
RULES_LAYOUT_WEIGHT = 5.0
RULES_ONLY_LOCK_DATE: str | None = None
# (regime, forensics_available) -> (risk_threshold, medium_threshold)
RULES_ONLY_THRESHOLDS: dict[tuple[str, bool], tuple[float, float]] = {
    ("linked", True): (0.5, 0.3),
    ("linked", False): (0.5, 0.3),
    ("no_ledger", True): (0.5, 0.3),
    ("no_ledger", False): (0.5, 0.3),
}
