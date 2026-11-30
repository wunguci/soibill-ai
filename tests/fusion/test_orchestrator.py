"""Unit tests: aws/lambda/orchestrator.py with fake S3, DynamoDB and Lambda (tasks 11.1, 11.2)."""
from __future__ import annotations

import base64
import io
import json
import time

import pytest
from PIL import Image

from soibill.fusion import orchestrator_logic as ol
from soibill.fusion.result import validate_check_result

from . import helpers as h
from .fake_aws import FakeDynamo, FakeLambda, FakeS3
from .lambda_modules import load

orch = load("orchestrator")

TOKEN = "tok_" + "A" * 30
OTHER = "tok_" + "B" * 30
SELLER = "shop_secret_seller"
KEY = "uploads/" + "K" * 22
TXN = "VM26112986870"
ENV = {
    "AWS_REGION": "us-east-1", "UPLOAD_BUCKET": "bucket", "CHECKS_TABLE": "checks",
    "LEDGER_TABLE": "ledger", "ALLOWED_ORIGIN": "http://localhost:5173",
    "READER_FUNCTION": "reader", "LEDGER_FUNCTION": "ledger", "CONSISTENCY_FUNCTION": "consistency",
    "PUBLIC_SESSION_DAILY": "200", "PUBLIC_GLOBAL_DAILY": "1000",
    "READER_DEADLINE_MS": "1000", "PARALLEL_DEADLINE_MS": "1000",
}
LIMIT_VARS = ("PUBLIC_SESSION_DAILY", "PUBLIC_GLOBAL_DAILY", "JUDGE_SESSION_DAILY", "JUDGE_GLOBAL_DAILY",
              "LIFETIME_CAP_PUBLIC", "LIFETIME_CAP_JUDGE")


def _png(w=40, h_=60) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h_), (200, 220, 240)).save(buf, format="PNG")
    return buf.getvalue()


def _reading():
    r = h.reading()
    r["fields"]["txn_id"]["value"] = TXN
    r["fields"]["receiver_account_last4"]["value"] = "0496"
    return r


class World:
    def __init__(self, ledger_status="match", matched=("txn_id", "amount_vnd", "datetime")):
        self.s3, self.db = FakeS3(), FakeDynamo()
        self.reading = _reading()
        self.ledger = h.ledger(ledger_status, matched_on=matched)
        self.consistency = h.consistency()
        self.lam = FakeLambda({
            "reader": lambda p: self.reading,
            "ledger": lambda p: self.ledger,
            "consistency": lambda p: self.consistency,
        })
        orch.set_clients(s3=self.s3, dynamodb=self.db, lambda_=self.lam)

    def upload(self, data=None, key=KEY):
        self.s3.objects[key] = _png() if data is None else data


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    for k in ("JUDGE_CODE_SHA256", "DEMO_MODE", "JUDGE_SESSION_DAILY", "JUDGE_GLOBAL_DAILY",
              "LIFETIME_CAP_PUBLIC", "LIFETIME_CAP_JUDGE"):
        monkeypatch.delenv(k, raising=False)
    yield
    orch.set_clients(s3=None, dynamodb=None, lambda_=None)


def _event(route, body=None, token=TOKEN, check_id=None, raw=None, b64=False):
    headers = {"X-Client-Token": token} if token else {}
    text = raw if raw is not None else (json.dumps(body) if body is not None else None)
    ev = {"routeKey": route, "headers": headers, "body": text}
    if b64 and text is not None:
        ev["body"], ev["isBase64Encoded"] = base64.b64encode(text.encode()).decode(), True
    if check_id is not None:
        ev["pathParameters"] = {"id": check_id}
    return ev


def _check(world=None, body=None, **kw):
    body = body if body is not None else {"image_key": KEY, "seller_id": SELLER}
    return orch.handler(_event("POST /check", body, **kw))


def _body(resp):
    return json.loads(resp["body"])


# --- POST /uploads ----------------------------------------------------------------------------
def test_uploads_issues_a_presigned_post():
    w = World()
    resp = orch.handler(_event("POST /uploads", {"content_type": "image/png"}))
    body = _body(resp)
    assert resp["statusCode"] == 200
    assert ol.valid_image_key(body["image_key"])
    assert w.s3.last_post["ExpiresIn"] == 300
    assert ["content-length-range", 1, 10_485_760] in w.s3.last_post["Conditions"]
    assert {"Content-Type": "image/png"} in w.s3.last_post["Conditions"]
    no_body = _body(orch.handler(_event("POST /uploads")))
    assert no_body["image_key"] != body["image_key"]


