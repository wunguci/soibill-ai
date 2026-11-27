from soibill.ledger.evaluation.baseline import baseline_txn_id_only

LEDGER = [
    {"seller_id": "S1", "txn_id": "ABC123", "amount_vnd": 100},
    {"seller_id": "S2", "txn_id": "ZZZ999", "amount_vnd": 5},
]


def _reading(txn, status="READ", amount="999999"):
    return {
        "fields": {
            "txn_id": {"status": status, "value": txn},
            "amount_vnd": {"status": "READ", "value": amount},
        }
    }


def test_match_ignores_other_fields_and_normalizes():
    assert baseline_txn_id_only(_reading("abc 123"), LEDGER, "S1") == "match"


def test_not_found_other_seller_or_absent():
    assert baseline_txn_id_only(_reading("ZZZ999"), LEDGER, "S1") == "not_found"
    assert baseline_txn_id_only(_reading("NOPE"), LEDGER, "S1") == "not_found"


def test_unreadable_txn_id_is_not_found():
    assert baseline_txn_id_only(_reading(None, "UNREADABLE"), LEDGER, "S1") == "not_found"
