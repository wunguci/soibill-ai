"""Pure decisions of the Orchestrator (task 9.1, reduced; see docs/CRITICAL_PATH.md).

No I/O, no clock: the time is always passed in. The Orchestrator Lambda
(`aws/lambda/orchestrator.py`) does the AWS calls and delegates every decision here or to
`soibill.fusion`. Not included (out of scope): follow-up input, Monotone_Update, radar clusters,
CSV export. Python 3.11 compatible.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import IntEnum
from typing import Any

from soibill import config
from soibill.bill_reader.models import FIELD_KEYS
from soibill.consistency import result as consistency_result
from soibill.forensics.types import DOMAINS
from soibill.fusion.result import FORBIDDEN_TERMS
from soibill.fusion.types import (
    ERROR_CHECK_NOT_FOUND,
    ERROR_DAILY_CAPACITY,
    ERROR_IMAGE_TOO_LARGE,
    ERROR_IMAGE_UNREADABLE,
    ERROR_INTERNAL_ERROR,
    ERROR_INVALID_REQUEST,
    ERROR_LIFETIME_CAPACITY,
    ERROR_RATE_LIMITED,
    ERROR_SERVICE_UNAVAILABLE,
    ERROR_OFFICER_UNAUTHORIZED,
    ERROR_UNAUTHORIZED,
    ERROR_UNSUPPORTED_FORMAT,
    ERROR_UPLOAD_CAPACITY,
)
from soibill.ledger import result as ledger_result
from soibill.ledger.matcher import COMPARED_FIELDS, normalize_txn_id

VN_TZ = timezone(timedelta(hours=7))
TTL_SECONDS = 604_800
MAX_BODY_BYTES = 16_384
MAX_IMAGE_BYTES = 10_485_760
UPLOAD_PREFIX = "uploads/"
DEFAULT_DOMAIN = "real_phone_screenshot"
PRESIGNED_POST_EXPIRY_S = 300
PRESIGNED_GET_EXPIRY_S = 900
CHECK_ID_MAX = 9999

_IMAGE_KEY = re.compile(r"^uploads/[A-Za-z0-9_-]{22,64}$")
_CHECK_ID = re.compile(r"^chk_(\d{8})_(\d{4})$")


# --- validation order (requirement 1.10) ------------------------------------------------------
class ValidationStep(IntEnum):
    CLIENT_TOKEN = 1
    BODY_SIZE = 2
    REQUEST_FIELDS = 3
    DAILY_LIMIT = 4
    OBJECT_CHECKS = 5
    DAILY_COUNTER = 6


def first_failure(checks: dict[ValidationStep, bool]) -> ValidationStep | None:
    """The lowest-numbered step whose check is False, or None when all given checks pass."""
    failed = [step for step, ok in checks.items() if not ok]
    return min(failed) if failed else None


def valid_client_token(token: Any) -> bool:
    """22 to 128 printable characters without white space (requirement 1.3)."""
    return (
        isinstance(token, str)
        and 22 <= len(token) <= 128
        and all(33 <= ord(c) <= 126 for c in token)
    )


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def valid_image_key(key: Any) -> bool:
    """A key of the form issued by `POST /uploads`: `uploads/` and 22 to 64 URL-safe characters."""
    return isinstance(key, str) and bool(_IMAGE_KEY.match(key))


def valid_seller_id(value: Any) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 64 and value.strip() == value != ""


@dataclass(frozen=True)
class CheckRequest:
    image_key: str
    seller_id: str | None
    domain: str
    judge_code: str | None


def parse_check_body(body: Any) -> CheckRequest | None:
    """Fields of `POST /check` (requirement 1.2, 1.4); None when any field is invalid.
    `judge_code` is optional (8 to 128 characters) and only selects the quota class."""
    if not isinstance(body, dict):
        return None
    allowed = {"image_key", "seller_id", "domain", "judge_code"}
    if set(body) - allowed or not valid_image_key(body.get("image_key")):
        return None
    seller = body.get("seller_id")
    if seller is not None and not valid_seller_id(seller):
        return None
    domain = body.get("domain", DEFAULT_DOMAIN)
    if domain not in DOMAINS:
        return None
    judge = body.get("judge_code")
    if judge is not None and not (isinstance(judge, str) and 8 <= len(judge) <= 128):
        return None
    return CheckRequest(body["image_key"], seller, domain, judge)


@dataclass(frozen=True)
class UploadRequest:
    content_type: str | None
    judge_code: str | None


def parse_upload_body(body: Any) -> UploadRequest | None:
    """`POST /uploads`: optional `content_type` (PNG or JPEG) and optional `judge_code` (8 to 128
    characters, selects the pool of the upload cap). None when the body is invalid."""
    if body is None:
        body = {}
    if not isinstance(body, dict) or set(body) - {"content_type", "judge_code"}:
        return None
    ct = body.get("content_type")
    if ct is not None and ct not in ("image/png", "image/jpeg"):
        return None
    judge = body.get("judge_code")
    if judge is not None and not (isinstance(judge, str) and 8 <= len(judge) <= 128):
        return None
    return UploadRequest(ct, judge)


# --- quota and counters -----------------------------------------------------------------------
# Two separate pools. A wrong or missing judge code is the public pool, with no other signal.
QUOTA_DEFAULT = "public"
QUOTA_JUDGE = "judge"


def is_judge(code: str | None, configured_hashes: tuple[str, ...]) -> bool:
    """True when the SHA-256 of `code` equals one configured digest (hmac.compare_digest)."""
    if not code or not configured_hashes:
        return False
    digest = sha256_hex(code)
    found = False
    for expected in configured_hashes:
        found |= hmac.compare_digest(digest, expected)
    return found


def quota_class(code: str | None, configured_hashes: tuple[str, ...]) -> str:
    return QUOTA_JUDGE if is_judge(code, configured_hashes) else QUOTA_DEFAULT


@dataclass(frozen=True)
class PoolLimits:
    session_daily: int
    global_daily: int
    lifetime: int


def pool_limits(pool: str) -> PoolLimits:
    if pool == QUOTA_JUDGE:
        return PoolLimits(config.limit("JUDGE_SESSION_DAILY"), config.limit("JUDGE_GLOBAL_DAILY"),
                          config.limit("LIFETIME_CAP_JUDGE"))
    return PoolLimits(config.limit("PUBLIC_SESSION_DAILY"), config.limit("PUBLIC_GLOBAL_DAILY"),
                      config.limit("LIFETIME_CAP_PUBLIC"))


@dataclass(frozen=True)
class Counter:
    """One conditional counter: its item key, its cap, the error when full, and whether the
    item expires (lifetime counters never expire and never reset)."""
    key: str
    cap: int
    error: str
    expires: bool


def upload_counter(now: datetime, pool: str) -> Counter:
    """Pool-wide daily cap of presigned uploads (POST /uploads): 300 public, 600 judge by default."""
    name = "UPLOADS_JUDGE_DAILY" if pool == QUOTA_JUDGE else "UPLOADS_PUBLIC_DAILY"
    return Counter(f"uploads#{pool}#{vn_day(now):%Y%m%d}", config.limit(name), ERROR_UPLOAD_CAPACITY, True)


def quota_counters(now: datetime, owner_hash: str, pool: str) -> tuple[Counter, ...]:
    """Counters taken in this order for one `POST /check`: session per day, pool per day,
    pool lifetime."""
    limits = pool_limits(pool)
    day = f"{vn_day(now):%Y%m%d}"
    return (
        Counter(f"quota#{pool}#{day}#{owner_hash}", limits.session_daily, ERROR_RATE_LIMITED, True),
        Counter(f"global#{pool}#{day}", limits.global_daily, ERROR_DAILY_CAPACITY, True),
        Counter(f"lifetime#{pool}", limits.lifetime, ERROR_LIFETIME_CAPACITY, False),
    )


def vn_day(now: datetime) -> date:
    return now.astimezone(VN_TZ).date()


def counter_key(now: datetime) -> str:
    return f"counter#{vn_day(now):%Y%m%d}"


def txn_marker_key(txn_id: str) -> str:
    """Marker of a transaction code that matched the ledger; only a hash is stored."""
    return "txn#" + sha256_hex(normalize_txn_id(txn_id))


def seconds_until_vn_midnight(now: datetime) -> int:
    local = now.astimezone(VN_TZ)
    nxt = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), VN_TZ)
    return max(1, int((nxt - local).total_seconds() + 0.999))


def format_check_id(day: date, counter: int) -> str:
    if not 1 <= counter <= CHECK_ID_MAX:
        raise ValueError("counter must be 1 to 9999")
    return f"chk_{day:%Y%m%d}_{counter:04d}"


def parse_check_id(check_id: Any) -> tuple[date, int] | None:
    if not isinstance(check_id, str):
        return None
    m = _CHECK_ID.match(check_id)
    if not m:
        return None
    try:
        day = datetime.strptime(m.group(1), "%Y%m%d").date()
    except ValueError:
        return None
    counter = int(m.group(2))
    return (day, counter) if 1 <= counter <= CHECK_ID_MAX else None


def is_expired(expires_at: int, now_s: int) -> bool:
    return expires_at <= now_s


def is_queued(verdict: str, flags: list[str] | frozenset[str]) -> bool:
    """Requirement 12.2."""
    if verdict in ("NOT_FOUND", "TAMPERED_SUSPECTED"):
        return True
    return bool({"IMAGE_SIGNALS_DISAGREE", "CONSISTENCY_VIOLATIONS_PRESENT"} & set(flags))


def iso_vn(epoch_s: int) -> str:
    return datetime.fromtimestamp(epoch_s, VN_TZ).isoformat(timespec="seconds")


# --- deadlines --------------------------------------------------------------------------------
MIN_READER_WAIT_MS = 1_000
MIN_PARALLEL_WAIT_MS = 300


@dataclass(frozen=True)
class Deadlines:
    reader_ms: int
    parallel_ms: int


def reader_wait_ms(elapsed_ms: int, *, reader_ms: int, parallel_ms: int,
                   total_ms: int = config.TOTAL_BUDGET_MS, reserve_ms: int = config.RESERVE_MS) -> int:
    """Wait for layer 1: the configured value, cut so that layers 2 and 3 and the reserve for fusion
    and the write still fit in `total_ms`. Below MIN_READER_WAIT_MS the reader is not called."""
    return max(0, min(reader_ms, total_ms - reserve_ms - parallel_ms - elapsed_ms))


def parallel_wait_ms(elapsed_ms: int, *, parallel_ms: int,
                     total_ms: int = config.TOTAL_BUDGET_MS, reserve_ms: int = config.RESERVE_MS) -> int:
    """Wait for layers 2 and 3, cut to the time left before the reserve."""
    return max(0, min(parallel_ms, total_ms - reserve_ms - elapsed_ms))


def compute_deadlines(*, reader_ms: int, parallel_ms: int, elapsed_ms: int = 0) -> Deadlines:
    """Deadlines at `elapsed_ms` after the request arrived (no Explainer, no 5-second promise)."""
    return Deadlines(
        reader_ms=reader_wait_ms(elapsed_ms, reader_ms=reader_ms, parallel_ms=parallel_ms),
        parallel_ms=min(parallel_ms, parallel_wait_ms(elapsed_ms, parallel_ms=parallel_ms)),
    )


# --- Synthetic_Result builders (requirement 2.3 to 2.6) ---------------------------------------
def synthetic_reader(width: int = 1, height: int = 1) -> dict:
    """All nine fields UNREADABLE, `reader_status` = EXTRACTOR_UNAVAILABLE."""
    return {
        "fields": {
            k: {"value": None, "line_id": None, "bbox": None, "status": "UNREADABLE"}
            for k in FIELD_KEYS
        },
        "ocr_lines": [],
        "image_size": {"width": max(1, width), "height": max(1, height)},
        "reader_status": "EXTRACTOR_UNAVAILABLE",
        "timings_ms": {"ocr": 0, "extract": 0, "verify": 0, "total": 0},
    }


def synthetic_ledger() -> dict:
    return ledger_result.build_unavailable_result()


NO_SELLER_DETAIL = "No seller was given, so the ledger was not consulted."


def no_seller_ledger() -> dict:
    """`no_ledger` / `NONE` with every comparison `not_compared` (requirement 1.6)."""
    out = {
        "ledger": {
            "status": "no_ledger",
            "reason": "NONE",
            "txn_id": None,
            "matched_on": [],
            "mismatched_fields": [],
            "candidates_count": 0,
            "detail": NO_SELLER_DETAIL,
        },
        "fields": [
            {
                "name": n, "value": None, "line_id": None, "bbox": None,
                "ledger_value": None, "ledger_check": "not_compared",
            }
            for n in COMPARED_FIELDS
        ],
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }
    return ledger_result.validate_reconcile_result(out)


def synthetic_consistency() -> dict:
    return consistency_result.build_internal_error_result()


# --- layer output validation (requirement 2.8) ------------------------------------------------
_READER_KEYS = ("fields", "ocr_lines", "image_size", "reader_status", "timings_ms")
_READER_STATUSES = ("OK", "OCR_EMPTY", "OCR_FAILED", "SCHEMA_INVALID", "EXTRACTOR_UNAVAILABLE")


def valid_reader_output(out: Any) -> bool:
    if not isinstance(out, dict) or any(k not in out for k in _READER_KEYS):
        return False
    if out["reader_status"] not in _READER_STATUSES:
        return False
    fields = out["fields"]
    if not isinstance(fields, dict) or set(fields) != set(FIELD_KEYS):
        return False
    for f in fields.values():
        if not isinstance(f, dict) or f.get("status") not in ("READ", "UNREADABLE"):
            return False
    size = out["image_size"]
    return isinstance(size, dict) and isinstance(size.get("width"), int) and isinstance(size.get("height"), int)


def valid_ledger_output(out: Any) -> bool:
    try:
        ledger_result.validate_reconcile_result(out)
    except (ValueError, TypeError, KeyError):
        return False
    return True


def valid_consistency_output(out: Any) -> bool:
    try:
        consistency_result.validate_consistency_result(out)
    except (ValueError, TypeError, KeyError):
        return False
    return True


# --- error bodies (requirement 1.8, Vietnamese text per DECISIONS.md) ------------------------
ERROR_MESSAGES_VI = {
    ERROR_UNAUTHORIZED: "Phiên làm việc không hợp lệ. Hãy tải lại trang rồi thử lại.",
    ERROR_OFFICER_UNAUTHORIZED: "Tên đăng nhập hoặc mật khẩu không đúng, hoặc phiên đã hết hạn. Hãy đăng nhập lại.",
    ERROR_INVALID_REQUEST: "Yêu cầu chưa đúng. Hãy chọn lại ảnh bill rồi thử lại.",
    ERROR_UNSUPPORTED_FORMAT: "Chỉ nhận ảnh PNG hoặc JPG. Hãy chọn ảnh khác.",
    ERROR_IMAGE_TOO_LARGE: "Ảnh lớn hơn 10 MB. Hãy chọn ảnh nhỏ hơn.",
    ERROR_IMAGE_UNREADABLE: "Không mở được ảnh này. Hãy chụp lại hoặc chọn ảnh khác.",
    ERROR_RATE_LIMITED: "Bạn đã dùng hết lượt soi bill hôm nay. Mời bạn quay lại sau 0 giờ.",
    ERROR_DAILY_CAPACITY: "Hôm nay hệ thống đã nhận đủ lượt soi bill. Mời bạn quay lại sau 0 giờ.",
    ERROR_LIFETIME_CAPACITY: "Bản dùng thử đã hết lượt soi bill. Cảm ơn bạn đã dùng thử SoiBill.",
    ERROR_UPLOAD_CAPACITY: "Hôm nay hệ thống đã nhận đủ lượt tải ảnh lên. Mời bạn quay lại sau 0 giờ.",
    ERROR_CHECK_NOT_FOUND: "Không tìm thấy lượt soi này. Có thể lượt soi đã hết hạn hoặc đã bị xóa.",
    ERROR_SERVICE_UNAVAILABLE: "Hệ thống đang tạm dừng. Hãy thử lại sau ít phút.",
    ERROR_INTERNAL_ERROR: "Có lỗi khi xử lý. Hãy thử lại sau ít phút.",
}
_BANNED_IN_MESSAGES = ("RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED")


def message_ok(message: str) -> bool:
    """1 to 160 characters, no verdict word, no forbidden term."""
    if not isinstance(message, str) or not 1 <= len(message) <= 160:
        return False
    if any(w.lower() in message.lower() for w in _BANNED_IN_MESSAGES):
        return False
    text = unicodedata.normalize("NFC", message).lower()
    return not any(unicodedata.normalize("NFC", t).lower() in text for t in FORBIDDEN_TERMS)


def error_body(code: str) -> dict:
    message = ERROR_MESSAGES_VI[code]
    if not message_ok(message):  # guards the fixed table itself
        raise ValueError("error message breaks the wording rules")
    return {"error_code": code, "message": message}


STATUS_BY_ERROR = {
    ERROR_UNAUTHORIZED: 401,
    ERROR_OFFICER_UNAUTHORIZED: 401,
    ERROR_UNSUPPORTED_FORMAT: 415,
    ERROR_IMAGE_TOO_LARGE: 413,
    ERROR_IMAGE_UNREADABLE: 422,
    ERROR_RATE_LIMITED: 429,
    ERROR_DAILY_CAPACITY: 429,
    ERROR_LIFETIME_CAPACITY: 429,
    ERROR_UPLOAD_CAPACITY: 429,
    ERROR_CHECK_NOT_FOUND: 404,
    ERROR_SERVICE_UNAVAILABLE: 503,
    ERROR_INTERNAL_ERROR: 500,
}


# --- demo bills (docs/DECISIONS.md, 28/11) ----------------------------------------------------
# SHA-256 of the four demo images in frontend/public/demo/ (a test recomputes them from the files).
# The server decides from the uploaded bytes; no client flag is trusted.
DEMO_IMAGE_SHA256 = frozenset({
    "70642f6bc1d93d5fa4cdd7a2d0753c5e37e69a623575fb7f6864f2dc58002731",  # scenario1_received.png
    "f145cd2e389044838372e460cd5982cc5070d0fb3bac8f89bf49e4801749dd4e",  # scenario2_template_not_in_ledger.png
    "acada8a74b6b681c7990472af7d50133b2dde3d07f423cc4221932afa1c83b6e",  # scenario3_amount_raised.png
    "850cef6ad16baaa9a5bde17c5f3a92038960c600c0e18ce7f6d06056ee26f9e8",  # scenario4_injection.png (scripts/make-demo-injection.py)
    "1ba017107f526ddc4390aabd1ac5a97d5a52a8e73b54f024634116114400d700",  # scenario6_txn_format.jpg (val vn_01465)
    "5f565d12ef34b625f5824d3e54788e7e992aff8381a5dfd16fe3943087da3e43",  # scenario7_sen_amount_mismatch.jpg (val vn_01622)
    "870d7555f49c5aa52999698800079ad91848097b60eb3697ec7dfa89467b91df",  # scenario8_sen_received.jpg (val vn_00415)
    # scenario5_forensics_hit.jpg (val vn_01125) is NOT listed: it runs for real every time, so the on-demand
    # forensics route and the officer queue can be shown with it.
})


def image_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_demo_image(sha: str) -> bool:
    return sha in DEMO_IMAGE_SHA256


def demo_cache_key(sha: str, seller_hash: str | None, domain: str) -> str | None:
    """Cache item of one demo image for one seller and domain; None for any other image, so a
    non-demo upload can never read or write the cache."""
    if not is_demo_image(sha):
        return None
    return f"demo#{sha}#{seller_hash or '-'}#{domain}"


_CACHE_LAYER_OK = ("OK", "SKIPPED_NO_SELLER")


def cacheable(result: dict) -> bool:
    """Only a clean run is cached: layers 1 to 3 answered, no safe default, stored normally."""
    layers = result["pipeline"]["fusion"]["layer_status"]
    if any(layers[name] not in _CACHE_LAYER_OK for name in ("reader", "ledger", "consistency")):
        return False
    return not {"FUSION_ERROR", "NOT_STORED"} & set(result["flags"])


def cached_copy(result: dict) -> dict:
    """The stored demo result as served again: `cached` = true, no presigned URL."""
    import json

    out = json.loads(json.dumps(result))
    out["cached"] = True
    out["forensics"]["image_url"] = None
    out["forensics"]["heatmap_url"] = None
    return out


# --- Checks_Table item (requirement 12.1, 12.7) -----------------------------------------------
def check_item(result: dict, *, image_key: str, owner_hash: str, seller_hash: str | None,
               created_s: int) -> dict:
    """Plain item: the CheckResult without presigned URLs is stored as one JSON string, so floats
    and nested lists need no DynamoDB type conversion. No token, Seller_Id or OCR text."""
    import json

    stored = json.loads(json.dumps(result))
    stored["forensics"]["heatmap_url"] = None
    stored["forensics"]["image_url"] = None
    queued = is_queued(result["verdict"], result["flags"])
    item = {
        "check_id": result["check_id"],
        "result_json": json.dumps(stored, ensure_ascii=False, allow_nan=False),
        "image_key": image_key,
        "owner_hash": owner_hash,
        "created_at": created_s,
        "expires_at": created_s + TTL_SECONDS,
        "queued": queued,
    }
    if seller_hash is not None:
        item["seller_hash"] = seller_hash
    if queued:
        item["queue_bucket"] = "Q"
        item["queue_time"] = created_s
    return item
