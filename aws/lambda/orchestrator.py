"""Lambda: orchestrator (HTTP API of SoiBill), tasks 11.1 and 11.2 (reduced).

Routes (API Gateway HTTP API, payload format 2.0):
    POST /uploads        presigned POST for one image under uploads/<random>
    POST /check          layer 1, then layers 2 and 3 in parallel, then fusion; returns CheckResult
    GET /check/{id}      the stored CheckResult of the same browser, fresh image URL
    DELETE /check/{id}   delete the image and the stored check
    POST /officer/login          username and password -> signed token (OFFICER_ACCOUNTS; off when not set)
    GET /officer/queue           the flagged checks (queue index), newest first, as short summaries
    GET /officer/checks/{id}     one stored check with image and heat map URLs
    POST /officer/checks/{id}/decision   record the officer decision (confirmed | rejected) with who and when
    POST /check/{id}/forensics   image forensics on request (01/12): fans the tiles of the stored image out
                         over several forensics Lambda invocations, merges them, stores the score and, above
                         the locked threshold, a heat map. The verdict is NOT changed.

Inside POST /check, forensics (layer 4) is not run: `layer_status.forensics` is SKIPPED_NOT_DEPLOYED, or
SKIPPED_CONFIRMED_MATCH under a Confirmed_Match, and `forensics_state` is SKIPPED. No
Forensics_Followup is started. Fusion runs in-process through `handler_fusion.run`.

Every decision is in `soibill.fusion.orchestrator_logic` and `soibill.fusion`; this module only
calls AWS. Counters use conditional `UpdateItem` (never read-then-write). The 5-second target is
not promised; `timings_ms` records each layer. Never raises out of `handler`. Logs hold no
Client_Token, Seller_Id, judge code, OCR text or image content.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_T_IMPORT = time.perf_counter()
_HERE = Path(__file__).resolve().parent
try:  # the container image sets PYTHONPATH; this fallback serves a source checkout
    import soibill  # noqa: F401
except ImportError:  # pragma: no cover
    _src = _HERE.parents[1] / "src"
    if _src.is_dir():
        sys.path.insert(0, str(_src))
if str(_HERE) not in sys.path:  # sibling Lambda modules (handler_fusion)
    sys.path.append(str(_HERE))

import handler_fusion  # noqa: E402
from soibill import config  # noqa: E402
from soibill.forensics import result as forensics_result  # noqa: E402
from soibill.fusion import officer  # noqa: E402
from soibill.fusion import orchestrator_logic as ol  # noqa: E402
from soibill.fusion.result import build_safe_default_check_result, build_timings, validate_check_result  # noqa: E402
from soibill.fusion.rules import bill_has_txn_id, confirmed_match  # noqa: E402
from soibill.fusion.types import (  # noqa: E402
    ERROR_CHECK_NOT_FOUND,
    ERROR_DAILY_CAPACITY,
    ERROR_IMAGE_TOO_LARGE,
    ERROR_INTERNAL_ERROR,
    ERROR_INVALID_REQUEST,
    ERROR_OFFICER_UNAUTHORIZED,
    ERROR_RATE_LIMITED,
    ERROR_SERVICE_UNAVAILABLE,
    ERROR_UNAUTHORIZED,
    ERROR_UPLOAD_CAPACITY,
    FLAG_NOT_STORED,
    LAYER_ERROR,
    LAYER_OK,
    LAYER_SKIPPED_CONFIRMED_MATCH,
    LAYER_SKIPPED_NO_SELLER,
    LAYER_SKIPPED_NOT_DEPLOYED,
    LAYER_TIMEOUT,
    EvidenceSet,
    LayerStatus,
)
from soibill.utils.image_utils import ImageError, validate_and_prepare  # noqa: E402
from soibill.utils.logger import get_logger  # noqa: E402

log = get_logger("soibill.orchestrator")
_STARTUP_MS = int((time.perf_counter() - _T_IMPORT) * 1000)
_COLD = True
_EXECUTOR = ThreadPoolExecutor(max_workers=8)
_CLIENTS: dict[str, Any] = {}
REQUIRED_CHECK_ENV = ("READER_FUNCTION", "LEDGER_FUNCTION", "CONSISTENCY_FUNCTION")
COUNTER_TTL_S = 8 * 86_400
FORENSICS_PARTS = 5          # invocations per image (about 2 tiles each); more when a bill has many tiles
FORENSICS_DEADLINE_S = 20.0  # the Lambda timeout is 25 s; leave room to merge, draw and store
FORENSICS_MAX_TILES_PER_CALL = 8


# --- clients ----------------------------------------------------------------------------------
def set_clients(**clients: Any) -> None:
    """Inject s3, dynamodb and lambda_ clients (tests); None resets to lazily created clients."""
    for name, client in clients.items():
        if client is None:
            _CLIENTS.pop(name, None)
        else:
            _CLIENTS[name] = client


def _client(name: str) -> Any:
    if name not in _CLIENTS:
        import boto3  # noqa: PLC0415 - not needed by the pure code or the tests
        from botocore.config import Config  # noqa: PLC0415

        if name == "lambda_":
            read_s = config.reader_deadline_ms() / 1000 + 2
            cfg = Config(connect_timeout=1, read_timeout=read_s, retries={"total_max_attempts": 1})
        elif name == "lambda_forensics":  # a cold container needs about 10 s (docs/PLAN_FINISH.md, G1)
            cfg = Config(connect_timeout=2, read_timeout=FORENSICS_DEADLINE_S + 3, retries={"total_max_attempts": 1})
        else:  # S3 and DynamoDB: 2 attempts of at most 3 s each (config.RESERVE_MS covers them)
            cfg = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 2})
        service = "lambda" if name in ("lambda_", "lambda_forensics") else name
        _CLIENTS[name] = boto3.client(service, region_name=config.aws_region(), config=cfg)
    return _CLIENTS[name]


def _aws_code(exc: BaseException) -> str | None:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error") or {}).get("Code")
    return None


# --- small helpers ----------------------------------------------------------------------------
def _log(level: str, message: str, **extra: Any) -> None:
    try:
        getattr(log, level)(message, extra=extra)
    except Exception:  # noqa: BLE001 - logging must not break the response
        pass


def _ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _response(status: int, body: Any = None, headers: dict | None = None) -> dict:
    out = {"statusCode": status, "headers": {"Content-Type": "application/json", **(headers or {})}}
    if body is not None:
        out["body"] = json.dumps(body, ensure_ascii=False, allow_nan=False)
    return out


def _error(code: str, *, status: int | None = None, headers: dict | None = None) -> dict:
    return _response(status or ol.STATUS_BY_ERROR.get(code, 400), ol.error_body(code), headers)


def _headers(event: dict) -> dict:
    raw = event.get("headers") or {}
    return {str(k).lower(): v for k, v in raw.items()} if isinstance(raw, dict) else {}


def _raw_body(event: dict) -> bytes:
    body = event.get("body")
    if body is None:
        return b""
    if event.get("isBase64Encoded"):
        try:
            return base64.b64decode(body)
        except (ValueError, TypeError):
            return b"\x00" * (ol.MAX_BODY_BYTES + 1)  # undecodable: treated as invalid below
    return body.encode("utf-8") if isinstance(body, str) else b""


def _json_body(raw: bytes) -> tuple[bool, Any]:
    if not raw:
        return True, None
    try:
        return True, json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False, None


def _token(event: dict) -> str | None:
    token = _headers(event).get("x-client-token")
    return token if ol.valid_client_token(token) else None


def _missing_env(names: tuple[str, ...]) -> list[str]:
    return [n for n in names if not os.environ.get(n, "").strip()]


def _av(value: Any) -> dict:
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, int):
        return {"N": str(value)}
    return {"S": str(value)}


# --- routing ----------------------------------------------------------------------------------
def handler(event: Any, context: Any = None) -> dict:
    global _COLD
    cold, _COLD = _COLD, False
    try:
        if cold:
            _log("info", "invocation", cold_start=True, startup_ms=_STARTUP_MS)
        if not isinstance(event, dict):
            return _error(ERROR_INVALID_REQUEST)
        missing = _missing_env(config.REQUIRED_ORCHESTRATOR_ENV)
        if missing:
            _log("error", "missing_env", names=missing)
            return _error(ERROR_SERVICE_UNAVAILABLE)
        route = event.get("routeKey") or ""
        check_id = (event.get("pathParameters") or {}).get("id")
        if route == "POST /uploads":
            return post_uploads(event)
        if route == "POST /check":
            return post_check(event)
        if route == "GET /check/{id}":
            return get_check(event, check_id)
        if route == "DELETE /check/{id}":
            return delete_check(event, check_id)
        if route == "POST /check/{id}/forensics":
            return post_forensics(event, check_id)
        if route == "POST /officer/login":
            return officer_login(event)
        if route == "GET /officer/queue":
            return officer_queue(event)
        if route == "GET /officer/checks/{id}":
            return officer_check(event, check_id)
        if route == "POST /officer/checks/{id}/decision":
            return officer_decision(event, check_id)
        return _error(ERROR_INVALID_REQUEST)
    except Exception as exc:  # noqa: BLE001 - never raise out of the handler (2.10, 15.7)
        _log("error", "handler_failure", error_type=type(exc).__name__)
        return _error(ERROR_INTERNAL_ERROR)


# --- POST /uploads ----------------------------------------------------------------------------
def post_uploads(event: dict) -> dict:
    if _token(event) is None:
        return _error(ERROR_UNAUTHORIZED)
    raw = _raw_body(event)
    if len(raw) > ol.MAX_BODY_BYTES:
        return _error(ERROR_INVALID_REQUEST, status=413)
    ok, body = _json_body(raw)
    upload = ol.parse_upload_body(body) if ok else None
    if upload is None:
        return _error(ERROR_INVALID_REQUEST)
    # Pool-wide daily cap of presigned POSTs, taken before any URL is signed (review 29/11).
    now = _now()
    pool = ol.quota_class(upload.judge_code, config.judge_code_hashes())
    _, full = _take_all((ol.upload_counter(now, pool),), int(now.timestamp()) + COUNTER_TTL_S)
    if full is not None:
        _log("info", "upload_cap_reached", pool=pool, error_code=full)
        headers = _retry_after(now) if full == ERROR_UPLOAD_CAPACITY else None
        return _error(full, headers=headers)
    content_type = upload.content_type
    key = ol.UPLOAD_PREFIX + secrets.token_urlsafe(16)  # 128 bits, no file name
    fields: dict[str, str] = {}
    conditions: list[Any] = [["content-length-range", 1, ol.MAX_IMAGE_BYTES]]
    if content_type:
        fields["Content-Type"] = content_type
        conditions.append({"Content-Type": content_type})
    post = _client("s3").generate_presigned_post(
        Bucket=config.upload_bucket(), Key=key, Fields=fields, Conditions=conditions,
        ExpiresIn=ol.PRESIGNED_POST_EXPIRY_S,
    )
    return _response(200, {"upload_url": post["url"], "upload_fields": post["fields"], "image_key": key})


# --- counters (conditional UpdateItem only) ---------------------------------------------------
def _take(counter: ol.Counter, expires_at: int) -> str:
    """'ok', 'full' or 'error'. One atomic conditional UpdateItem: increments only while n < cap.
    Lifetime counters carry no `expires_at`, so they never expire and never reset."""
    if counter.expires:
        update = "SET expires_at = if_not_exists(expires_at, :exp) ADD n :one"
        values = {":one": {"N": "1"}, ":cap": {"N": str(counter.cap)}, ":exp": {"N": str(expires_at)}}
    else:
        update = "ADD n :one"
        values = {":one": {"N": "1"}, ":cap": {"N": str(counter.cap)}}
    try:
        _client("dynamodb").update_item(
            TableName=config.checks_table(),
            Key={"check_id": {"S": counter.key}},
            UpdateExpression=update,
            ConditionExpression="attribute_not_exists(n) OR n < :cap",
            ExpressionAttributeValues=values,
        )
        return "ok"
    except Exception as exc:  # noqa: BLE001
        if _aws_code(exc) == "ConditionalCheckFailedException":
            return "full"
        _log("error", "counter_error", error_type=type(exc).__name__, code=_aws_code(exc))
        return "error"


def _release(counters: list[ol.Counter]) -> None:
    """Give back one unit of each counter taken by a request that never reached a layer."""
    for counter in counters:
        try:
            _client("dynamodb").update_item(
                TableName=config.checks_table(),
                Key={"check_id": {"S": counter.key}},
                UpdateExpression="ADD n :minus",
                ConditionExpression="attribute_exists(n) AND n > :zero",
                ExpressionAttributeValues={":minus": {"N": "-1"}, ":zero": {"N": "0"}},
            )
        except Exception as exc:  # noqa: BLE001 - best effort
            _log("warning", "counter_release_failed", error_type=type(exc).__name__)


def _take_all(counters: tuple[ol.Counter, ...], expires_at: int) -> tuple[list[ol.Counter], str | None]:
    """Take the counters in order. On the first full one, give back the others and return its
    error code; on a store error return SERVICE_UNAVAILABLE."""
    taken: list[ol.Counter] = []
    for counter in counters:
        state = _take(counter, expires_at)
        if state == "ok":
            taken.append(counter)
            continue
        _release(taken)
        return [], (counter.error if state == "full" else ERROR_SERVICE_UNAVAILABLE)
    return taken, None


def _next_check_number(key: str, cap: int, expires_at: int) -> int | str:
    """The next Check_Id counter value, 'capacity' when the day is full, or 'error'."""
    try:
        resp = _client("dynamodb").update_item(
            TableName=config.checks_table(),
            Key={"check_id": {"S": key}},
            UpdateExpression="SET expires_at = if_not_exists(expires_at, :exp) ADD n :one",
            ConditionExpression="attribute_not_exists(n) OR n < :cap",
            ExpressionAttributeValues={
                ":one": {"N": "1"}, ":cap": {"N": str(cap)}, ":exp": {"N": str(expires_at)},
            },
            ReturnValues="UPDATED_NEW",
        )
        return int(resp["Attributes"]["n"]["N"])
    except Exception as exc:  # noqa: BLE001
        if _aws_code(exc) == "ConditionalCheckFailedException":
            return "capacity"
        _log("error", "counter_error", error_type=type(exc).__name__, code=_aws_code(exc))
        return "error"


def _mark_txn(txn_id: str, now_s: int) -> tuple[bool, str | None]:
    """(already, first_checked_at). The marker holds only a hash of the code and the time of the
    first check; a failed condition means an earlier check matched the same code."""
    key = ol.txn_marker_key(txn_id)
    try:
        _client("dynamodb").put_item(
            TableName=config.checks_table(),
            Item={"check_id": {"S": key}, "first_seen": {"N": str(now_s)},
                  "expires_at": {"N": str(now_s + ol.TTL_SECONDS)}},
            ConditionExpression="attribute_not_exists(check_id)",
        )
        return False, None
    except Exception as exc:  # noqa: BLE001
        if _aws_code(exc) != "ConditionalCheckFailedException":
            _log("warning", "txn_marker_failed", error_type=type(exc).__name__)
            return False, None
    try:
        item = _client("dynamodb").get_item(
            TableName=config.checks_table(), Key={"check_id": {"S": key}}).get("Item") or {}
        first = int(item["first_seen"]["N"])
        return True, ol.iso_vn(first)
    except Exception:  # noqa: BLE001 - the warning is shown without a time
        return True, None


# --- layer calls ------------------------------------------------------------------------------
def _invoke(function_name: str, payload: dict) -> Any:
    resp = _client("lambda_").invoke(
        FunctionName=function_name, InvocationType="RequestResponse",
        Payload=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )
    body = resp["Payload"].read()
    if resp.get("FunctionError"):
        raise RuntimeError("function error")
    return json.loads(body)


def _timed(fn: Callable[[], Any]) -> tuple[Any, int]:
    t0 = time.perf_counter()
    return fn(), _ms(t0)


def _wait(future, timeout_s: float, valid: Callable[[Any], bool], synthetic: Callable[[], dict]):
    """(output, layer_status, ms). Timeout -> TIMEOUT; error or interface violation -> ERROR."""
    t0 = time.perf_counter()
    try:
        out, ms = future.result(timeout=max(0.001, timeout_s))
    except FutureTimeout:
        return synthetic(), LAYER_TIMEOUT, _ms(t0)
    except Exception as exc:  # noqa: BLE001
        _log("warning", "layer_failure", error_type=type(exc).__name__)
        return synthetic(), LAYER_ERROR, _ms(t0)
    if not valid(out):
        return synthetic(), LAYER_ERROR, ms
    return out, LAYER_OK, ms


# --- POST /check ------------------------------------------------------------------------------
def _retry_after(now: datetime) -> dict:
    return {"Retry-After": str(ol.seconds_until_vn_midnight(now))}


def _object_size(key: str) -> int | None:
    """Content length, or None when the object does not exist."""
    try:
        head = _client("s3").head_object(Bucket=config.upload_bucket(), Key=key)
    except Exception as exc:  # noqa: BLE001
        if _aws_code(exc) in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return int(head.get("ContentLength", 0))


def _delete_object(key: str) -> bool:
    try:
        _client("s3").delete_object(Bucket=config.upload_bucket(), Key=key)
        return True
    except Exception as exc:  # noqa: BLE001
        _log("warning", "delete_object_failed", error_type=type(exc).__name__)
        return False


def post_check(event: dict) -> dict:
    t0 = time.perf_counter()
    now = _now()
    now_s = int(now.timestamp())
    token = _token(event)
    if token is None:  # step 1
        return _error(ERROR_UNAUTHORIZED)
    raw = _raw_body(event)
    if len(raw) > ol.MAX_BODY_BYTES:  # step 2
        return _error(ERROR_INVALID_REQUEST, status=413)
    ok, body = _json_body(raw)
    req = ol.parse_check_body(body) if ok else None
    if req is None:  # step 3
        return _error(ERROR_INVALID_REQUEST)
    if _missing_env(REQUIRED_CHECK_ENV):
        _log("error", "missing_env", names=_missing_env(REQUIRED_CHECK_ENV))
        return _error(ERROR_SERVICE_UNAVAILABLE)
    size = _object_size(req.image_key)
    if size is None:
        return _error(ERROR_INVALID_REQUEST)

    # The bytes are read once, before the counters, so a demo bill can be recognised by its hash
    # and served from the cache without using any quota (docs/DECISIONS.md). Validation errors are
    # still reported in the order of requirement 1.10.
    data = b""
    if size <= ol.MAX_IMAGE_BYTES:
        data = _client("s3").get_object(Bucket=config.upload_bucket(), Key=req.image_key)["Body"].read()
    sha = ol.image_sha256(data) if data else ""
    seller_hash = ol.sha256_hex(req.seller_id) if req.seller_id else None
    cache_key = ol.demo_cache_key(sha, seller_hash, req.domain)
    if cache_key is not None:
        cached = _read_demo_cache(cache_key, now_s)
        if cached is not None:
            _delete_object(req.image_key)  # the demo image is not kept for a cached answer
            _log("info", "demo_cache_hit", check_id=cached["check_id"])
            return _response(200, cached)

    owner_hash = ol.sha256_hex(token)
    pool = ol.quota_class(req.judge_code, config.judge_code_hashes())
    taken, full = _take_all(ol.quota_counters(now, owner_hash, pool), now_s + COUNTER_TTL_S)  # step 4
    if full is not None:
        _log("info", "cap_reached", pool=pool, error_code=full)
        _delete_object(req.image_key)  # the image is never checked, so it is not kept (review 30/11)
        headers = _retry_after(now) if full in (ERROR_RATE_LIMITED, ERROR_DAILY_CAPACITY) else None
        return _error(full, headers=headers)

    # step 5: size, format and decodability, from the content
    if size > ol.MAX_IMAGE_BYTES:
        rejected: str | None = ERROR_IMAGE_TOO_LARGE
        prepared = None
    else:
        prepared = validate_and_prepare(data)
        rejected = prepared.value if isinstance(prepared, ImageError) else None
    if rejected:
        _delete_object(req.image_key)
        _release(taken)
        _log("info", "object_rejected", error_code=rejected)
        return _error(rejected)

    number = _next_check_number(ol.counter_key(now), config.CHECK_ID_MAX,
                                now_s + COUNTER_TTL_S)  # step 6
    if number == "capacity":
        _release(taken)
        return _error(ERROR_DAILY_CAPACITY, headers=_retry_after(now))
    if number == "error":
        _release(taken)
        return _error(ERROR_SERVICE_UNAVAILABLE)
    check_id = ol.format_check_id(ol.vn_day(now), int(number))
    created_at = ol.iso_vn(now_s)
    expires_at = ol.iso_vn(now_s + ol.TTL_SECONDS)
    demo = ol.is_demo_image(sha)
    result = _run_check(req, check_id, created_at, expires_at, now, prepared, t0, demo=demo)
    return _finish(result, req, owner_hash, now_s, t0, cache_key=cache_key)


def _read_demo_cache(key: str, now_s: int) -> dict | None:
    """The cached result of a demo bill, or None (absent, expired or unreadable)."""
    try:
        item = _client("dynamodb").get_item(
            TableName=config.checks_table(), Key={"check_id": {"S": key}}).get("Item")
        if not item or ol.is_expired(int(item["expires_at"]["N"]), now_s):
            return None
        result = ol.cached_copy(json.loads(item["result_json"]["S"]))
        validate_check_result(result)
        return result
    except Exception as exc:  # noqa: BLE001 - a broken cache entry means a real run
        _log("warning", "demo_cache_unreadable", error_type=type(exc).__name__)
        return None


def _write_demo_cache(key: str, result: dict, now_s: int) -> None:
    """First clean run of a demo bill wins; later runs never overwrite it. 7-day TTL, because the
    demo ledger entries also expire after 7 days."""
    stored = ol.cached_copy(result)
    stored["cached"] = False
    try:
        _client("dynamodb").put_item(
            TableName=config.checks_table(),
            Item={"check_id": {"S": key},
                  "result_json": {"S": json.dumps(stored, ensure_ascii=False, allow_nan=False)},
                  "expires_at": {"N": str(now_s + ol.TTL_SECONDS)}},
            ConditionExpression="attribute_not_exists(check_id)",
        )
    except Exception as exc:  # noqa: BLE001 - best effort; the response is unaffected
        if _aws_code(exc) != "ConditionalCheckFailedException":
            _log("warning", "demo_cache_write_failed", error_type=type(exc).__name__)


def _run_check(req, check_id, created_at, expires_at, now, prepared, t0, *, demo: bool = False) -> dict:
    reader_cfg, parallel_cfg = config.reader_deadline_ms(), config.parallel_deadline_ms()
    reader_wait = ol.reader_wait_ms(_ms(t0), reader_ms=reader_cfg, parallel_ms=parallel_cfg)
    request_time = now.astimezone(ol.VN_TZ).isoformat(timespec="seconds")
    width = getattr(prepared, "width", 1)
    height = getattr(prepared, "height", 1)

    # Layer 1 (not called when the time budget is already used up)
    if reader_wait < ol.MIN_READER_WAIT_MS:
        reading, reader_status, reader_ms = ol.synthetic_reader(width, height), LAYER_TIMEOUT, 0
    else:
        fut = _EXECUTOR.submit(_timed, lambda: _invoke(config.reader_function(), {"image_key": req.image_key}))
        reading, reader_status, reader_ms = _wait(
            fut, reader_wait / 1000, ol.valid_reader_output, lambda: ol.synthetic_reader(width, height))

    # Layers 2 and 3 in parallel, within the time left before the reserve
    t_par = time.perf_counter()
    parallel_wait = ol.parallel_wait_ms(_ms(t0), parallel_ms=parallel_cfg)
    if parallel_wait < ol.MIN_PARALLEL_WAIT_MS:
        consistency, cons_status, cons_ms = ol.synthetic_consistency(), LAYER_TIMEOUT, 0
        if req.seller_id is None:
            ledger, ledger_status, ledger_ms = ol.no_seller_ledger(), LAYER_SKIPPED_NO_SELLER, 0
        else:
            ledger, ledger_status, ledger_ms = ol.synthetic_ledger(), LAYER_TIMEOUT, 0
    else:
        cons_fut = _EXECUTOR.submit(_timed, lambda: _invoke(
            config.consistency_function(), {"bill_reading": reading, "request_time": request_time}))
        if req.seller_id is None:
            ledger, ledger_status, ledger_ms = ol.no_seller_ledger(), LAYER_SKIPPED_NO_SELLER, 0
        else:
            led_fut = _EXECUTOR.submit(_timed, lambda: _invoke(config.ledger_function(), {
                "bill_reading": reading, "seller_id": req.seller_id, "request_time": request_time}))
            ledger, ledger_status, ledger_ms = _wait(
                led_fut, parallel_wait / 1000, ol.valid_ledger_output, ol.synthetic_ledger)
        remaining = max(0.001, parallel_wait / 1000 - (time.perf_counter() - t_par))
        consistency, cons_status, cons_ms = _wait(
            cons_fut, remaining, ol.valid_consistency_output, ol.synthetic_consistency)
    parallel_ms = _ms(t_par)

    forensics = forensics_result.build_skipped_result(domain=req.domain)
    evidence = EvidenceSet(
        bill_reading=reading, ledger=ledger, consistency=consistency, forensics=forensics,
        request_time=request_time,
        layer_status=LayerStatus(reader=reader_status, ledger=ledger_status,
                                 consistency=cons_status, forensics=LAYER_SKIPPED_NOT_DEPLOYED),
        ledger_linked=ledger["ledger"]["status"] != "no_ledger",
    )
    forensics_layer = LAYER_SKIPPED_CONFIRMED_MATCH if confirmed_match(evidence) else LAYER_SKIPPED_NOT_DEPLOYED
    layer_status = LayerStatus(reader=reader_status, ledger=ledger_status,
                               consistency=cons_status, forensics=forensics_layer)

    already, first_checked_at = False, None
    led = ledger["ledger"]
    # Demo bills are checked again and again on purpose: no marker, no TXN_ALREADY_CHECKED.
    if not demo and led["status"] == "match" and "txn_id" in led["matched_on"] and bill_has_txn_id(evidence):
        already, first_checked_at = _mark_txn(reading["fields"]["txn_id"]["value"], int(now.timestamp()))

    timings = build_timings(reader=reader_ms, parallel=parallel_ms, ledger=ledger_ms,
                            consistency=cons_ms, total=_ms(t0))
    evidence_dict = asdict(evidence)
    evidence_dict["layer_status"] = layer_status.to_dict()
    result, fusion_ms = handler_fusion.run({
        "evidence_set": evidence_dict, "check_id": check_id, "created_at": created_at,
        "expires_at": expires_at, "forensics_state": "SKIPPED", "demo": config.demo_mode(),
        "timings_ms": timings, "txn_already_checked": already,
        "txn_first_checked_at": first_checked_at,
    })
    if "error_code" in result:
        result = build_safe_default_check_result(
            check_id=check_id, created_at=created_at, expires_at=expires_at,
            demo=config.demo_mode(), timings_ms=timings)
    result["timings_ms"] = build_timings(
        reader=reader_ms, parallel=parallel_ms, ledger=ledger_ms, consistency=cons_ms,
        fusion=fusion_ms, total=_ms(t0))
    _log("info", "check_decided", check_id=check_id, verdict=result["verdict"],
         layer_status=layer_status.to_dict(), timings_ms=result["timings_ms"])
    return result


def _put_with_retry(item: dict, t0: float) -> bool:
    """One PutItem; the client makes the one retry of requirement 12.5 (total_max_attempts=2), so
    the write fits in config.RESERVE_MS."""
    av = {k: _av(v) for k, v in item.items() if v is not None}
    try:
        _client("dynamodb").put_item(TableName=config.checks_table(), Item=av)
        return True
    except Exception as exc:  # noqa: BLE001
        _log("warning", "store_failed", error_type=type(exc).__name__, elapsed_ms=_ms(t0))
        return False


def _presigned_get(key: str | None) -> str | None:
    if not key:
        return None
    try:
        return _client("s3").generate_presigned_url(
            "get_object", Params={"Bucket": config.upload_bucket(), "Key": key},
            ExpiresIn=ol.PRESIGNED_GET_EXPIRY_S)
    except Exception as exc:  # noqa: BLE001
        _log("warning", "presign_failed", error_type=type(exc).__name__)
        return None


def _finish(result: dict, req, owner_hash: str, now_s: int, t0: float, *, cache_key: str | None = None) -> dict:
    t_store = time.perf_counter()
    seller_hash = ol.sha256_hex(req.seller_id) if req.seller_id else None
    item = ol.check_item(result, image_key=req.image_key, owner_hash=owner_hash,
                         seller_hash=seller_hash, created_s=now_s)
    if not _put_with_retry(item, t0):
        result["flags"] = sorted(set(result["flags"]) | {FLAG_NOT_STORED})
    timings = dict(result["timings_ms"])
    timings["store"] = _ms(t_store)
    timings["total"] = max(_ms(t0), *timings.values())
    result["timings_ms"] = timings
    if cache_key is not None and ol.cacheable(result):
        _write_demo_cache(cache_key, result, now_s)
    result["forensics"]["image_url"] = _presigned_get(req.image_key)
    validate_check_result(result)
    return _response(200, result)


# --- GET and DELETE /check/{id} ---------------------------------------------------------------
def _owned_item(event: dict, check_id: Any) -> dict | tuple[str, int | None]:
    """The stored item of this browser, or an error (code, status)."""
    token = _token(event)
    if token is None:
        return (ERROR_UNAUTHORIZED, None)
    if ol.parse_check_id(check_id) is None:
        return (ERROR_INVALID_REQUEST, None)
    resp = _client("dynamodb").get_item(
        TableName=config.checks_table(), Key={"check_id": {"S": check_id}}, ConsistentRead=True)
    item = resp.get("Item")
    if not item or "result_json" not in item:
        return (ERROR_CHECK_NOT_FOUND, None)
    expires = int(item.get("expires_at", {}).get("N", "0"))
    owner = item.get("owner_hash", {}).get("S")
    if ol.is_expired(expires, int(_now().timestamp())) or owner != ol.sha256_hex(token):
        return (ERROR_CHECK_NOT_FOUND, None)
    return item


def get_check(event: dict, check_id: Any) -> dict:
    found = _owned_item(event, check_id)
    if isinstance(found, tuple):
        return _error(found[0])
    result = json.loads(found["result_json"]["S"])
    result["forensics"]["image_url"] = _presigned_get(found.get("image_key", {}).get("S"))
    result["forensics"]["heatmap_url"] = _presigned_get(result["forensics"].get("heatmap_key"))
    return _response(200, result, {"Cache-Control": "no-store"})


# --- POST /check/{id}/forensics ---------------------------------------------------------------
def _invoke_forensics(payload: dict) -> dict:
    resp = _client("lambda_forensics").invoke(
        FunctionName=os.environ["FORENSICS_FUNCTION"], InvocationType="RequestResponse",
        Payload=json.dumps(payload).encode("utf-8"))
    body = json.loads(resp["Payload"].read())
    if resp.get("FunctionError") or not isinstance(body, dict) or body.get("ok") is not True:
        raise RuntimeError("forensics worker failed")
    return body


def _run_forensics(image_key: str) -> tuple[dict, Any] | None:
    """(summary, probability map) of the stored image, or None when any part fails or is late.
    The image is read here only for its size, so the tile grid can be planned without decoding it."""
    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    from soibill.forensics import inference, ondemand  # noqa: PLC0415

    try:
        data = _client("s3").get_object(Bucket=config.upload_bucket(), Key=image_key)["Body"].read(
            ol.MAX_IMAGE_BYTES + 1)
        width, height = Image.open(io.BytesIO(data)).size
    except Exception as exc:  # noqa: BLE001
        _log("warning", "forensics_image_unreadable", error_type=type(exc).__name__)
        return None
    cw, ch = inference.capped_size(width, height)
    coords, shape = inference.tile_grid(ch, cw)
    n = len(coords)
    parts = max(FORENSICS_PARTS, -(-n // FORENSICS_MAX_TILES_PER_CALL))
    groups = inference.split_indexes(n, parts)
    deadline = time.monotonic() + FORENSICS_DEADLINE_S

    def work(group: list[int]) -> Any:
        last: Exception | None = None
        for attempt in (1, 2):  # one retry, for a throttled or just-recycled container
            if attempt == 2 and time.monotonic() > deadline - 6:
                break
            try:
                resp = _invoke_forensics({"image_key": image_key, "tile_indexes": group})
                if resp.get("n_tiles") != n or resp.get("size") != [cw, ch] or resp.get("indexes") != group:
                    raise RuntimeError("forensics worker answered for another image")
                return inference.unpack_probs(resp["probs"], len(group))
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise last if last else RuntimeError("no attempt")

    futures = [_EXECUTOR.submit(work, g) for g in groups]
    probs = None
    try:
        import numpy as np  # noqa: PLC0415

        probs = np.zeros((n, inference.runtime.tile_size(), inference.runtime.tile_size()), np.float32)
        for group, fut in zip(groups, futures):
            probs[group] = fut.result(timeout=max(0.01, deadline - time.monotonic()))
    except (FutureTimeout, Exception) as exc:  # noqa: BLE001
        _log("warning", "forensics_failed", error_type=type(exc).__name__)
        for fut in futures:
            fut.cancel()
        return None
    prob_map = inference.merge(probs, coords, shape)
    return ondemand.summarise(prob_map), prob_map


def _forensics_response(result: dict, image_key: str | None) -> dict:
    result["forensics"]["image_url"] = _presigned_get(image_key)
    result["forensics"]["heatmap_url"] = _presigned_get(result["forensics"].get("heatmap_key"))
    validate_check_result(result)
    return _response(200, result, {"Cache-Control": "no-store"})


def post_forensics(event: dict, check_id: Any) -> dict:
    """Image forensics for one stored check of this browser. Idempotent: a check that is DONE is returned
    as stored. A failure is stored as FAILED (the verdict is kept) and may be tried again."""
    if not os.environ.get("FORENSICS_FUNCTION"):
        return _error(ERROR_SERVICE_UNAVAILABLE)
    found = _owned_item(event, check_id)
    if isinstance(found, tuple):
        return _error(found[0])
    result = json.loads(found["result_json"]["S"])
    image_key = found.get("image_key", {}).get("S")
    if result.get("forensics_state") == "DONE":
        return _forensics_response(result, image_key)
    if not image_key:
        return _error(ERROR_CHECK_NOT_FOUND)

    from soibill.forensics import heatmap, ondemand  # noqa: PLC0415

    outcome = _run_forensics(image_key)
    if outcome is None:
        updated = ondemand.apply_failure(result)
    else:
        summary, prob_map = outcome
        key: str | None = None
        if summary["image_above_threshold"]:
            key = f"heatmaps/{check_id}.png"
            try:
                _client("s3").put_object(
                    Bucket=config.upload_bucket(), Key=key, ContentType="image/png",
                    Body=heatmap.overlay_png(prob_map, summary["pixel_threshold"]))
            except Exception as exc:  # noqa: BLE001 - the score is still shown without the picture
                _log("warning", "heatmap_put_failed", error_type=type(exc).__name__)
                key = None
        updated = ondemand.apply_to_result(result, summary, key)
    validate_check_result(updated)
    try:
        _client("dynamodb").update_item(
            TableName=config.checks_table(), Key={"check_id": {"S": check_id}},
            UpdateExpression="SET result_json = :r", ConditionExpression="owner_hash = :o",
            ExpressionAttributeValues={
                ":r": {"S": json.dumps(updated, ensure_ascii=False, allow_nan=False)}, ":o": found["owner_hash"]})
    except Exception as exc:  # noqa: BLE001 - the answer is still returned; a reload may show it as not run
        _log("warning", "forensics_store_failed", error_type=type(exc).__name__)
    return _forensics_response(updated, image_key)


def delete_check(event: dict, check_id: Any) -> dict:
    found = _owned_item(event, check_id)
    if isinstance(found, tuple):
        return _error(found[0])
    image_key = found.get("image_key", {}).get("S")
    heatmap_key = json.loads(found["result_json"]["S"])["forensics"].get("heatmap_key")
    for key in (image_key, heatmap_key):
        if key and not _delete_object(key):
            return _error(ERROR_INTERNAL_ERROR)
    try:
        _client("dynamodb").delete_item(
            TableName=config.checks_table(), Key={"check_id": {"S": check_id}},
            ConditionExpression="owner_hash = :o",
            ExpressionAttributeValues={":o": found["owner_hash"]})
    except Exception as exc:  # noqa: BLE001 - item kept so the client can retry (13.4)
        _log("warning", "delete_item_failed", error_type=type(exc).__name__)
        return _error(ERROR_INTERNAL_ERROR)
    return {"statusCode": 204, "headers": {"Cache-Control": "no-store"}}


# --- officer console --------------------------------------------------------------------------
OFFICER_QUEUE_LIMIT = 50
OFFICER_FAIL_DELAY_S = 0.6  # a wrong sign-in costs the caller this much time (the route is also throttled)


def _officer_user(event: dict) -> tuple[str | None, dict | None]:
    """(username, None) for a valid officer token, otherwise (None, error response)."""
    raw = config.officer_accounts_raw()
    accounts = officer.parse_accounts(raw)
    if not accounts:
        return None, _error(ERROR_SERVICE_UNAVAILABLE)
    user = officer.verify_token(officer.signing_key(raw), officer.bearer(_headers(event)), int(_now().timestamp()))
    if user is None or user not in accounts:
        return None, _error(ERROR_OFFICER_UNAUTHORIZED)
    return user, None


def officer_login(event: dict) -> dict:
    raw = config.officer_accounts_raw()
    accounts = officer.parse_accounts(raw)
    if not accounts:
        return _error(ERROR_SERVICE_UNAVAILABLE)
    body_raw = _raw_body(event)
    if len(body_raw) > 1024:
        return _error(ERROR_INVALID_REQUEST, status=413)
    ok, body = _json_body(body_raw)
    body = body if ok and isinstance(body, dict) else {}
    user = officer.check_login(body.get("username"), body.get("password"), accounts)
    if user is None:
        time.sleep(OFFICER_FAIL_DELAY_S)
        _log("info", "officer_login_failed")
        return _error(ERROR_OFFICER_UNAUTHORIZED)
    _log("info", "officer_login")
    token = officer.make_token(officer.signing_key(raw), user, int(_now().timestamp()))
    return _response(200, {"token": token, "username": user, "expires_in": officer.TOKEN_TTL_S},
                     {"Cache-Control": "no-store"})


def _item(check_id: str) -> dict | None:
    resp = _client("dynamodb").get_item(TableName=config.checks_table(), Key={"check_id": {"S": check_id}})
    item = resp.get("Item")
    if not item or "result_json" not in item:
        return None
    if ol.is_expired(int(item.get("expires_at", {}).get("N", "0")), int(_now().timestamp())):
        return None
    return item


def officer_queue(event: dict) -> dict:
    _user, denied = _officer_user(event)
    if denied:
        return denied
    resp = _client("dynamodb").query(
        TableName=config.checks_table(), IndexName="queue_bucket-queue_time",
        KeyConditionExpression="queue_bucket = :q", ExpressionAttributeValues={":q": {"S": "Q"}},
        ScanIndexForward=False, Limit=OFFICER_QUEUE_LIMIT)
    ids = [row["check_id"]["S"] for row in resp.get("Items", []) if "check_id" in row]
    rows = []
    for item in list(_EXECUTOR.map(_item, ids)):
        if item is not None:
            rows.append(officer.summary(json.loads(item["result_json"]["S"]), item))
    return _response(200, {"items": rows}, {"Cache-Control": "no-store"})


def officer_check(event: dict, check_id: Any) -> dict:
    _user, denied = _officer_user(event)
    if denied:
        return denied
    if ol.parse_check_id(check_id) is None:
        return _error(ERROR_INVALID_REQUEST)
    item = _item(check_id)
    if item is None:
        return _error(ERROR_CHECK_NOT_FOUND)
    result = json.loads(item["result_json"]["S"])
    result["forensics"]["image_url"] = _presigned_get(item.get("image_key", {}).get("S"))
    result["forensics"]["heatmap_url"] = _presigned_get(result["forensics"].get("heatmap_key"))
    result["officer_decision"] = item.get("officer_decision", {}).get("S")
    result["officer_by"] = item.get("officer_by", {}).get("S")
    at = item.get("officer_at", {}).get("N")
    result["officer_at"] = ol.iso_vn(int(at)) if at else None
    return _response(200, result, {"Cache-Control": "no-store"})


def officer_decision(event: dict, check_id: Any) -> dict:
    user, denied = _officer_user(event)
    if denied:
        return denied
    if ol.parse_check_id(check_id) is None:
        return _error(ERROR_INVALID_REQUEST)
    ok, body = _json_body(_raw_body(event))
    decision = officer.valid_decision(body) if ok else None
    if decision is None:
        return _error(ERROR_INVALID_REQUEST)
    now_s = int(_now().timestamp())
    try:
        _client("dynamodb").update_item(
            TableName=config.checks_table(), Key={"check_id": {"S": check_id}},
            UpdateExpression="SET officer_decision = :d, officer_at = :t, officer_by = :u",
            ConditionExpression="attribute_exists(check_id)",
            ExpressionAttributeValues={":d": {"S": decision}, ":t": {"N": str(now_s)}, ":u": {"S": user}})
    except Exception as exc:  # noqa: BLE001
        if _aws_code(exc) == "ConditionalCheckFailedException":
            return _error(ERROR_CHECK_NOT_FOUND)
        _log("warning", "officer_decision_failed", error_type=type(exc).__name__)
        return _error(ERROR_INTERNAL_ERROR)
    return _response(200, {"check_id": check_id, "decision": decision, "officer_by": user, "officer_at": ol.iso_vn(now_s)},
                     {"Cache-Control": "no-store"})
