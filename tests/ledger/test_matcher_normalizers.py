"""Kiểm thử normalizer và names_compatible (task 2.1; yêu cầu 3.1-3.4, 3.8, 3.9)."""

from hypothesis import given, settings, strategies as st

from soibill.ledger.matcher import names_compatible, normalize_name, normalize_txn_id


def test_txn_id_strips_unicode_whitespace_and_uppercases():
    assert normalize_txn_id(" ab 12\u00a0c\u3000d\n") == "AB12CD"
    assert normalize_txn_id(" \t ") == ""


def test_name_normalization():
    assert normalize_name("  Hồ  Ngọc  Long. ") == "HO NGOC LONG"
    assert normalize_name("Ngọc-Long") == "NGOCLONG"
    assert normalize_name("Đặng Đức") == "DANG DUC"
    assert normalize_name("...") == ""


def test_initial_prefix_with_period_is_compatible():
    a, b = normalize_name("NGUYEN VAN A."), normalize_name("NGUYEN VAN AN")
    assert names_compatible(a, b) and names_compatible(b, a)
    assert names_compatible(normalize_name("PHAM MINH K."), "PHAM MINH KHOA")


def test_different_word_count_or_word_not_prefix():
    assert not names_compatible("NGUYEN VAN", "NGUYEN VAN A")
    assert not names_compatible("NGUYEN VAN A", "NGUYEN VAN B")
    assert not names_compatible("AN NGUYEN", "NGUYEN AN")


def test_empty_names_not_comparable():
    assert not names_compatible("", "")
    assert not names_compatible("", "HO NGOC LONG")


@settings(max_examples=200)
@given(st.text(max_size=200))
def test_normalizers_idempotent(s):
    assert normalize_txn_id(normalize_txn_id(s)) == normalize_txn_id(s)
    assert normalize_name(normalize_name(s)) == normalize_name(s)


@settings(max_examples=200)
@given(st.text(max_size=40), st.text(max_size=40))
def test_names_compatible_symmetric(a, b):
    a, b = normalize_name(a), normalize_name(b)
    assert names_compatible(a, b) == names_compatible(b, a)
