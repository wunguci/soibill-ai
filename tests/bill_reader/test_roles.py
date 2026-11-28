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
        "receiver_name": ExtractedField(None, None),
    }
    res = verify_all(fields, _lines(texts))
    assert res["sender_name"].status == FIELD_STATUS_UNREADABLE
    assert res["sender_name"].value is None
    assert res["sender_name"].line_id is None and res["sender_name"].bbox is None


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
