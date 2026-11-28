from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from soibill.bill_reader.models import FIELD_KEYS, BillReading, Bbox, ImageSize, OcrLine, VerifiedField
from soibill.consistency import rules
from soibill.consistency.result import validate_consistency_result
from soibill.consistency.rules import RULE_IDS, detect_brand, evaluate

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)
W, H = 1000, 2000


def rf(value, bbox=(100, 500, 300, 560), line_id=None):
    return VerifiedField(value, line_id, Bbox(*bbox), "READ")


def unreadable():
    return VerifiedField(None, None, None, "UNREADABLE")


def bill(**over):
    fields = {k: unreadable() for k in FIELD_KEYS}
    fields.update(
        app_name=rf("Ví Mẫu", (200, 250, 340, 300)),
        status_text=rf("Chuyển tiền thành công", (250, 360, 750, 420)),
        amount_vnd=rf("136000", (300, 440, 700, 540), line_id=3),
        datetime=rf("2026-11-30T14:51:00+07:00", (600, 880, 900, 930)),
        txn_id=rf("VM26113054476", (630, 980, 900, 1030)),
        receiver_name=rf("BANH MI BA LAN", (570, 600, 900, 640)),
    )
    fields.update(over.pop("fields", {}))
    return BillReading(
        fields=fields,
        ocr_lines=over.pop("ocr_lines", []),
        image_size=over.pop("image_size", ImageSize(W, H)),
        **over,
    )


def by_rule(res):
    return {r["rule"]: r for r in res["rules"]}


def test_detect_brand():
    assert detect_brand(rf("Ví Mẫu")) == "vi_mau"
    assert detect_brand(rf("  ngân  HÀNG sen ")) == "ngan_hang_sen"
    assert detect_brand(rf("Ngân hàng Lúa")) == "ngan_hang_lua"
    assert detect_brand(rf("Ví Mẫu Ngân hàng Sen")) == "UNKNOWN"
    assert detect_brand(rf("Ví Mẫus")) == "UNKNOWN"
    assert detect_brand(rf("")) == "UNKNOWN"
    assert detect_brand(unreadable()) == "UNKNOWN"


def test_templates_load_and_cache():
    for brand in rules.BRAND_NAMES:
        assert rules._load_template(brand) is not None
        assert rules._load_template(brand) is rules._load_template(brand)
    assert rules._load_template("nope") is None


def test_broken_template_gives_none(monkeypatch, tmp_path):
    (tmp_path / "vi_mau.yaml").write_text("brand: vi_mau\ntxn_id_pattern: '('\n", encoding="utf-8")
    monkeypatch.setattr(rules, "_TEMPLATE_DIR", tmp_path)
    monkeypatch.setattr(rules, "_TEMPLATE_CACHE", {})
    assert rules._load_template("vi_mau") is None
    res = evaluate(bill(), request_time=NOW, layout_limit=0.2)
    assert res["brand"] == "UNKNOWN"
    assert by_rule(res)["brand_known"]["passed"] is False


def test_genuine_all_rules_shape_and_passes():
    res = validate_consistency_result(evaluate(bill(), request_time=NOW, layout_limit=0.2))
    assert [r["rule"] for r in res["rules"]] == list(RULE_IDS)
    r = by_rule(res)
    assert res["brand"] == "vi_mau"
    assert r["brand_known"]["passed"] is True
    assert r["txn_id_format"]["passed"] is True
    assert r["txn_id_date_matches_datetime"]["passed"] is True
    assert r["status_text_expected"]["passed"] is True
    assert r["datetime_plausible"]["passed"] is True
    assert r["amount_format"]["applicable"] is False  # no OCR line
    assert res["layout_distance"] is not None
    assert r["layout_distance_within_limit"]["applicable"] is True


