"""Task 2.6: so sánh trường và build_field_comparisons."""

from hypothesis import given, strategies as st

from soibill.bill_reader.models import Bbox, FIELD_KEYS, VerifiedField, unreadable_field
from soibill.ledger.ledger_client import LedgerEntry
from soibill.ledger.matcher import (
    COMPARED_FIELDS,
    build_field_comparisons,
    compare_amount,
    compare_datetime,
    compare_last4,
    compare_sender_name,
    matched_on,
    mismatched_fields,
)

ENTRY = LedgerEntry(
    seller_id="s1",
    txn_id="VM26112900417",
    amount_vnd=50000,
    datetime="2024-05-01T03:28:12+00:00",
    sender_name="Nguyễn Văn A",
    receiver_account_last4="6789",
    brand="vi_mau",
    expires_at=2_000_000_000,
)


def _read(value, line_id=1, bbox=(1, 2, 3, 4)):
    return VerifiedField(value, line_id, Bbox(*bbox), "READ")


def _fields(**kw):
    f = {k: unreadable_field() for k in FIELD_KEYS}
    f.update(kw)
    return f


def test_amount():
    assert compare_amount("050000", 50000) == "match"
    assert compare_amount("500000", 50000) == "mismatch"
    assert compare_amount("50.000", 50000) == "mismatch"
    assert compare_amount("", 0) == "mismatch"
    assert compare_amount("9" * 5000, 1) == "mismatch"
    assert compare_amount("5\n", 5) == "mismatch"
    assert compare_amount(None, 5) == "not_compared"


def test_datetime_boundary_and_zone():
    base = "2024-05-01T10:28:12+07:00"
    assert compare_datetime("2024-05-01T10:33:12+07:00", base, 300) == "match"
    assert compare_datetime("2024-05-01T10:33:13+07:00", base, 300) == "mismatch"
    assert compare_datetime("2024-05-01T03:28:12.900Z", base, 0) == "match"
    assert compare_datetime("2024-05-01T10:28:12", base, 300) == "mismatch"
    assert compare_datetime("hôm qua", base, 300) == "mismatch"
    assert compare_datetime(None, base, 300) == "not_compared"


def test_sender_and_last4():
    assert compare_sender_name("NGUYEN VAN A.", "Nguyễn Văn A") == "match"
    assert compare_sender_name("Tran B", "Nguyễn Văn A") == "mismatch"
    assert compare_sender_name("...", "Nguyễn Văn A") == "not_compared"
    assert compare_sender_name("A", "") == "not_compared"
    assert compare_last4("6789", "6789") == "match"
    assert compare_last4("6788", "6789") == "mismatch"
    assert compare_last4("67890", "6789") == "mismatch"
    assert compare_last4("678", "6789") == "mismatch"


def test_build_exact_hit_amount_mismatch():
    fields = _fields(
        txn_id=_read(" vm26112900417 ", 8),
        amount_vnd=_read("500000", 5),
        datetime=_read("2024-05-01T10:30:00+07:00", 1),
        receiver_account_last4=_read("6789", 7),
    )
    comps = build_field_comparisons(fields, ENTRY, 300)
    assert [c.name for c in comps] == list(COMPARED_FIELDS)
    by = {c.name: c for c in comps}
    assert by["amount_vnd"].value == "500000" and by["amount_vnd"].line_id == 5
    assert by["amount_vnd"].bbox == [1, 2, 3, 4]
    assert by["amount_vnd"].ledger_value == "50000"
    assert by["datetime"].ledger_value == "2024-05-01T10:28:12+07:00"
    assert by["datetime"].ledger_check == "match"
    sender = by["sender_name"]
    assert (sender.value, sender.line_id, sender.bbox) == (None, None, None)
    assert sender.ledger_value == "Nguyễn Văn A" and sender.ledger_check == "not_compared"
    assert all(c.ledger_value is not None for c in comps)
    assert matched_on(comps) == ["txn_id", "datetime", "receiver_account_last4"]
    assert mismatched_fields(comps) == ["amount_vnd"]


def test_build_txn_id_mismatch_and_no_entry():
    comps = build_field_comparisons(_fields(txn_id=_read("OTHER1")), ENTRY, 1800)
    assert comps[0].ledger_check == "mismatch"
    comps = build_field_comparisons(_fields(amount_vnd=_read("1")), None, 300)
    assert len(comps) == 5
    assert all(c.ledger_value is None and c.ledger_check == "not_compared" for c in comps)
    assert comps[1].value == "1"


@given(st.lists(st.sampled_from(["match", "mismatch", "not_compared"]), min_size=5, max_size=5))
def test_lists_disjoint_and_ordered(checks):
    from soibill.ledger.matcher import FieldComparison

    comps = [FieldComparison(n, None, None, None, None, c) for n, c in zip(COMPARED_FIELDS, checks)]
    m, x = matched_on(comps), mismatched_fields(comps)
    assert not set(m) & set(x)
    assert m == [n for n in COMPARED_FIELDS if n in m]
