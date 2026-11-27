"""Unit tests for aws/lambda/handler_consistency.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from soibill.bill_reader.models import FIELD_KEYS
from soibill.consistency import result as result_mod

_PATH = Path(__file__).resolve().parents[2] / "aws" / "lambda" / "handler_consistency.py"
_spec = importlib.util.spec_from_file_location("handler_consistency_under_test", _PATH)
handler_consistency = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = handler_consistency  # dataclasses needs the module registered
_spec.loader.exec_module(handler_consistency)

REQUEST_TIME = "2026-11-30T15:00:00+07:00"


def _event(reader_status="OK", **extra):
    values = {
        "app_name": "Ví Mẫu",
        "status_text": "Chuyển tiền thành công",
        "amount_vnd": "136000",
        "datetime": "2026-11-30T14:51:00+07:00",
        "sender_name": "HO NGOC L.",
        "receiver_name": "BANH MI BA LAN",
        "receiver_account_last4": "0496",
        "txn_id": "VM26113054476",
        "message": "CK tien vai",
    }
    fields = {
        k: {"value": values[k], "line_id": i, "bbox": [0, i * 10, 100, i * 10 + 9], "status": "READ"}
        for i, k in enumerate(FIELD_KEYS)
    }
    event = {
        "bill_reading": {
            "fields": fields,
            "ocr_lines": [],
            "image_size": {"width": 1000, "height": 2000},
            "reader_status": reader_status,
        },
        "request_time": REQUEST_TIME,
    }
    event.update(extra)
    return event


def _is_fixed(out, prefix):
    result_mod.validate_consistency_result(out)
    assert out["brand"] == "UNKNOWN"
    assert out["violations"] == [] and out["violation_count"] == 0
    assert all(r["applicable"] is False and r["detail"].startswith(prefix) for r in out["rules"])


def test_valid_input_returns_valid_result_with_timings():
    out = handler_consistency.handler(_event())
    result_mod.validate_consistency_result(out)
    assert len(out["rules"]) == 11
    assert set(out["timings_ms"]) == {"rules", "total"}
    json.dumps(out)


def test_reader_status_not_ok_treats_fields_unreadable():
    out = handler_consistency.handler(_event(reader_status="FAILED"))
    result_mod.validate_consistency_result(out)
    assert out["brand"] == "UNKNOWN"


def test_invalid_bill_reading():
    for bad in (None, "x", {}, {"fields": {}}):
        event = _event()
        event["bill_reading"] = bad
        _is_fixed(handler_consistency.handler(event), "INVALID_INPUT")
    event = _event()
    event["bill_reading"]["fields"]["txn_id"]["status"] = "WEIRD"
    _is_fixed(handler_consistency.handler(event), "INVALID_INPUT")
    _is_fixed(handler_consistency.handler("not a dict"), "INVALID_INPUT")


def test_invalid_request_time():
    for bad in ("yesterday", "2026-11-30T15:00:00", 12345):
        _is_fixed(handler_consistency.handler(_event(request_time=bad)), "INVALID_INPUT")


def test_non_object_optional_inputs_are_ignored():
    baseline = handler_consistency.handler(_event())
    out = handler_consistency.handler(_event(expected_receiver="x", font_features=[1, 2]))
    result_mod.validate_consistency_result(out)
    assert out["rules"] == baseline["rules"]


def test_internal_error_from_patched_evaluate(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(handler_consistency.rules, "evaluate", boom)
    out = handler_consistency.handler(_event())
    _is_fixed(out, "INTERNAL_ERROR")
    assert "secret" not in json.dumps(out)


def test_cold_start_logged_once(monkeypatch):
    calls = []
    monkeypatch.setattr(handler_consistency, "_log", lambda level, msg, **kw: calls.append((msg, kw)))
    monkeypatch.setattr(handler_consistency, "_COLD", True)
    handler_consistency.handler(_event())
    handler_consistency.handler(_event())
    flags = [kw["cold_start"] for msg, kw in calls if msg == "invocation"]
    assert flags == [True, False]