def test_uploads_daily_cap_per_pool_signs_nothing_when_full(monkeypatch):
    code = "giam-khao-ma-2026"
    monkeypatch.setenv("JUDGE_CODE_SHA256", ol.sha256_hex(code))
    monkeypatch.setenv("UPLOADS_PUBLIC_DAILY", "2")
    monkeypatch.setenv("UPLOADS_JUDGE_DAILY", "3")
    w = World()
    for _ in range(2):
        assert orch.handler(_event("POST /uploads", {"content_type": "image/png"}))["statusCode"] == 200
    w.s3.last_post = None
    resp = orch.handler(_event("POST /uploads", {"content_type": "image/png"}, token=OTHER))
    body = _body(resp)
    assert resp["statusCode"] == 429 and body["error_code"] == "UPLOAD_CAPACITY"
    assert "0 giờ" in body["message"] and ol.message_ok(body["message"])
    assert "Retry-After" in resp["headers"]
    assert w.s3.last_post is None  # no presigned POST was created
    judge = {"content_type": "image/png", "judge_code": code}
    for _ in range(3):
        assert orch.handler(_event("POST /uploads", judge))["statusCode"] == 200
    assert _body(orch.handler(_event("POST /uploads", judge)))["error_code"] == "UPLOAD_CAPACITY"
    wrong = {"content_type": "image/png", "judge_code": "khong-dung-ma"}
    assert _body(orch.handler(_event("POST /uploads", wrong)))["error_code"] == "UPLOAD_CAPACITY"


def test_uploads_default_caps(monkeypatch):
    for name in ("UPLOADS_PUBLIC_DAILY", "UPLOADS_JUDGE_DAILY"):
        monkeypatch.delenv(name, raising=False)
    w = World()
    orch.handler(_event("POST /uploads"))
    item = w.db.items[ol.upload_counter(orch._now(), "public").key]
    assert item["n"]["N"] == "1"
    assert ol.upload_counter(orch._now(), "public").cap == 300
    assert ol.upload_counter(orch._now(), "judge").cap == 600


def test_uploads_errors():
    World()
    assert orch.handler(_event("POST /uploads", token=None))["statusCode"] == 401
    assert orch.handler(_event("POST /uploads", {"content_type": "image/gif"}))["statusCode"] == 400
    assert orch.handler(_event("POST /uploads", raw="{not json"))["statusCode"] == 400
    big = orch.handler(_event("POST /uploads", raw="x" * 16_385))
    assert big["statusCode"] == 413 and _body(big)["error_code"] == "INVALID_REQUEST"


# --- POST /check happy paths ------------------------------------------------------------------
def test_confirmed_match_check():
    w = World()
    w.upload()
    resp = _check(w)
    assert resp["statusCode"] == 200
    r = _body(resp)
    validate_check_result(r)
    assert r["verdict"] == "RECEIVED"
    assert r["forensics_state"] == "SKIPPED"
    assert r["pipeline"]["fusion"]["layer_status"] == {
        "reader": "OK", "ledger": "OK", "consistency": "OK", "forensics": "SKIPPED_CONFIRMED_MATCH"}
    assert set(r["timings_ms"]) == {"reader", "parallel", "ledger", "consistency", "fusion", "explain", "store", "total"}
    assert r["forensics"]["image_url"] == "https://get.example/" + KEY
    assert w.lam.names()[0] == "reader" and sorted(w.lam.names()[1:]) == ["consistency", "ledger"]
    # Layer 1 finished before layers 2 and 3 started.
    assert w.lam.calls[0][2] <= min(c[2] for c in w.lam.calls[1:])
    item = w.db.items[r["check_id"]]
    stored = json.dumps(item)
    assert TOKEN not in stored and SELLER not in stored
    assert json.loads(item["result_json"]["S"])["forensics"]["image_url"] is None


def test_not_found_with_linked_ledger_uses_not_deployed_forensics():
    w = World(ledger_status="not_found", matched=())
    w.upload()
    r = _body(_check(w))
    assert r["verdict"] == "NOT_FOUND" and r["verdict_vi"] == "Chưa thấy tiền, đừng giao hàng"
    assert r["pipeline"]["fusion"]["layer_status"]["forensics"] == "SKIPPED_NOT_DEPLOYED"
    assert r["reduced_confidence"] is True
    assert not {"FORENSICS_PENDING", "FORENSICS_UNAVAILABLE"} & set(r["flags"])


