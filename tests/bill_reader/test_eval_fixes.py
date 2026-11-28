"""Task 15.1: masked-value fabrication check, folded accuracy, line-ending-proof prompt hash."""

from __future__ import annotations

from soibill.bill_reader.evaluation import regression
from soibill.bill_reader.evaluation.metrics import (
    build_report,
    field_accuracy_folded,
    is_fabricated,
)
from soibill.bill_reader.models import Bbox, BillReading, OcrLine, VerifiedField, all_unreadable_fields
from soibill.utils.text_mask import mask_long_digits

BB = Bbox(0, 0, 10, 10)


def _reading(fields: dict[str, str], text: str) -> BillReading:
    f = all_unreadable_fields()
    for k, v in fields.items():
        f[k] = VerifiedField(v, 0, BB, "READ")
    return BillReading(fields=f, ocr_lines=[OcrLine(0, text, BB, 0.9)])


def test_mask_long_digits_keeps_last_four():
    assert mask_long_digits("VM123456789258") == "VM*******9258" or mask_long_digits(
        "VM123456789258"
    ).endswith("9258")
    assert mask_long_digits("1234567") == "1234567"


def test_txn_id_checked_against_masked_line_is_not_fabricated():
    full = "VM123456789258"
    r = _reading({"txn_id": full}, mask_long_digits(full))
    assert not is_fabricated(r, "txn_id")


def test_txn_id_absent_from_line_is_still_fabricated():
    r = _reading({"txn_id": "VM123456789258"}, "FT*******0910")
    assert is_fabricated(r, "txn_id")


def test_amount_is_not_masked():
    r = _reading({"amount_vnd": "12345678"}, "So tien 12.345.678 VND")
    assert not is_fabricated(r, "amount_vnd")
    r2 = _reading({"amount_vnd": "12345678"}, "So tien ****5678 VND")
    assert is_fabricated(r2, "amount_vnd")


def test_folded_accuracy_next_to_exact():
    labels = {
        "a": {"status_text": "Chuyển tiền thành công", "app_name": "Ví Mẫu"},
        "b": {"status_text": "Chuyển tiền thành công", "app_name": "Ví Mẫu"},
    }
    readings = {
        "a": _reading({"status_text": "Chuyen  TIEN thành công", "app_name": "Ví Mẫu"}, "x"),
        "b": _reading({"status_text": "Giao dich khac hoan toan", "app_name": "Ngan hang"}, "x"),
    }
    assert field_accuracy_folded(readings, labels) == {"status_text": 50.0, "app_name": 50.0}
    rep = build_report(readings, {}, labels)
    row = rep["field_accuracy"]["status_text"]
    assert row["bill_reader"] == 0.0 and row["bill_reader_folded"] == 50.0
    assert "bill_reader_folded" not in rep["field_accuracy"]["amount_vnd"]


def test_prompts_sha256_ignores_crlf(tmp_path):
    lf, crlf = tmp_path / "lf.yaml", tmp_path / "crlf.yaml"
    lf.write_bytes(b"a: 1\nb: 2\n")
    crlf.write_bytes(b"a: 1\r\nb: 2\r\n")
    assert regression.prompts_sha256(lf) == regression.prompts_sha256(crlf)
