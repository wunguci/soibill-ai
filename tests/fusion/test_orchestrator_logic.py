"""Unit tests: pure Orchestrator decisions (task 9.1, reduced)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from soibill import config
from soibill.fusion import orchestrator_logic as ol
from soibill.fusion.result import build_safe_default_check_result


def test_first_failure_returns_lowest_failing_step():
    S = ol.ValidationStep
    assert ol.first_failure({S.CLIENT_TOKEN: True, S.BODY_SIZE: True}) is None
    assert ol.first_failure({S.DAILY_COUNTER: False, S.REQUEST_FIELDS: False, S.CLIENT_TOKEN: True}) is S.REQUEST_FIELDS
    assert ol.first_failure({S.OBJECT_CHECKS: False, S.DAILY_LIMIT: False}) is S.DAILY_LIMIT


@pytest.mark.parametrize("token, ok", [
    ("a" * 22, True), ("a" * 128, True), ("a" * 21, False), ("a" * 129, False),
    ("a" * 21 + " ", False), (None, False), (123, False), ("ă" * 30, False),
])
def test_client_token(token, ok):
    assert ol.valid_client_token(token) is ok


def test_parse_check_body():
    key = "uploads/" + "A" * 22
    req = ol.parse_check_body({"image_key": key})
    assert req.image_key == key and req.seller_id is None and req.domain == "real_phone_screenshot"
    assert ol.parse_check_body({"image_key": key, "seller_id": "shop_a", "domain": "document_scan"}).seller_id == "shop_a"
    for bad in (
        {}, {"image_key": "other/" + "A" * 22}, {"image_key": "uploads/short"},
        {"image_key": key, "seller_id": ""}, {"image_key": key, "seller_id": "x" * 65},
        {"image_key": key, "seller_id": " padded"}, {"image_key": key, "domain": "unknown"},
        {"image_key": key, "extra": 1}, {"image_key": key, "judge_code": "short"}, [key],
    ):
        assert ol.parse_check_body(bad) is None, bad


def test_parse_upload_body():
    assert ol.parse_upload_body(None) == ol.UploadRequest(None, None)
    assert ol.parse_upload_body({}) == ol.UploadRequest(None, None)
    assert ol.parse_upload_body({"content_type": "image/png"}).content_type == "image/png"
    assert ol.parse_upload_body({"judge_code": "abcdefgh"}).judge_code == "abcdefgh"
    for bad in ({"content_type": "image/gif"}, {"other": 1}, [1], {"judge_code": "short"}):
        assert ol.parse_upload_body(bad) is None


def test_upload_counter_per_pool(monkeypatch):
    for name in ("UPLOADS_PUBLIC_DAILY", "UPLOADS_JUDGE_DAILY"):
        monkeypatch.delenv(name, raising=False)
    t = datetime(2026, 11, 28, 17, 30, tzinfo=timezone.utc)
    public, judge = ol.upload_counter(t, "public"), ol.upload_counter(t, "judge")
    assert (public.key, public.cap, public.error, public.expires) == (
        "uploads#public#20261129", 300, "UPLOAD_CAPACITY", True)
    assert (judge.key, judge.cap) == ("uploads#judge#20261129", 600)
    assert ol.message_ok(ol.error_body("UPLOAD_CAPACITY")["message"])


def test_judge_detection_uses_hashes_only():
    code = "giam-khao-2026"
    digest = ol.sha256_hex(code)
    assert ol.is_judge(code, (digest,))
    assert not ol.is_judge("wrong-code-1", (digest,))
    assert not ol.is_judge(code, ())
    assert not ol.is_judge(None, (digest,))
    assert ol.quota_class(code, (digest,)) == "judge"
    assert ol.quota_class(None, (digest,)) == "public"
    assert ol.quota_class("wrong-code-1", (digest,)) == "public"


def test_judge_config(monkeypatch):
    digest = ol.sha256_hex("abcdefgh")
    monkeypatch.setenv("JUDGE_CODE_SHA256", f" {digest.upper()} , not-a-hash ,")
    assert config.judge_code_hashes() == (digest,)
    monkeypatch.setenv("READER_DEADLINE_MS", "999999")
    assert config.reader_deadline_ms() == 15000
    monkeypatch.setenv("PARALLEL_DEADLINE_MS", "999999")
    assert config.parallel_deadline_ms() == 4000


def test_cap_defaults_and_parsing(monkeypatch):
    expected = {"PUBLIC_SESSION_DAILY": 10, "PUBLIC_GLOBAL_DAILY": 40, "JUDGE_SESSION_DAILY": 60,
                "JUDGE_GLOBAL_DAILY": 200, "LIFETIME_CAP_PUBLIC": 500, "LIFETIME_CAP_JUDGE": 1500,
                "UPLOADS_PUBLIC_DAILY": 300, "UPLOADS_JUDGE_DAILY": 600}
    for name, value in expected.items():
        monkeypatch.delenv(name, raising=False)
        assert config.limit(name) == value
        for bad in ("0", "-3", "abc", "100001", ""):
            monkeypatch.setenv(name, bad)
            assert config.limit(name) == value
        monkeypatch.setenv(name, "7")
        assert config.limit(name) == 7


def test_quota_counters_are_separate_per_pool(monkeypatch):
    for name in config.LIMIT_DEFAULTS:
        monkeypatch.delenv(name, raising=False)
    t = datetime(2026, 11, 28, 17, 30, tzinfo=timezone.utc)  # 00:30 on 29/11 in +07:00
    public = ol.quota_counters(t, "h1", "public")
    judge = ol.quota_counters(t, "h1", "judge")
    assert [c.key for c in public] == ["quota#public#20261129#h1", "global#public#20261129", "lifetime#public"]
    assert [c.cap for c in public] == [10, 40, 500] and [c.cap for c in judge] == [60, 200, 1500]
    assert [c.error for c in public] == ["RATE_LIMITED", "DAILY_CAPACITY", "LIFETIME_CAPACITY"]
    assert [c.expires for c in public] == [True, True, False]
    assert not {c.key for c in public} & {c.key for c in judge}
    assert ol.quota_counters(t, "h2", "public")[0].key != public[0].key
    assert ol.counter_key(t) == "counter#20261129"


def test_deadlines_keep_the_request_under_25_seconds():
    total, reserve = config.TOTAL_BUDGET_MS, config.RESERVE_MS
    assert (total, reserve) == (24_000, 6_000) and total < 25_000
    # The reserve covers one write of 2 attempts x 3 s (connect 1 s + read 2 s).
    assert reserve >= 2 * 3_000
    assert ol.reader_wait_ms(0, reader_ms=15000, parallel_ms=4000) == 14000
    assert ol.reader_wait_ms(2500, reader_ms=15000, parallel_ms=4000) == 11500
    assert ol.reader_wait_ms(20000, reader_ms=15000, parallel_ms=4000) == 0
    assert ol.parallel_wait_ms(16000, parallel_ms=4000) == 2000
    assert ol.parallel_wait_ms(18500, parallel_ms=4000) == 0
    for elapsed in range(0, 25000, 250):
        r = ol.reader_wait_ms(elapsed, reader_ms=15000, parallel_ms=4000)
        p = ol.parallel_wait_ms(elapsed + r, parallel_ms=4000)
        assert elapsed + r + p + reserve <= max(total, elapsed + reserve)


def test_txn_marker_is_a_hash_of_the_normalized_code():
    a, b = ol.txn_marker_key("vm 2611 2986870"), ol.txn_marker_key("VM26112986870")
    assert a == b and a.startswith("txn#") and "VM" not in a


def test_seconds_until_vn_midnight():
    t = datetime(2026, 11, 28, 16, 59, 30, tzinfo=timezone.utc)  # 23:59:30 +07:00
    assert ol.seconds_until_vn_midnight(t) == 30
    t = datetime(2026, 11, 28, 17, 0, 0, tzinfo=timezone.utc)  # 00:00 +07:00
    assert ol.seconds_until_vn_midnight(t) == 86400


@given(st.dates(min_value=date(2020, 1, 1), max_value=date(2099, 12, 31)), st.integers(1, 9999))
def test_check_id_round_trip(day, counter):
    cid = ol.format_check_id(day, counter)
    assert ol.parse_check_id(cid) == (day, counter)


def test_check_id_rejects_bad_values():
    for bad in ("chk_20261128_0000", "chk_20261332_0001", "chk_2026112_0001", "x", None, "quota#x"):
        assert ol.parse_check_id(bad) is None
    with pytest.raises(ValueError):
        ol.format_check_id(date(2026, 1, 1), 10000)


def test_expiry_and_queue_rules():
    assert ol.is_expired(100, 100) and not ol.is_expired(101, 100)
    assert ol.is_queued("NOT_FOUND", []) and ol.is_queued("TAMPERED_SUSPECTED", [])
    assert not ol.is_queued("RECEIVED", ["TXN_ID_NOT_COMPARED"])
    assert ol.is_queued("RECEIVED", ["CONSISTENCY_VIOLATIONS_PRESENT"])


def test_synthetic_results_are_valid_layer_outputs():
    assert ol.valid_reader_output(ol.synthetic_reader())
    assert ol.valid_ledger_output(ol.synthetic_ledger())
    assert ol.valid_ledger_output(ol.no_seller_ledger())
    assert ol.valid_consistency_output(ol.synthetic_consistency())
    assert ol.no_seller_ledger()["ledger"]["status"] == "no_ledger"


def test_layer_validators_reject_interface_violations():
    reader = ol.synthetic_reader()
    assert not ol.valid_reader_output({**reader, "reader_status": "WEIRD"})
    assert not ol.valid_reader_output({k: v for k, v in reader.items() if k != "fields"})
    assert not ol.valid_ledger_output({"ledger": {}})
    assert not ol.valid_consistency_output(None)


def test_error_messages_are_vietnamese_and_neutral():
    for code in ol.ERROR_MESSAGES_VI:
        body = ol.error_body(code)
        assert list(body) == ["error_code", "message"]
        assert ol.message_ok(body["message"])
    assert "0 giờ" in ol.error_body("RATE_LIMITED")["message"]
    assert not ol.message_ok("Đây là bill giả")
    assert not ol.message_ok("x" * 161)


def test_check_item_has_no_urls_token_or_seller_id():
    r = build_safe_default_check_result(check_id="chk_20261128_0001", created_at="a", expires_at="b", demo=False)
    r["forensics"]["image_url"] = "https://example/presigned"
    item = ol.check_item(r, image_key="uploads/" + "A" * 22, owner_hash="h" * 64, seller_hash=None, created_s=1000)
    stored = json.loads(item["result_json"])
    assert stored["forensics"]["image_url"] is None
    assert item["expires_at"] == 1000 + 604800
    assert item["queued"] is True and item["queue_bucket"] == "Q" and item["queue_time"] == 1000
    assert "seller_hash" not in item
    assert r["forensics"]["image_url"] == "https://example/presigned"  # the response keeps it


def test_demo_hashes_match_the_demo_files():
    from pathlib import Path
    import hashlib

    import json

    demo = Path(__file__).resolve().parents[2] / "frontend" / "public" / "demo"
    scenarios = json.loads((demo / "demo.json").read_text(encoding="utf-8"))["scenarios"]
    cached = [s["file"] for s in scenarios if s.get("file") and not s.get("uncached")]
    uncached = [s["file"] for s in scenarios if s.get("uncached")]
    assert len(scenarios) == 8 and uncached == ["scenario5_forensics_hit.jpg"]
    assert {hashlib.sha256((demo / f).read_bytes()).hexdigest() for f in cached} == ol.DEMO_IMAGE_SHA256
    assert hashlib.sha256((demo / uncached[0]).read_bytes()).hexdigest() not in ol.DEMO_IMAGE_SHA256


def test_demo_cache_key_only_for_demo_images():
    sha = next(iter(ol.DEMO_IMAGE_SHA256))
    assert ol.demo_cache_key(sha, "s" * 64, "real_phone_screenshot").startswith("demo#")
    assert ol.demo_cache_key(sha, None, "document_scan") != ol.demo_cache_key(sha, "s" * 64, "document_scan")
    assert ol.demo_cache_key("0" * 64, "s" * 64, "real_phone_screenshot") is None
    assert ol.demo_cache_key("", None, "real_phone_screenshot") is None