def test_no_seller_skips_the_ledger_and_shows_not_reconciled():
    w = World()
    w.upload()
    r = _body(_check(w, body={"image_key": KEY}))
    assert "ledger" not in w.lam.names()
    assert r["verdict"] == "NOT_FOUND" and r["verdict_vi"] == "Chưa đối chiếu được"
    assert r["pipeline"]["fusion"]["layer_status"]["ledger"] == "SKIPPED_NO_SELLER"
    assert "NO_LEDGER_REDUCED_CONFIDENCE" in r["flags"]


def test_base64_body_is_accepted():
    w = World()
    w.upload()
    resp = orch.handler(_event("POST /check", {"image_key": KEY, "seller_id": SELLER}, b64=True))
    assert resp["statusCode"] == 200


# --- validation order (requirement 1.10) ------------------------------------------------------
def test_validation_order_and_no_layer_call():
    w = World()
    assert _check(w, body={"bad": 1}, token=None)["statusCode"] == 401
    resp = orch.handler(_event("POST /check", raw="x" * 16_385))
    assert resp["statusCode"] == 413
    assert _check(w, body={"image_key": "uploads/bad"})["statusCode"] == 400
    assert _check(w)["statusCode"] == 400  # object does not exist
    assert w.lam.calls == []


@pytest.mark.parametrize("data, status, code", [
    (b"GIF89a not an image", 415, "UNSUPPORTED_FORMAT"),
    (b"\x89PNG\r\n\x1a\n" + b"broken", 422, "IMAGE_UNREADABLE"),
    (b"", 422, "IMAGE_UNREADABLE"),
    ("huge", 422, "IMAGE_UNREADABLE"),  # 12000 x 12000 PNG under 1 MB (review 30/11)
])
def test_bad_objects_are_deleted_and_quota_is_given_back(monkeypatch, data, status, code):
    monkeypatch.setenv("PUBLIC_SESSION_DAILY", "1")
    monkeypatch.setenv("PUBLIC_GLOBAL_DAILY", "1")
    monkeypatch.setenv("LIFETIME_CAP_PUBLIC", "1")
    if data == "huge":
        from .test_image_limits import huge_png

        data = huge_png()
    w = World()
    w.upload(data)
    resp = _check(w)
    assert resp["statusCode"] == status and _body(resp)["error_code"] == code
    assert KEY not in w.s3.objects and w.lam.calls == []
    w.upload()  # the unit was given back, so one real check still fits
    assert _check(w)["statusCode"] == 200


def test_too_large_object(monkeypatch):
    w = World()
    w.upload(b"\x89PNG\r\n\x1a\n" + b"0" * (10_485_760 + 1))
    resp = _check(w)
    assert resp["statusCode"] == 413 and _body(resp)["error_code"] == "IMAGE_TOO_LARGE"


# --- daily limits -----------------------------------------------------------------------------
def test_daily_limit_per_session_with_retry_after(monkeypatch):
    monkeypatch.setenv("PUBLIC_SESSION_DAILY", "2")
    w = World()
    for _ in range(2):
        w.upload()
        assert _check(w)["statusCode"] == 200
    w.upload()
    calls = len(w.lam.calls)
    resp = _check(w)
    assert resp["statusCode"] == 429
    body = _body(resp)
    assert body["error_code"] == "RATE_LIMITED" and "0 giờ" in body["message"]
    assert 1 <= int(resp["headers"]["Retry-After"]) <= 86_400
    assert len(w.lam.calls) == calls
    assert KEY not in w.s3.objects  # the rejected upload was deleted (review 30/11)
    # Another session still has its own quota.
    w.upload()
    assert _check(w, token=OTHER)["statusCode"] == 200


