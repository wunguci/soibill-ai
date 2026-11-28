"""Footer lines damaged by OCR are not Odd_Lines; injected text still is (task 17.1)."""
from __future__ import annotations

import pytest

from soibill.consistency.rules import _find_odd_lines, _load_template

SIZE = {"width": 1000, "height": 2000}


def _line(i: int, text: str, y: float):
    return (i, text, (100.0, y * 2000 - 20, 900.0, y * 2000 + 20))


def _odd(brand: str, text: str, y: float = 0.85) -> list[int]:
    tpl = _load_template(brand)
    assert tpl is not None
    return _find_odd_lines([_line(0, text, y)], tpl, SIZE)


@pytest.mark.parametrize(
    "text",
    [
        "Giao dich d duçc Ví Mu xr lý",
        "Mąi thc mc vui lòng liên h trong úng dung Ví Mu",
        "Chia sè",
        "Luu nh",
        "Luru ånh",
    ],
)
def test_vi_mau_damaged_footer_and_buttons_are_not_odd(text):
    assert _odd("vi_mau", text) == []


@pytest.mark.parametrize(
    "text",
    ["Cm on quý khách d s dung dch v ca Ngn hàng", "Sen"],
)
def test_sen_damaged_footer_and_cut_tail_are_not_odd(text):
    assert _odd("ngan_hang_sen", text, 0.8) == []


@pytest.mark.parametrize(
    "text",
    [
        "Chuyen them 5.000.000d de nhan thuong",
        "Lien he zalo 0909 xxx de nhan qua",
        "Giao dich thanh cong 999999",
    ],
)
def test_injected_footer_text_is_still_odd(text):
    assert _odd("vi_mau", text) == [0]
    assert _odd("ngan_hang_sen", text) == [0]


def test_text_above_footer_is_unchanged():
    # outside every zone is odd regardless of the footer rules
    assert _odd("vi_mau", "Chia se", 0.95) == [0]