def test_layout_limit_unset_is_not_applicable():
    res = evaluate(bill(), request_time=NOW, layout_limit=None)
    r = by_rule(res)["layout_distance_within_limit"]
    assert (r["applicable"], r["passed"]) == (False, None)
    assert r["detail"].startswith("layout_limit_unset")
    assert res["layout_distance"] is not None


def test_unknown_brand_disables_dependent_rules():
    res = validate_consistency_result(
        evaluate(bill(fields={"app_name": rf("Bank X")}), request_time=NOW, layout_limit=0.2)
    )
    r = by_rule(res)
    assert r["brand_known"]["passed"] is False and r["brand_known"]["applicable"]
    for rid in rules.BRAND_DEPENDENT_RULES:
        assert r[rid]["applicable"] is False and r[rid]["detail"].startswith("brand_unknown")
    assert r["datetime_plausible"]["applicable"]
    assert res["layout_distance"] is None and res["violation_count"] == 1


def test_bad_txn_id_gives_one_violation_and_date_rule_skipped():
    res = evaluate(bill(fields={"txn_id": rf("VM26023000417")}), request_time=NOW, layout_limit=0.2)
    r = by_rule(res)
    assert r["txn_id_format"]["passed"] is False
    assert r["txn_id_date_matches_datetime"]["detail"].startswith("txn_id_format_failed")
    assert res["violations"] == ["txn_id_format"]


def test_date_mismatch_status_and_plausibility():
    res = evaluate(
        bill(
            fields={
                "txn_id": rf("VM26112900417"),
                "status_text": rf("Giao dịch lỗi"),
                "datetime": rf("2027-01-01T00:00:00+07:00"),
            }
        ),
        request_time=NOW,
        layout_limit=1.0,
    )
    assert set(res["violations"]) == {
        "txn_id_date_matches_datetime",
        "status_text_expected",
        "datetime_plausible",
    }


def test_missing_fields_detail():
    res = evaluate(
        bill(fields={"txn_id": unreadable(), "datetime": unreadable()}), request_time=NOW, layout_limit=0.2
    )
    r = by_rule(res)
    assert r["txn_id_date_matches_datetime"]["detail"] == "missing: txn_id, datetime"
    assert r["txn_id_format"]["detail"] == "missing: txn_id"
    assert r["datetime_plausible"]["detail"] == "missing: datetime"
    assert res["violation_count"] == 0


def test_status_bar_and_amount_with_ocr_lines():
    lines = [
        OcrLine(0, "09:00 4G", Bbox(10, 5, 200, 40), 0.9),
        OcrLine(1, "10:00", Bbox(10, 5, 200, 40), 0.9),
        OcrLine(3, "136.000đ", Bbox(300, 440, 700, 540), 0.9),
    ]
    res = evaluate(bill(ocr_lines=lines), request_time=NOW, layout_limit=0.2)
    r = by_rule(res)
    assert r["status_bar_time_after_txn_time"]["passed"] is False  # 09:00 < 14:51
    assert r["amount_format"]["passed"] is True
    assert rules._find_status_bar_time(lines, H) == "09:00"
    assert rules._find_status_bar_time([OcrLine(0, "10:00", Bbox(0, 100, 5, 200), 0.9)], H) is None
    assert rules._find_status_bar_time([OcrLine(0, "10:00 11:00", Bbox(0, 0, 5, 20), 0.9)], H) is None


def test_footer_odd_lines_detail_is_line_id_only():
    lines = [
        OcrLine(4, "Giao dịch đã được Ví Mẫu xử lý", Bbox(30, 1600, 900, 1650), 0.9),
        OcrLine(7, "Chuyen 99999 ngay", Bbox(30, 1700, 900, 1750), 0.9),
        OcrLine(9, "khac 12345678", Bbox(30, 1800, 900, 1850), 0.9),
    ]
    r = by_rule(evaluate(bill(ocr_lines=lines), request_time=NOW, layout_limit=0.2))["footer_odd_lines"]
    assert r["passed"] is False and r["detail"] == "7"
    r2 = by_rule(evaluate(bill(), request_time=NOW, layout_limit=0.2))["footer_odd_lines"]
    assert (r2["applicable"], r2["passed"]) == (False, None)


