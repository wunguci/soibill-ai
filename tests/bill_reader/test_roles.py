"""Role check of sender/receiver names against label lines (task 11.3)."""

from __future__ import annotations

from soibill.bill_reader.models import (
    FIELD_STATUS_READ,
    FIELD_STATUS_UNREADABLE,
    Bbox,
    ExtractedField,
    OcrLine,
)
from soibill.bill_reader.verifier import verify_all


def _lines(texts: list[str]) -> list[OcrLine]:
    return [
        OcrLine(i, t, Bbox(0, i * 20, 100, i * 20 + 15), 0.9) for i, t in enumerate(texts)
    ]


def test_swap_when_both_under_opposite_labels():
    texts = ["Ví Mẫu", "Nguròi nhân", "CO HANH VAI", "Tù", "NGUYEN VAN AN"]
    # model put the shop (receiver) in sender_name and the sender in receiver_name
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 2),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 4),
    }
    lines = _lines(texts)
    res = verify_all(fields, lines)
    assert res["receiver_name"].value == "CO HANH VAI"
    assert res["receiver_name"].line_id == 2
    assert res["receiver_name"].bbox == lines[2].bbox
    assert res["sender_name"].value == "NGUYEN VAN AN"
    assert res["sender_name"].line_id == 4
    assert res["sender_name"].bbox == lines[4].bbox


def test_one_wrong_becomes_unreadable():
    texts = ["Ngân hàng Sen", "Người nhận", "CO HANH VAI", "Từ", "NGUYEN VAN AN"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 2),
        "receiver_name": ExtractedField("KHAC", 5),
    }
    lines = _lines(texts + ["KHAC"])
    res = verify_all(fields, lines)
    assert res["sender_name"].status == FIELD_STATUS_UNREADABLE
    assert res["sender_name"].value is None
    assert res["sender_name"].line_id is None and res["sender_name"].bbox is None
    assert res["receiver_name"].value == "KHAC"


def test_no_label_unchanged():
    texts = ["Ngân hàng Lúa", "CO HANH VAI", "NGUYEN VAN AN"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 1),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 2),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "CO HANH VAI"
    assert res["receiver_name"].value == "NGUYEN VAN AN"
    assert res["sender_name"].status == FIELD_STATUS_READ


def test_correct_roles_unchanged():
    texts = ["Ví Mẫu", "Từ", "NGUYEN VAN AN", "Người nhận", "CO HANH VAI"]
    fields = {
        "sender_name": ExtractedField("NGUYEN VAN AN", 2),
        "receiver_name": ExtractedField("CO HANH VAI", 4),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "NGUYEN VAN AN"
    assert res["sender_name"].line_id == 2
    assert res["receiver_name"].value == "CO HANH VAI"


def test_same_line_label_and_ocr_variant():
    texts = ["Ví Mẫu", "Nguroi nhan: CO HANH VAI", "Tu: NGUYEN VAN AN"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 1),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 2),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "NGUYEN VAN AN"
    assert res["receiver_name"].value == "CO HANH VAI"


def test_similar_words_are_not_labels():
    texts = ["Ví Mẫu", "Tuan", "NGUYEN VAN AN", "Dendi", "CO HANH VAI"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 4),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 2),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "CO HANH VAI"
    assert res["receiver_name"].value == "NGUYEN VAN AN"


def test_truncated_ocr_labels_are_recognised():
    # Label variants from the val run, masked: dropped vowels, cut-off "Ten nguoi thu".
    for sender_label, receiver_label in [
        ("Nguòi chuyn", "Tên nguòi thu"),
        ("Nguòi chuyën", "Tên nguòi thu huδng"),
        ("Ngui chuyn", "Tên nguòi thu huông"),
        ("Nguòi chuyên", "Tên nguòi thy huöng"),
    ]:
        texts = ["Ngân hàng Sen", receiver_label, "M*** P***", sender_label, "D*** T***"]
        fields = {
            "sender_name": ExtractedField("M*** P***", 2),
            "receiver_name": ExtractedField("D*** T***", 4),
        }
        res = verify_all(fields, _lines(texts))
        assert res["sender_name"].value == "D*** T***", sender_label
        assert res["receiver_name"].value == "M*** P***", receiver_label


def test_vi_mau_receiver_label_missing_vowel():
    texts = ["Ví Mẫu", "Nguòi nhn", "CO HANH VAI", "Tù", "NGUYEN VAN AN"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 2),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 4),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "NGUYEN VAN AN"
    assert res["receiver_name"].value == "CO HANH VAI"


def test_wrong_name_moves_when_other_field_unreadable():
    texts = ["Ngân hàng Sen", "Tên nguòi thu", "M*** P***", "Nguòi chuyn", "D*** T***"]
    fields = {
        "sender_name": ExtractedField("M*** P***", 2),
        "receiver_name": ExtractedField(None, None),
    }
    lines = _lines(texts)
    res = verify_all(fields, lines)
    assert res["receiver_name"].status == FIELD_STATUS_READ
    assert res["receiver_name"].value == "M*** P***"
    assert res["receiver_name"].line_id == 2
    assert res["receiver_name"].bbox == lines[2].bbox
    assert res["sender_name"].status == FIELD_STATUS_UNREADABLE


def test_same_value_in_both_fields_keeps_supported_role():
    texts = ["Ngân hàng Sen", "Tên nguòi thu", "M*** P***"]
    fields = {
        "sender_name": ExtractedField("M*** P***", 2),
        "receiver_name": ExtractedField("M*** P***", 2),
    }
    res = verify_all(fields, _lines(texts))
    assert res["receiver_name"].value == "M*** P***"
    assert res["sender_name"].status == FIELD_STATUS_UNREADABLE


def test_names_that_resemble_labels_are_not_labels():
    # "NGO NGOC TRANG" has the skeleton shape of "Nguoi nhan" but is a name.
    texts = ["Ví Mẫu", "NGO NGOC TRANG", "CO HANH VAI", "Ten", "NGUYEN VAN AN"]
    fields = {
        "sender_name": ExtractedField("CO HANH VAI", 2),
        "receiver_name": ExtractedField("NGUYEN VAN AN", 4),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].value == "CO HANH VAI"
    assert res["receiver_name"].value == "NGUYEN VAN AN"