def test_judge_session_has_its_own_quota(monkeypatch):
    code = "giam-khao-ma-2026"
    monkeypatch.setenv("PUBLIC_SESSION_DAILY", "1")
    monkeypatch.setenv("JUDGE_SESSION_DAILY", "3")
    monkeypatch.setenv("JUDGE_CODE_SHA256", ol.sha256_hex(code))
    w = World()
    w.upload()
    assert _check(w)["statusCode"] == 200
    w.upload()
    assert _check(w)["statusCode"] == 429
    judge = {"image_key": KEY, "seller_id": SELLER, "judge_code": code}
    for _ in range(3):
        w.upload()
        assert _check(w, body=judge)["statusCode"] == 200
    w.upload()
    assert _check(w, body=judge)["statusCode"] == 429
    wrong = {"image_key": KEY, "seller_id": SELLER, "judge_code": "khong-dung-ma"}
    w.upload()
    assert _check(w, body=wrong)["statusCode"] == 429  # a wrong code falls back to the default quota


def test_public_pool_daily_cap_does_not_touch_the_judge_pool(monkeypatch):
    code = "giam-khao-ma-2026"
    monkeypatch.setenv("JUDGE_CODE_SHA256", ol.sha256_hex(code))
    monkeypatch.setenv("PUBLIC_GLOBAL_DAILY", "1")
    w = World()
    w.upload()
    assert _check(w)["statusCode"] == 200
    w.upload()
    calls = len(w.lam.calls)
    resp = _check(w, token=OTHER)
    assert resp["statusCode"] == 429 and _body(resp)["error_code"] == "DAILY_CAPACITY"
    assert "Retry-After" in resp["headers"] and len(w.lam.calls) == calls
    # The session unit taken before the pool cap was hit is given back.
    assert w.db._n(ol.quota_counters(orch._now(), ol.sha256_hex(OTHER), "public")[0].key) == 0
    judge = {"image_key": KEY, "seller_id": SELLER, "judge_code": code}
    w.upload()
    assert _check(w, token=OTHER, body=judge)["statusCode"] == 200


def test_lifetime_cap_never_resets_and_calls_no_layer(monkeypatch):
    monkeypatch.setenv("LIFETIME_CAP_PUBLIC", "2")
    w = World()
    for token in (TOKEN, OTHER):
        w.upload()
        assert _check(w, token=token)["statusCode"] == 200
    w.upload()
    calls = len(w.lam.calls)
    resp = _check(w, token="tok_" + "C" * 30)
    body = _body(resp)
    assert resp["statusCode"] == 429 and body["error_code"] == "LIFETIME_CAPACITY"
    assert "Retry-After" not in resp["headers"] and ol.message_ok(body["message"])
    assert len(w.lam.calls) == calls  # no reader call, so no Bedrock call
    assert "expires_at" not in w.db.items["lifetime#public"]


def test_default_caps_apply_when_variables_are_missing(monkeypatch):
    for name in LIMIT_VARS:
        monkeypatch.delenv(name, raising=False)
    w = World()
    for _ in range(10):
        w.upload()
        assert _check(w)["statusCode"] == 200
    w.upload()
    assert _body(_check(w))["error_code"] == "RATE_LIMITED"


def test_quota_store_error_is_service_unavailable():
    w = World()
    w.upload()
    w.db.fail_update = True
    assert _check(w)["statusCode"] == 503 and w.lam.calls == []


# --- layer failures ---------------------------------------------------------------------------
def test_reader_error_gives_retake_result():
    w = World()
    w.upload()
    w.lam.handlers["reader"] = lambda p: RuntimeError("boom")
    r = _body(_check(w))
    assert r["pipeline"]["fusion"]["layer_status"]["reader"] == "ERROR"
    assert r["verdict"] == "NOT_FOUND" and "RETAKE_PHOTO" in r["flags"]


def test_reader_timeout():
    w = World()
    w.upload()

    def slow(p):
        time.sleep(1.3)
        return w.reading

    w.lam.handlers["reader"] = slow
    r = _body(_check(w))
    assert r["pipeline"]["fusion"]["layer_status"]["reader"] == "TIMEOUT"
    assert r["verdict"] != "RECEIVED"


def test_ledger_interface_violation_is_an_error():
    w = World()
    w.upload()
    w.ledger = {"ledger": {"status": "match"}}
    r = _body(_check(w))
    assert r["pipeline"]["fusion"]["layer_status"]["ledger"] == "ERROR"
    assert r["ledger"]["status"] == "unavailable" and r["verdict"] != "RECEIVED"


def test_reader_error_payload_is_an_error():
    w = World()
    w.upload()
    w.lam.handlers["reader"] = lambda p: {"error_code": "IMAGE_UNREADABLE", "message": "x"}
    r = _body(_check(w))
    assert r["pipeline"]["fusion"]["layer_status"]["reader"] == "ERROR"