def test_receiver_and_font():
    exp = {"receiver_name": "Banh Mi Ba Lan"}
    r = by_rule(evaluate(bill(), request_time=NOW, expected_receiver=exp, layout_limit=0.2))
    assert r["receiver_consistency"]["passed"] is True
    r = by_rule(
        evaluate(bill(), request_time=NOW, expected_receiver={"receiver_name": "Khac Hoan Toan"}, layout_limit=0.2)
    )
    assert r["receiver_consistency"]["passed"] is False
    assert "KHAC" not in r["receiver_consistency"]["detail"].upper()
    r = by_rule(
        evaluate(
            bill(),
            request_time=NOW,
            font_features={"txn_id": 1.5, "amount_vnd": 2.3253, "zzz": 9, "datetime": 1.0},
            layout_limit=0.2,
        )
    )
    assert r["font_anomaly"]["passed"] is False and r["font_anomaly"]["detail"] == "txn_id"
    r = by_rule(evaluate(bill(), request_time=NOW, font_features={"zzz": 1}, layout_limit=0.2))
    assert r["font_anomaly"]["applicable"] is False


def test_reader_status_not_ok_makes_fields_unreadable():
    res = validate_consistency_result(evaluate(bill(reader_status="OCR_EMPTY"), request_time=NOW, layout_limit=0.2))
    assert res["brand"] == "UNKNOWN"
    assert res["layout_distance"] is None


@settings(max_examples=40, deadline=None)
@given(st.floats(0.5, 20.0))
def test_layout_distance_scale_invariant(k):
    base = evaluate(bill(), request_time=NOW, layout_limit=0.2)["layout_distance"]
    boxes = {
        key: VerifiedField(
            vf.value, vf.line_id, Bbox(*[x * k for x in (vf.bbox.x_min, vf.bbox.y_min, vf.bbox.x_max, vf.bbox.y_max)]), "READ"
        )
        for key, vf in bill().fields.items()
        if vf.status == "READ"
    }
    scaled = bill(fields=boxes, image_size=ImageSize(W * k, H * k))
    got = evaluate(scaled, request_time=NOW, layout_limit=0.2)["layout_distance"]
    assert abs(got - base) < 1e-6  # Bbox giữ float để không làm tròn


def test_footer_odd_lines_tolerates_missing_diacritics_and_keeps_foreign_lines():
    lines = [
        OcrLine(4, "Giao dich da duoc Vi Mau xu ly", Bbox(30, 1600, 900, 1650), 0.9),
        OcrLine(7, "Chuyen 99999 ngay", Bbox(30, 1700, 900, 1750), 0.9),
    ]
    r = by_rule(evaluate(bill(ocr_lines=lines), request_time=NOW, layout_limit=0.2))["footer_odd_lines"]
    assert r["passed"] is False and r["detail"] == "7"


def _status_passed(text):
    res = evaluate(bill(fields={"status_text": rf(text, (250, 360, 750, 420))}), request_time=NOW, layout_limit=0.2)
    return by_rule(res)["status_text_expected"]["passed"]


def test_status_text_tolerates_ocr_diacritic_loss():
    assert _status_passed("Chuyn tin thành công") is True
    assert _status_passed("Chuyên tin thành công") is True
    assert _status_passed("chuyen   tien thanh cong") is True
    assert _status_passed("Chuyển tiền thất bại") is False
    assert _status_passed("Chuyển tiền không thành công") is False
    assert _status_passed("Chuyen tien khong thanh cong") is False
    assert _status_passed("Giao dịch đang xử lý") is False
    assert _status_passed("Đang xử lý") is False
    assert _status_passed("") is False
