"""Unit tests for aws/lambda/handler_ledger.py with a fake DynamoDB client."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from soibill.bill_reader.models import FIELD_KEYS
from soibill.ledger import ledger_client

_PATH = Path(__file__).resolve().parents[2] / "aws" / "lambda" / "handler_ledger.py"
_spec = importlib.util.spec_from_file_location("handler_ledger_under_test", _PATH)
handler_ledger = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = handler_ledger  # dataclasses needs the module registered
_spec.loader.exec_module(handler_ledger)

SELLER = "shop_secret_seller"
REQUEST_TIME = "2026-11-30T15:00:00+07:00"
FAR_FUTURE = 4_102_444_800  # 2100-01-01


def _item(txn_id="VM26113054476", amount=136000, dt="2026-11-30T14:51:51+07:00"):
    return {
        "seller_id": {"S": SELLER},
        "txn_id": {"S": txn_id},
        "amount_vnd": {"N": str(amount)},
        "datetime": {"S": dt},
        "sender_name": {"S": "HO NGOC LONG"},
        "receiver_account_last4": {"S": "0496"},
        "brand": {"S": "vi_mau"},
        "expires_at": {"N": str(FAR_FUTURE)},
    }


class FakeDynamo:
    def __init__(self, items=(), error=None):
        self.items = list(items)
        self.error = error
        self.calls = 0

    def get_item(self, TableName, Key, ConsistentRead=False):
        self.calls += 1
        if self.error:
            raise self.error
        for it in self.items:
            if it["seller_id"] == Key["seller_id"] and it["txn_id"] == Key["txn_id"]:
                return {"Item": it}
        return {}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ConsistentRead=False):
        self.calls += 1
        if self.error:
            raise self.error
        sid = ExpressionAttributeValues[":s"]
        return {"Items": [it for it in self.items if it["seller_id"] == sid]}


def _event(txn_id="VM26113054476", amount="136000"):
    values = {
        "app_name": "Ví Mẫu",
        "status_text": "Chuyển tiền thành công",
        "amount_vnd": amount,
        "datetime": "2026-11-30T14:51:00+07:00",
        "sender_name": "HO NGOC L.",
        "receiver_name": "BANH MI BA LAN",
        "receiver_account_last4": "0496",
        "txn_id": txn_id,
        "message": "CK tien vai",
    }
    fields = {
        k: {"value": values[k], "line_id": i, "bbox": [0, i * 10, 100, i * 10 + 9], "status": "READ"}
        for i, k in enumerate(FIELD_KEYS)
    }
    return {
        "bill_reading": {"fields": fields, "reader_status": "OK"},
        "seller_id": SELLER,
        "request_time": REQUEST_TIME,
    }


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("LEDGER_TABLE", "test-ledger")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    yield
    ledger_client.set_client(None)


def _run(fake, event):
    ledger_client.set_client(fake)
    return handler_ledger.handler(event)


def test_match():
    out = _run(FakeDynamo([_item()]), _event())
    assert out["ledger"]["status"] == "match"
    assert out["ledger"]["mismatched_fields"] == []


def test_amount_mismatch():
    out = _run(FakeDynamo([_item(amount=136000)]), _event(amount="936000"))
    assert out["ledger"]["status"] == "mismatch"
    assert "amount_vnd" in out["ledger"]["mismatched_fields"]


def test_not_found():
    out = _run(FakeDynamo([_item(txn_id="VM26110100001", amount=5, dt="2026-11-01T10:00:00+07:00")]), _event())
    assert out["ledger"]["status"] == "not_found"


def test_no_ledger():
    out = _run(FakeDynamo([]), _event())
    assert out["ledger"]["status"] == "no_ledger"


def test_dynamodb_error_is_unavailable():
    fake = FakeDynamo([_item()], error=RuntimeError("boom"))
    out = _run(fake, _event())
    assert out["ledger"]["status"] == "unavailable"
    assert out["ledger"]["reason"] != "TXN_ID_ABSENT_FROM_LEDGER"


def test_missing_table_env_makes_no_call(monkeypatch):
    monkeypatch.delenv("LEDGER_TABLE")
    fake = FakeDynamo([_item()])
    out = _run(fake, _event())
    assert out["ledger"]["status"] == "unavailable"
    assert fake.calls == 0


@pytest.mark.parametrize("fake_items", [[_item()], []])
def test_result_never_contains_seller_id(fake_items):
    out = _run(FakeDynamo(fake_items), _event())
    assert SELLER not in json.dumps(out, ensure_ascii=False)