# --- TXN_ALREADY_CHECKED and storage ---------------------------------------------------------
def test_second_check_of_the_same_transaction_is_flagged():
    w = World()
    w.upload()
    first = _body(_check(w))
    w.upload()
    second = _body(_check(w))
    assert "TXN_ALREADY_CHECKED" not in first["flags"]
    assert "TXN_ALREADY_CHECKED" in second["flags"]
    assert first["verdict"] == second["verdict"] == "RECEIVED"
    hhmm = first["created_at"][11:16]
    assert second["stop_point"].startswith(
        f"Mã giao dịch này đã được soi lúc {hhmm}. Nếu đây là đơn khác, đừng giao hàng.")
    assert "Mã giao dịch" not in first["stop_point"]
    markers = [k for k in w.db.items if k.startswith("txn#")]
    assert len(markers) == 1 and TXN not in markers[0]


def test_store_failure_adds_not_stored_and_get_is_not_found():
    w = World()
    w.upload()
    w.db.fail_put = 1  # the client makes the one retry (total_max_attempts=2); the fake has none
    r = _body(_check(w))
    assert "NOT_STORED" in r["flags"]
    assert orch.handler(_event("GET /check/{id}", check_id=r["check_id"]))["statusCode"] == 404


# --- GET and DELETE /check/{id} ---------------------------------------------------------------
def test_get_check_owner_only_and_no_store_header():
    w = World()
    w.upload()
    r = _body(_check(w))
    resp = orch.handler(_event("GET /check/{id}", check_id=r["check_id"]))
    assert resp["statusCode"] == 200 and resp["headers"]["Cache-Control"] == "no-store"
    got = _body(resp)
    assert got["verdict"] == r["verdict"] and got["forensics"]["image_url"].endswith(KEY)
    assert orch.handler(_event("GET /check/{id}", check_id=r["check_id"], token=OTHER))["statusCode"] == 404
    assert orch.handler(_event("GET /check/{id}", check_id="bad"))["statusCode"] == 400
    assert orch.handler(_event("GET /check/{id}", check_id="chk_20991231_0001"))["statusCode"] == 404
    assert orch.handler(_event("GET /check/{id}", check_id=r["check_id"], token=None))["statusCode"] == 401


def test_expired_check_is_absent():
    w = World()
    w.upload()
    r = _body(_check(w))
    w.db.items[r["check_id"]]["expires_at"] = {"N": "1"}
    assert orch.handler(_event("GET /check/{id}", check_id=r["check_id"]))["statusCode"] == 404


def test_delete_check():
    w = World()
    w.upload()
    r = _body(_check(w))
    cid = r["check_id"]
    assert orch.handler(_event("DELETE /check/{id}", check_id=cid, token=OTHER))["statusCode"] == 404
    resp = orch.handler(_event("DELETE /check/{id}", check_id=cid))
    assert resp["statusCode"] == 204
    assert KEY not in w.s3.objects and cid not in w.db.items
    assert orch.handler(_event("GET /check/{id}", check_id=cid))["statusCode"] == 404


def test_delete_failure_keeps_the_item():
    w = World()
    w.upload()
    cid = _body(_check(w))["check_id"]
    w.s3.fail_delete = True
    resp = orch.handler(_event("DELETE /check/{id}", check_id=cid))
    assert resp["statusCode"] == 500 and cid in w.db.items


# --- robustness and privacy -------------------------------------------------------------------
def test_missing_env_is_service_unavailable(monkeypatch):
    World()
    monkeypatch.delenv("CHECKS_TABLE")
    resp = orch.handler(_event("POST /uploads"))
    assert resp["statusCode"] == 503 and _body(resp)["error_code"] == "SERVICE_UNAVAILABLE"


def test_unknown_route_and_garbage_events_never_raise():
    World()
    assert orch.handler(_event("GET /nope"))["statusCode"] == 400
    for event in (None, [], "x", {"routeKey": "POST /check", "headers": "x"}):
        assert orch.handler(event)["statusCode"] in (400, 401, 500)


def test_every_error_body_is_two_keys_in_vietnamese():
    w = World()
    for resp in (
        _check(w, token=None),
        _check(w, body={"bad": 1}),
        orch.handler(_event("GET /check/{id}", check_id="chk_20991231_0001")),
    ):
        body = _body(resp)
        assert list(body) == ["error_code", "message"] and ol.message_ok(body["message"])


