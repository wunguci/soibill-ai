"""Task 2.7: select_fuzzy_candidates và decide_status."""

from dataclasses import replace

from hypothesis import given, strategies as st

from soibill.bill_reader.models import Bbox, FIELD_KEYS, VerifiedField, unreadable_field
from soibill.ledger.ledger_client import LedgerEntry
from soibill.ledger.matcher import (
    decide_status,
    matched_on,
    mismatched_fields,
    select_fuzzy_candidates,
)
from soibill.ledger.result import check_detail, validate_reconcile_result

TOL, WIN = 300, 1800
E = LedgerEntry("s1", "VM26112900417", 50000, "2024-05-01T10:28:12+07:00",
                "Nguyễn Văn A", "6789", "vi_mau", 2_000_000_000)


def _r(v):
    return VerifiedField(v, 1, Bbox(1, 2, 3, 4), "READ")


def _fields(**kw):
    f = {k: unreadable_field() for k in FIELD_KEYS}
    f.update({k: _r(v) for k, v in kw.items()})
    return f


def _shape(d):
    """Dựng dict ReconcileResult và kiểm bằng validator của result.py."""
    res = {
        "ledger": {
            "status": d.status, "reason": d.reason, "txn_id": d.txn_id,
            "matched_on": matched_on(d.comparisons),
            "mismatched_fields": mismatched_fields(d.comparisons),
            "candidates_count": d.candidates_count, "detail": check_detail(d.detail),
        },
        "fields": [c.to_dict() for c in d.comparisons],
        "timings_ms": {"lookup": 0, "match": 0, "total": 0},
    }
    return validate_reconcile_result(res)


BILL = dict(amount_vnd="50000", datetime="2024-05-01T10:28:12+07:00")


def _decide(fields, entries=(E,), hit=None, **kw):
    d = decide_status(fields, exact_hit=hit, entries=entries, tolerance_s=TOL, window_s=WIN, **kw)
    _shape(d)
    return d


def test_exact_match_and_amount_mismatch():
    f = _fields(txn_id="vm 26112900417", **BILL, sender_name="Nguyen Van A.", receiver_account_last4="6789")
    d = _decide(f, hit=E)
    assert (d.status, d.candidates_count, d.txn_id) == ("match", 0, E.txn_id)
    assert matched_on(d.comparisons) == ["txn_id", "amount_vnd", "datetime", "sender_name", "receiver_account_last4"]
    f = _fields(txn_id=E.txn_id, **{**BILL, "amount_vnd": "500000"})
    d = _decide(f, hit=E)
    assert d.status == "mismatch" and "amount_vnd" in mismatched_fields(d.comparisons)


def test_exact_uses_tolerance_not_window():
    f = _fields(txn_id=E.txn_id, amount_vnd="50000", datetime="2024-05-01T10:40:00+07:00")
    assert _decide(f, hit=E).status == "mismatch"


def test_single_fuzzy_unreadable_txn_matches_with_window():
    f = _fields(amount_vnd="50000", datetime="2024-05-01T10:50:00+07:00")  # 21m48s
    d = _decide(f)
    assert (d.status, d.reason, d.candidates_count, d.txn_id) == ("match", "NONE", 1, E.txn_id)
    assert matched_on(d.comparisons) == ["amount_vnd", "datetime"]
    assert d.comparisons[0].ledger_check == "not_compared" and d.comparisons[0].ledger_value == E.txn_id
    assert mismatched_fields(d.comparisons) == []


def test_single_fuzzy_read_txn_absent_is_mismatch():
    f = _fields(txn_id="ZZ999", **BILL)
    d = _decide(f)
    assert d.status == "mismatch" and d.txn_id == E.txn_id and d.candidates_count == 1
    assert mismatched_fields(d.comparisons) == ["txn_id"]
    assert "txn_id" not in matched_on(d.comparisons)
    assert d.comparisons[0].ledger_value == E.txn_id


def test_zero_candidates_and_boundary():
    d = _decide(_fields(amount_vnd="50001", datetime=BILL["datetime"]))
    assert (d.status, d.reason) == ("not_found", "TXN_ID_ABSENT_FROM_LEDGER")
    assert d.detail == "No matching transaction found yet in the linked ledger"
    assert d.txn_id is None and all(c.ledger_check == "not_compared" and c.ledger_value is None for c in d.comparisons)
    assert len(select_fuzzy_candidates(_fields(amount_vnd="50000", datetime="2024-05-01T10:58:12+07:00"), [E], WIN)) == 1
    assert select_fuzzy_candidates(_fields(amount_vnd="50000", datetime="2024-05-01T10:58:13+07:00"), [E], WIN) == []


def test_ambiguous_capped():
    es = [replace(E, txn_id=f"T{i}") for i in range(25)]
    d = _decide(_fields(**BILL), entries=es)
    assert (d.status, d.reason, d.candidates_count, d.txn_id) == ("ambiguous", "MULTIPLE_CANDIDATES", 10, None)
    d = _decide(_fields(txn_id="NOPE", **BILL), entries=es[:2])
    assert d.status == "ambiguous" and d.candidates_count == 2


def test_no_ledger_and_insufficient():
    assert _decide(_fields(**BILL), entries=()).status == "no_ledger"
    d = _decide(_fields(amount_vnd="50000"))
    assert (d.status, d.reason, d.candidates_count) == ("not_found", "INSUFFICIENT_FIELDS", 0)
    assert "datetime" in d.detail and "txn_id" in d.detail
    d = _decide(_fields(amount_vnd="50000"), entries=())
    assert (d.status, d.reason) == ("no_ledger", "NONE")
    d = _decide(_fields(txn_id=E.txn_id, **BILL), reader_status="FAILED")
    assert (d.status, d.reason) == ("not_found", "INSUFFICIENT_FIELDS")


def test_read_txn_absent_with_unreadable_amount():
    d = _decide(_fields(txn_id="X1", datetime=BILL["datetime"]))
    assert (d.status, d.reason) == ("not_found", "TXN_ID_ABSENT_FROM_LEDGER")


def test_sender_filter_only_when_bill_name_nonempty():
    other = replace(E, sender_name="Tran Thi B")
    f = _fields(**BILL, sender_name="Nguyen Van A")
    assert select_fuzzy_candidates(f, [E, other], WIN) == [E]
    f = _fields(**BILL, sender_name="...")
    assert len(select_fuzzy_candidates(f, [E, other], WIN)) == 2
    f = _fields(**BILL, receiver_account_last4="1111")
    assert select_fuzzy_candidates(f, [E], WIN) == []


@given(st.lists(st.integers(0, 4000), min_size=0, max_size=6), st.integers(0, 2000), st.integers(0, 2000))
def test_monotonic_in_window(offsets, w1, w2):
    lo, hi = sorted((w1, w2))
    f = _fields(**BILL)
    es = [replace(E, txn_id=f"T{i}", datetime=f"2024-05-01T{3 + o // 3600:02d}:{(o % 3600) // 60:02d}:{o % 60:02d}+00:00")
          for i, o in enumerate(offsets)]
    a = select_fuzzy_candidates(f, es, lo)
    b = select_fuzzy_candidates(f, es, hi)
    assert all(x in b for x in a)
