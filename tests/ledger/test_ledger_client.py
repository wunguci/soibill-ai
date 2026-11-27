"""Kiểm tra nhanh Ledger_Client với client giả (không dùng boto3)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from soibill.ledger import ledger_client as lc

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
FUTURE = int(NOW.timestamp()) + 1000


def av(seller="s1", txn="TX1", amount="50000", expires=FUTURE, last4="6789", **over):
    item = {
        "seller_id": {"S": seller},
        "txn_id": {"S": txn},
        "amount_vnd": {"N": amount},
        "datetime": {"S": "2025-12-31T10:00:00+07:00"},
        "sender_name": {"S": "NGUYEN VAN A"},
        "receiver_account_last4": {"S": last4},
        "brand": {"S": "vi_mau"},
        "expires_at": {"N": str(expires)},
    }
    item.update(over)
    return item


class Fake:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def _next(self):
        self.calls += 1
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def get_item(self, **kw):
        return self._next()

    def query(self, **kw):
        return self._next()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("LEDGER_TABLE", "t")
    lc.set_client(None)


def test_exact_hit_and_miss():
    c = Fake({"Item": av()}, {})
    hit = lc.exact_lookup("s1", "TX1", NOW, budget_ms=lc.Budget(), client=c)
    assert isinstance(hit, lc.LedgerEntry) and hit.amount_vnd == 50000
    assert lc.exact_lookup("s1", "TX1", NOW, budget_ms=lc.Budget(), client=c) is None


def test_exact_expired_is_absent_and_invalid_is_error():
    c = Fake({"Item": av(expires=int(NOW.timestamp()))}, {"Item": av(last4="12345")})
    assert lc.exact_lookup("s1", "TX1", NOW, budget_ms=lc.Budget(), client=c) is None
    r = lc.exact_lookup("s1", "TX1", NOW, budget_ms=lc.Budget(), client=c)
    assert r is lc.LedgerClientError.ENTRY_INVALID


def test_one_retry_then_success_and_double_failure():
    b = lc.Budget()
    c = Fake(RuntimeError("x"), {"Item": av()})
    assert isinstance(lc.exact_lookup("s1", "TX1", NOW, budget_ms=b, client=c), lc.LedgerEntry)
    assert c.calls == 2 and b.calls == 2
    c2 = Fake(RuntimeError("x"), RuntimeError("y"))
    r = lc.exact_lookup("s1", "TX1", NOW, budget_ms=lc.Budget(), client=c2)
    assert r is lc.LedgerClientError.DYNAMODB_UNAVAILABLE and c2.calls == 2


def test_query_filters_expired_and_invalid():
    c = Fake({"Items": [av(txn="A"), av(txn="B", expires=1), av(txn="C", amount="0")]})
    out = lc.query_seller("s1", NOW, budget_ms=lc.Budget(), client=c)
    assert [e.txn_id for e in out] == ["A"]


def test_query_truncated_is_unavailable():
    c = Fake({"Items": [av()], "LastEvaluatedKey": {"seller_id": {"S": "s1"}}})
    r = lc.query_seller("s1", NOW, budget_ms=lc.Budget(), client=c)
    assert r is lc.LedgerClientError.DYNAMODB_UNAVAILABLE and c.calls == 1


def test_budget_exhausted_blocks_calls():
    t = [0.0]
    b = lc.Budget(clock=lambda: t[0])
    t[0] = 600.0
    c = Fake({"Item": av()})
    r = lc.exact_lookup("s1", "TX1", NOW, budget_ms=b, client=c)
    assert r is lc.LedgerClientError.DYNAMODB_UNAVAILABLE and c.calls == 0


def test_call_cap_is_four():
    b = lc.Budget()
    c = Fake(RuntimeError("1"), RuntimeError("2"), RuntimeError("3"), RuntimeError("4"), {"Items": []})
    assert lc.exact_lookup("s1", "T", NOW, budget_ms=b, client=c) is lc.LedgerClientError.DYNAMODB_UNAVAILABLE
    assert lc.query_seller("s1", NOW, budget_ms=b, client=c) is lc.LedgerClientError.DYNAMODB_UNAVAILABLE
    assert c.calls == 4


def test_error_log_has_class_and_elapsed_only(caplog):
    caplog.set_level("WARNING", logger=lc.log.name)
    lc.log.propagate = True
    try:
        c = Fake(ValueError("secret-seller"), ValueError("secret-seller"))
        lc.exact_lookup("secret-seller", "TX1", NOW, budget_ms=lc.Budget(), client=c)
    finally:
        lc.log.propagate = False
    recs = [r for r in caplog.records if r.getMessage() == "dynamodb_error"]
    assert recs
    assert all(r.error_class == "ValueError" and isinstance(r.elapsed_ms, int) for r in recs)
    assert "secret-seller" not in " ".join(str(r.__dict__) for r in recs)