def test_logs_hold_no_token_or_seller(capfd, caplog):
    w = World()
    w.upload()
    _check(w)
    captured = capfd.readouterr()
    text = captured.out + captured.err + caplog.text
    assert TOKEN not in text and SELLER not in text


# --- demo bills: no TXN marker, cache by image hash (server side) ----------------------------
from pathlib import Path as _Path  # noqa: E402

DEMO_DIR = _Path(__file__).resolve().parents[2] / "frontend" / "public" / "demo"
DEMO1 = (DEMO_DIR / "scenario1_received.png").read_bytes()


def _counter_values(w):
    return {k: v["n"]["N"] for k, v in w.db.items.items() if "n" in v}


def test_demo_bill_is_cached_after_the_first_clean_run(monkeypatch):
    monkeypatch.setenv("PUBLIC_SESSION_DAILY", "1")
    w = World()
    w.upload(DEMO1)
    first = _body(_check(w))
    assert first["cached"] is False and len(w.lam.calls) == 3
    assert any(k.startswith("demo#") for k in w.db.items)
    counters = _counter_values(w)
    w.upload(DEMO1)
    calls = len(w.lam.calls)
    resp = _check(w)  # the session quota (1) is already used, the cache still answers
    second = _body(resp)
    assert resp["statusCode"] == 200 and second["cached"] is True
    assert len(w.lam.calls) == calls  # no reader call, so no Bedrock call
    assert _counter_values(w) == counters  # no quota, pool, lifetime or Check_Id unit used
    assert second["verdict"] == first["verdict"] and second["check_id"] == first["check_id"]
    assert second["forensics"]["image_url"] is None and KEY not in w.s3.objects
    validate_check_result(second)


def test_non_demo_image_never_uses_the_cache():
    w = World()
    for _ in range(2):
        w.upload()  # a generated PNG, not one of the three demo images
        r = _body(_check(w))
        assert r["cached"] is False
    assert len(w.lam.calls) == 6
    assert not any(k.startswith("demo#") for k in w.db.items)


def test_demo_cache_is_per_seller_and_domain():
    w = World()
    w.upload(DEMO1)
    _check(w)
    w.upload(DEMO1)
    other = _body(_check(w, body={"image_key": KEY, "seller_id": "shop_other"}))
    assert other["cached"] is False
    w.upload(DEMO1)
    no_seller = _body(_check(w, body={"image_key": KEY}))
    assert no_seller["cached"] is False


def test_failed_first_run_is_not_cached():
    w = World()
    w.lam.handlers["reader"] = lambda p: RuntimeError("boom")
    w.upload(DEMO1)
    _check(w)
    assert not any(k.startswith("demo#") for k in w.db.items)


def test_demo_bill_never_gets_txn_already_checked():
    w = World()
    for domain in ("real_phone_screenshot", "document_scan", "soibill_vn_synthetic"):
        w.upload(DEMO1)
        r = _body(_check(w, body={"image_key": KEY, "seller_id": SELLER, "domain": domain}))
        assert r["cached"] is False  # each domain is its own cache entry, so each run is real
        assert "TXN_ALREADY_CHECKED" not in r["flags"]
        assert "Mã giao dịch này" not in r["stop_point"]
    assert not any(k.startswith("txn#") for k in w.db.items)


def test_client_cannot_claim_demo_or_cached():
    w = World()
    w.upload()
    for extra in ({"demo": True}, {"cached": True}, {"image_sha256": "x"}):
        assert _check(w, body={"image_key": KEY, "seller_id": SELLER, **extra})["statusCode"] == 400


@pytest.mark.parametrize("cap_var, code", [
    ("PUBLIC_SESSION_DAILY", "RATE_LIMITED"),
    ("PUBLIC_GLOBAL_DAILY", "DAILY_CAPACITY"),
    ("LIFETIME_CAP_PUBLIC", "LIFETIME_CAPACITY"),
])
def test_cap_reached_deletes_the_uploaded_image(monkeypatch, cap_var, code):
    monkeypatch.setenv(cap_var, "1")
    w = World()
    w.upload()
    assert _check(w)["statusCode"] == 200
    w.upload()
    resp = _check(w, token=OTHER if code != "RATE_LIMITED" else TOKEN)
    assert resp["statusCode"] == 429 and _body(resp)["error_code"] == code
    assert KEY not in w.s3.objects and KEY in w.s3.deleted
