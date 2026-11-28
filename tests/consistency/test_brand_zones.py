"""Tác vụ 13.2: dải y từ OCR thật trên bill train vào zones của Brand_Template."""
import importlib.util
from pathlib import Path

import yaml

from soibill.consistency.validators import is_in_any_zone

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "soibill" / "consistency" / "templates"


def _load_script():
    spec = importlib.util.spec_from_file_location("bbt", ROOT / "scripts" / "build-brand-templates.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _zones(brand):
    return yaml.safe_load((TEMPLATES / f"{brand}.yaml").read_text(encoding="utf-8"))["zones"]


def test_band_kept_at_5_percent_and_rarer_dropped():
    bbt = _load_script()
    # 20 bill: dòng 0.30-0.32 có ở 1/20 (5%), dòng 0.60-0.62 có ở 0/20 + 1 dòng lạ chỉ ở 0 bill khác.
    bills = [[[0.31, 0.30, 0.32]] if i == 0 else [[0.11, 0.10, 0.12]] for i in range(20)]
    bills[1] = [[0.11, 0.10, 0.12], [0.61, 0.60, 0.62]]
    bills[2] = [[0.11, 0.10, 0.12], [0.61, 0.60, 0.62]]
    bands = bbt.ocr_bands(bills)
    assert any(b0 <= 0.31 <= b1 for b0, b1 in bands)  # 1/20 = 5%: giữ
    assert any(b0 <= 0.61 <= b1 for b0, b1 in bands)  # 2/20: giữ
    rare = [[[0.11, 0.10, 0.12]] for _ in range(39)] + [[[0.61, 0.60, 0.62]]]
    bands = bbt.ocr_bands(rare)  # 1/40 = 2,5%: bỏ
    assert not any(b0 <= 0.61 <= b1 for b0, b1 in bands)
    assert any(b0 <= 0.11 <= b1 for b0, b1 in bands)


def test_vi_mau_header_line_is_inside_a_zone():
    assert is_in_any_zone((0.5, 0.066), _zones("vi_mau"))
    assert is_in_any_zone((0.05, 0.066), _zones("vi_mau"))


def test_real_gaps_are_still_odd():
    assert not is_in_any_zone((0.5, 0.135), _zones("ngan_hang_sen"))
    assert not is_in_any_zone((0.5, 0.108), _zones("ngan_hang_lua"))
    assert not is_in_any_zone((0.5, 0.97), _zones("vi_mau"))
