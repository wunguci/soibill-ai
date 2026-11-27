from soibill.ledger.loader import (
    RULE_DIGIT_RUN,
    RULE_LAST4,
    TTL_SECONDS,
    hash_txn_id,
    load_records,
    validate_record,
)

GOOD = {
    "seller_id": "shop_a",
    "txn_id": "VM26113054476",
    "amount_vnd": 136000,
    "datetime": "2026-11-30T14:51:51+07:00",
    "sender_name": "HO NGOC LONG",
    "receiver_account_last4": "0496",
    "brand": "vi_mau",
}


class FakeClient:
    def __init__(self):
        self.calls = []

    def batch_write_item(self, RequestItems):
        self.calls.append(RequestItems)
        return {"UnprocessedItems": {}}


def test_valid_record_passes():
    assert validate_record(GOOD) is None


def test_bad_last4_rejected_with_hash_not_value():
    err = validate_record({**GOOD, "receiver_account_last4": "04961"})
    assert err.rule == RULE_LAST4
    assert err.txn_id_hash == hash_txn_id(GOOD["txn_id"])
    assert GOOD["txn_id"] not in str(err)


def test_digit_run_in_other_attribute_rejected():
    err = validate_record({**GOOD, "sender_name": "A 123456789"})
    assert err.rule == RULE_DIGIT_RUN and err.attribute == "sender_name"


def test_load_continues_after_rejection_and_sets_ttl():
    bad = {**GOOD, "txn_id": "X1", "receiver_account_last4": "12"}
    client = FakeClient()
    rep = load_records([GOOD, bad, {**GOOD, "txn_id": "X2"}], client=client, table="T", now=1000)
    assert (rep.total, rep.valid, rep.rejected, rep.written) == (3, 2, 1, 2)
    items = client.calls[0]["T"]
    assert items[0]["PutRequest"]["Item"]["expires_at"] == {"N": str(1000 + TTL_SECONDS)}


def test_dry_run_writes_nothing():
    rep = load_records([GOOD], client=None, table=None, dry_run=True)
    assert rep.valid == 1 and rep.written == 0
