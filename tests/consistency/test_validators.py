from datetime import datetime, timezone

import pytest

from soibill.consistency.validators import (
    BrandTemplate,
    amount_matches_display_style,
    decode_txn_id_date,
    font_ratio_within_tolerance,
    is_in_any_zone,
    is_plausible_datetime,
    layout_distance,
    normalized_center,
    txn_id_matches,
)


def _tpl(brand, pattern, prefix, enc, sep=".", suffix="đ"):
    return BrandTemplate(
        brand=brand, txn_id_pattern=pattern, txn_id_prefix=prefix,
        txn_id_date_encoding=enc, status_text_phrases=("x",),
        amount_thousands_sep=sep, amount_currency_suffix=suffix,
    )


VM = _tpl("vi_mau", r"VM\d{11}", "VM", "yymmdd")
FT = _tpl("ngan_hang_sen", r"FT\d{11}", "FT", "yy_doy", suffix="VND")
NL = _tpl("ngan_hang_lua", r"NL\d{6}[A-HJ-NP-Z]{2}\d{4}", "NL", "yymmdd", sep=",", suffix="VND")


@pytest.mark.parametrize("tpl,txn,ok", [
    (VM, "VM26112900417", True),
    (VM, "VM26023000417", False),
    (VM, "VM24022900417", True),
    (VM, "VM26022900417", False),
    (FT, "FT26333918204", True),
    (FT, "FT26000918204", False),
    (FT, "FT26366918204", False),
    (FT, "FT24366918204", True),
    (NL, "NL261129KQ0417", True),
    (NL, "NL261129KI0417", False),
    (NL, "NL261129KO0417", False),
    (VM, "FT26333918204", False),
])
def test_txn_id_matches(tpl, txn, ok):
    assert txn_id_matches(txn, tpl) is ok


def test_decode_txn_id_date():
    assert decode_txn_id_date("VM26112900417", VM).isoformat() == "2026-11-29"
    assert decode_txn_id_date("FT26333918204", FT).isoformat() == "2026-11-29"
    assert decode_txn_id_date("NL261129KQ0417", NL).isoformat() == "2026-11-29"
    assert decode_txn_id_date("VM26023000417", VM) is None
    assert decode_txn_id_date(None, VM) is None  # type: ignore[arg-type]


def test_amount_display_style():
    assert amount_matches_display_style("500000", "500.000đ", VM)
    assert amount_matches_display_style("1500000", "1,500,000 VND", NL)
    assert not amount_matches_display_style("500000", "500000đ", VM)       # thiếu phân cách
    assert not amount_matches_display_style("500000", "500.000 VND", VM)   # sai hậu tố
    assert not amount_matches_display_style("500000", "500.000đ 20", VM)   # nhóm số thừa
    assert not amount_matches_display_style("050000", "50.000đ", VM)       # số 0 đầu
    assert not amount_matches_display_style("1000000000000", "1.000.000.000.000đ", VM)


def test_plausible_datetime():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    assert is_plausible_datetime("2026-11-27T19:00:00+07:00", now)
    assert is_plausible_datetime("2026-11-27T19:05:00+07:00", now)       # đúng +300 s
    assert not is_plausible_datetime("2026-11-27T19:05:01+07:00", now)
    assert not is_plausible_datetime("1999-12-31T10:00:00+07:00", now)
    assert not is_plausible_datetime("2026-02-30T10:00:00+07:00", now)
    assert not is_plausible_datetime("2026-11-27T10:00:00", now)         # thiếu offset
    assert not is_plausible_datetime(None, now)  # type: ignore[arg-type]


def test_layout_distance_and_scale_invariance():
    anchors = {"a": (0.1, 0.1, 0.3, 0.3), "b": (0.5, 0.5, 0.7, 0.7)}
    on = {"a": (0.2, 0.2), "b": (0.6, 0.6)}
    assert layout_distance(on, anchors) == 0.0
    off = {"a": (0.2, 0.5), "b": (0.6, 0.6)}
    assert layout_distance(off, anchors) == pytest.approx(0.15)
    far = {"a": (5.0, 5.0)}
    assert layout_distance(far, anchors) == 1.0
    c1 = normalized_center([10, 20, 30, 40], (100, 200))
    c2 = normalized_center([30, 60, 90, 120], (300, 600))
    assert c1 == pytest.approx(c2, abs=1e-9)


def test_zone_and_font():
    zones = [(0.0, 0.5, 1.0, 1.0)]
    assert is_in_any_zone((0.5, 0.5), zones)
    assert not is_in_any_zone((0.5, 0.49), zones)
    assert not is_in_any_zone((0.5, 0.5), [])
    assert font_ratio_within_tolerance(1.25, 1.0, 0.25)
    assert not font_ratio_within_tolerance(1.5, 1.0, 0.25)
    assert not font_ratio_within_tolerance(float("nan"), 1.0, 0.1)


def test_amount_suffix_tolerates_ocr_losing_stroke_of_d():
    assert amount_matches_display_style("1250000", "1.250.000 d", VM)
    assert amount_matches_display_style("1250000", "1.250.000 đ", VM)
    assert not amount_matches_display_style("1250000", "1.250.000 VND", VM)
    assert not amount_matches_display_style("1250000", "1.250.000 e", VM)
