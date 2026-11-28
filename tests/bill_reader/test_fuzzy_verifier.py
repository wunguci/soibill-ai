"""Task 15.4: tolerant verification for app_name and status_text only."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from soibill.bill_reader.models import (
    FIELD_STATUS_READ,
    FIELD_STATUS_UNREADABLE,
    Bbox,
    ExtractedField,
    OcrLine,
    VerifiedField,
)
from soibill.bill_reader.verifier import verify_field
from soibill.consistency.rules import detect_brand


def _line(text: str) -> dict[int, OcrLine]:
    return {3: OcrLine(3, text, Bbox(0, 0, 100, 20), 0.9)}


def test_app_name_damaged_line_becomes_line_text_verbatim():
    out = verify_field("app_name", ExtractedField("Ví Mẫu", 3), _line("Ví Mu"))
    assert out.status == FIELD_STATUS_READ
    assert out.value == "Ví Mu"
    assert out.line_id == 3


def test_status_text_damaged_line_becomes_line_text_verbatim():
    out = verify_field(
        "status_text", ExtractedField("Chuyển tiền thành công", 3), _line("Chuyên tiën thành công")
    )
    assert out.status == FIELD_STATUS_READ
    assert out.value == "Chuyên tiën thành công"


def test_exact_substring_keeps_model_value():
    out = verify_field("app_name", ExtractedField("Ví", 3), _line("Ví Mẫu"))
    assert out.value == "Ví"


def test_dissimilar_value_still_unreadable():
    out = verify_field("app_name", ExtractedField("Ngân hàng Sen", 3), _line("Ví Mu"))
    assert out.status == FIELD_STATUS_UNREADABLE


def test_other_keys_stay_exact():
    cases = {
        "amount_vnd": ("944000", "944 001"),
        "txn_id": ("VM26112884803", "VM26112884808"),
        "receiver_name": ("TAP HOA THU TRANG", "TAP HOA THU TRANH"),
        "sender_name": ("LE THI T.", "LE THI H."),
        "receiver_account_last4": ("8938", "8939"),
        "message": ("gui tien hang", "gui tien hanh"),
    }
    for key, (value, text) in cases.items():
        out = verify_field(key, ExtractedField(value, 3), _line(text))
        assert out.status == FIELD_STATUS_UNREADABLE, key


def test_detect_brand_damaged_names():
    def vf(v):
        return VerifiedField(value=v, line_id=1, bbox=None, status=FIELD_STATUS_READ)

    assert detect_brand(vf("Ví Mu")) == "vi_mau"
    assert detect_brand(vf("Ví Mãu")) == "vi_mau"
    assert detect_brand(vf("Ngan hang Sen")) == "ngan_hang_sen"
    assert detect_brand(vf("Ngân hàng Lúa")) == "ngan_hang_lua"
    assert detect_brand(vf("Ngan hang Se")) == "ngan_hang_sen"
    assert detect_brand(vf("Ví Mẫus")) == "UNKNOWN"
    assert detect_brand(vf("Xin chao")) == "UNKNOWN"
    assert detect_brand(vf("NGO HOANG N.")) == "UNKNOWN"


_text = st.text(
    alphabet=st.sampled_from(list("Ví Mu MauChyentinhgôp ")), min_size=1, max_size=24
).filter(lambda s: s.strip() != "")


@settings(max_examples=100, deadline=None)
@given(value=_text, line=_text, key=st.sampled_from(["app_name", "status_text"]))
def test_read_value_is_substring_of_cited_line(value, line, key):
    """Property 1: a READ string value is always a substring of its cited OCR line."""
    out = verify_field(key, ExtractedField(value, 3), _line(line))
    if out.status == FIELD_STATUS_READ:
        assert " ".join(out.value.split()) in " ".join(line.split())
