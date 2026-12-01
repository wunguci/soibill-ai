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
# Locked on the validation split from real Bill_Reader output (run val-nova2lite-20261128b, 2026-11-28).
LAYOUT_DISTANCE_LIMIT_DEFAULT = 0.1039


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
    """Ngưỡng Layout_Distance đã khóa trên tập kiểm định, mặc định 0,1039.

    `None` khi biến được đặt rỗng (luật bố cục không áp dụng) hoặc không hợp lệ.
    """
    if "LAYOUT_DISTANCE_LIMIT" not in os.environ:
        return LAYOUT_DISTANCE_LIMIT_DEFAULT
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


def fusion_model_path() -> str:
    """Path of the Fusion_Artifact from `FUSION_MODEL_PATH`; empty when unset (rules-only)."""
    return _env("FUSION_MODEL_PATH")


def checks_table() -> str:
    return _env("CHECKS_TABLE")


def allowed_origin() -> str:
    return _env("ALLOWED_ORIGIN")


def allowed_origins() -> tuple[str, ...]:
    """`ALLOWED_ORIGIN` as a comma-separated list of exact origins (no wildcard). Hosting is not
    chosen yet, so more than one origin (local Vite, later the hosted site) may be listed."""
    out = []
    for part in _env("ALLOWED_ORIGIN").split(","):
        part = part.strip().rstrip("/")
        if part and part != "*" and part.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            out.append(part)
    return tuple(dict.fromkeys(out))


def alert_topic_arn() -> str:
    """Optional SNS topic ARN from `ALERT_TOPIC_ARN`; empty when unset."""
    return _env("ALERT_TOPIC_ARN")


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


# --- Orchestrator limits and deadlines (milestone 2, docs/DECISIONS.md) ------------------------
# The 5-second target is not promised. The Orchestrator keeps one request under 25 s in total:
# it never waits past TOTAL_BUDGET_MS for the layers and keeps RESERVE_MS for fusion and the
# write (see orchestrator_logic.compute_deadlines). S3 and DynamoDB calls make at most 2 attempts
# of at most 3 s each (review 29/11), so the reserve is 6 s and the layers end by 18 s.
READER_DEADLINE_MS_DEFAULT = 15_000
PARALLEL_DEADLINE_MS_DEFAULT = 4_000
TOTAL_BUDGET_MS = 24_000
RESERVE_MS = 6_000
CHECK_ID_MAX = 9999

# Caps (decided 28/11). Two separate pools, public and judge; each has a per-session daily cap,
# a pool-wide daily cap and a lifetime cap that never resets. Defaults apply when the variable is
# missing or invalid. Reaching any cap returns 429 before any layer (so before any Bedrock call).
LIMIT_DEFAULTS = {
    "PUBLIC_SESSION_DAILY": 10,
    "PUBLIC_GLOBAL_DAILY": 40,
    "JUDGE_SESSION_DAILY": 60,
    "JUDGE_GLOBAL_DAILY": 200,
    "LIFETIME_CAP_PUBLIC": 500,
    "LIFETIME_CAP_JUDGE": 1500,
    # Presigned POSTs issued per day by POST /uploads (review 29/11), per pool.
    "UPLOADS_PUBLIC_DAILY": 300,
    "UPLOADS_JUDGE_DAILY": 600,
}


def reader_deadline_ms() -> int:
    """Wait for layer 1 in ms (`READER_DEADLINE_MS`, 1,000 to 15,000; default 15,000)."""
    value = _env_int("READER_DEADLINE_MS", READER_DEADLINE_MS_DEFAULT, minimum=1_000)
    return value if value <= READER_DEADLINE_MS_DEFAULT else READER_DEADLINE_MS_DEFAULT


def parallel_deadline_ms() -> int:
    """Wait for layers 2 and 3 in ms (`PARALLEL_DEADLINE_MS`, 500 to 4,000; default 4,000)."""
    value = _env_int("PARALLEL_DEADLINE_MS", PARALLEL_DEADLINE_MS_DEFAULT, minimum=500)
    return value if value <= PARALLEL_DEADLINE_MS_DEFAULT else PARALLEL_DEADLINE_MS_DEFAULT


def judge_code_hashes() -> tuple[str, ...]:
    """SHA-256 hex digests of judge codes from `JUDGE_CODE_SHA256` (comma separated). Only the
    digests are configured; the codes themselves never appear in code, config or logs."""
    raw = _env("JUDGE_CODE_SHA256")
    out = []
    for part in raw.split(","):
        part = part.strip().lower()
        if len(part) == 64 and all(c in "0123456789abcdef" for c in part):
            out.append(part)
    return tuple(out)


def officer_code_hashes() -> tuple[str, ...]:
    """SHA-256 hex digests of officer codes from `OFFICER_CODE_SHA256` (comma separated). Empty: the officer
    console is off. The first digest is also the key that signs officer tokens."""
    out = []
    for part in _env("OFFICER_CODE_SHA256").split(","):
        part = part.strip().lower()
        if len(part) == 64 and all(c in "0123456789abcdef" for c in part):
            out.append(part)
    return tuple(out)


def limit(name: str) -> int:
    """One cap of LIMIT_DEFAULTS from the environment: an integer from 1 to 100,000, otherwise the
    default."""
    default = LIMIT_DEFAULTS[name]
    raw = _env(name)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if 1 <= value <= 100_000 else default


# Required environment variables of the Orchestrator (requirement 16.5).
REQUIRED_ORCHESTRATOR_ENV = (
    "AWS_REGION",
    "UPLOAD_BUCKET",
    "CHECKS_TABLE",
    "LEDGER_TABLE",
    "ALLOWED_ORIGIN",
)

# Rules-only scorer (requirement 7.2). Thresholds locked on the validation split on 2026-11-30 from the
# real Bill_Reader run `val-nova2lite-20261128b` by `scripts/lock-rules-only.py` (record:
# `fusion.rules_only_lock` in `data/metrics/evaluation-results.json`). The weights are the design values and
# were not tuned. On the 112 Group_Genuine val bills 1 (0.9%) reaches `risk` and 5 (4.5%) reach `medium`.
# Forensics is not deployed, so only the `forensics_available=False` entries are used; the `True` entries
# repeat them and were not measured. Re-run the script after the reader, the consistency rules or the
# layout limit change; do not edit these values by hand.
RULES_VIOLATION_WEIGHT = 0.2
RULES_LAYOUT_WEIGHT = 5.0
RULES_ONLY_LOCK_DATE: str | None = "2026-11-30"
# (regime, forensics_available) -> (risk_threshold, medium_threshold)
RULES_ONLY_THRESHOLDS: dict[tuple[str, bool], tuple[float, float]] = {
    ("linked", True): (0.5192, 0.4817),
    ("linked", False): (0.5192, 0.4817),
    ("no_ledger", True): (0.5192, 0.4817),
    ("no_ledger", False): (0.5192, 0.4817),
}
