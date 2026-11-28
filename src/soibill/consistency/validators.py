"""Validators: các hàm thuần cho Rule_Engine (lớp 3).

Không I/O, không ghi nhật ký, không hàm nào ném ngoại lệ: đầu vào sai kiểu
hoặc ngoài miền cho kết quả an toàn (False, None hoặc 0.0).
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache

# Mã hóa ngày trong txn_id (khóa `txn_id_date_encoding` của YAML).
DATE_ENCODING_YYMMDD = "yymmdd"
DATE_ENCODING_YY_DOY = "yy_doy"

AMOUNT_VALUE_PATTERN = re.compile(r"^[1-9][0-9]{0,11}$")
PLAUSIBLE_YEAR_MIN = 2000
PLAUSIBLE_YEAR_MAX = 2099
REQUEST_TIME_SKEW_S = 300

BBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class BrandTemplate:
    """Mẫu tham chiếu của một Brand. Tên trường khớp 1:1 với khóa YAML.

    Mọi tọa độ là tọa độ ảnh chuẩn hóa 0.0 đến 1.0, bbox là (x0, y0, x1, y1).
    Chuỗi regex lưu dạng chuỗi để YAML ánh xạ trực tiếp.
    """

    brand: str                                   # vi_mau | ngan_hang_sen | ngan_hang_lua
    txn_id_pattern: str                          # regex đầy đủ, áp lên txn_id đã chuẩn hóa
    txn_id_prefix: str                           # tiền tố 2 chữ cái cố định (VM, FT, NL)
    txn_id_date_encoding: str                    # "yymmdd" | "yy_doy" | "" (không có ngày)
    status_text_phrases: tuple[str, ...]         # cụm trạng thái chấp nhận (chưa chuẩn hóa)
    amount_thousands_sep: str                    # ký tự phân cách hàng nghìn
    amount_currency_suffix: str                  # hậu tố tiền tệ
    anchors: dict[str, BBox] = field(default_factory=dict)  # Field_Key -> bbox neo
    zones: tuple[BBox, ...] = ()                 # vùng hợp lệ cho Odd_Line
    footer_top: float = 0.0                      # (0, 1), tỉ lệ chiều cao
    footer_line_patterns: tuple[str, ...] = ()   # regex dòng chân trang được phép
    font_expected_ratio: dict[str, float] = field(default_factory=dict)  # Field_Key -> tỉ lệ
    font_tolerance: float = 0.0                  # > 0


@lru_cache(maxsize=64)
def _compile(pattern: str) -> re.Pattern[str] | None:
    try:
        return re.compile(pattern)
    except (re.error, TypeError):
        return None


def _is_number(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# ---------------------------------------------------------------- txn_id

def decode_txn_id_date(normalized_txn_id: str, template: BrandTemplate) -> date | None:
    """Giải mã ngày lịch từ txn_id, hoặc None nếu không khớp mẫu hay ngày không có thật."""
    try:
        pattern = _compile(template.txn_id_pattern)
        if pattern is None or not isinstance(normalized_txn_id, str):
            return None
        if pattern.fullmatch(normalized_txn_id) is None:
            return None
        start = len(template.txn_id_prefix)
        enc = template.txn_id_date_encoding
        if enc == DATE_ENCODING_YYMMDD:
            digits = normalized_txn_id[start:start + 6]
            if len(digits) != 6 or not digits.isascii() or not digits.isdigit():
                return None
            return date(2000 + int(digits[0:2]), int(digits[2:4]), int(digits[4:6]))
        if enc == DATE_ENCODING_YY_DOY:
            digits = normalized_txn_id[start:start + 5]
            if len(digits) != 5 or not digits.isascii() or not digits.isdigit():
                return None
            year = 2000 + int(digits[0:2])
            doy = int(digits[2:5])
            if doy < 1:
                return None
            d = date(year, 1, 1) + timedelta(days=doy - 1)
            return d if d.year == year else None  # 366 chỉ hợp lệ ở năm nhuận
        return None
    except Exception:
        return None


def txn_id_matches(normalized_txn_id: str, template: BrandTemplate) -> bool:
    """Khớp mẫu regex và, nếu mẫu có mã hóa ngày, ngày giải mã phải có thật."""
    try:
        pattern = _compile(template.txn_id_pattern)
        if pattern is None or not isinstance(normalized_txn_id, str):
            return False
        if pattern.fullmatch(normalized_txn_id) is None:
            return False
        if template.txn_id_date_encoding:
            return decode_txn_id_date(normalized_txn_id, template) is not None
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- amount

def strip_diacritics(text: str) -> str:
    """NFD, bỏ dấu kết hợp, đ/Đ thành d/D. Dùng để chịu lỗi mất dấu của OCR."""
    nfd = unicodedata.normalize("NFD", text)
    kept = "".join(c for c in nfd if not unicodedata.combining(c))
    return kept.replace("\u0111", "d").replace("\u0110", "D")


def _suffix_alternatives(suffix: str) -> str:
    """Hậu tố mẫu, cộng bản viết `d` thay `đ` (và `D` thay `Đ`) do OCR mất nét."""
    nfc = unicodedata.normalize("NFC", suffix)
    variants = [nfc]
    alt = nfc.replace("\u0111", "d").replace("\u0110", "D")
    if alt != nfc:
        variants.append(alt)
    return "(?:" + "|".join(re.escape(v) for v in variants) + ")"


def amount_matches_display_style(amount_value: str, ocr_text: str, template: BrandTemplate) -> bool:
    """Giá trị khớp `^[1-9][0-9]{0,11}$` và dòng OCR chứa số tiền dạng
    <nhóm ngăn cách><hậu tố>, không còn nhóm chữ số nào khác."""
    try:
        if not isinstance(amount_value, str) or not isinstance(ocr_text, str):
            return False
        if AMOUNT_VALUE_PATTERN.fullmatch(amount_value) is None:
            return False
        sep = template.amount_thousands_sep
        suffix = template.amount_currency_suffix
        if not isinstance(sep, str) or not isinstance(suffix, str) or not suffix:
            return False
        grouped = f"{int(amount_value):,}".replace(",", sep)
        text = unicodedata.normalize("NFC", ocr_text)
        expected = (
            r"(?<![\d.,])" + re.escape(unicodedata.normalize("NFC", grouped))
            + r"\s*" + _suffix_alternatives(suffix) + r"(?!\d)"
        )
        matches = list(re.finditer(expected, text))
        if len(matches) != 1:
            return False
        m = matches[0]
        rest = text[:m.start()] + text[m.end():]
        return re.search(r"\d", rest) is None
    except Exception:
        return False


# ---------------------------------------------------------------- datetime

def is_plausible_datetime(value: str, request_time: datetime) -> bool:
    """ISO 8601 có offset, ngày giờ có thật, năm 2000..2099, không muộn hơn
    request_time + 300 s."""
    try:
        if not isinstance(value, str) or not isinstance(request_time, datetime):
            return False
        if request_time.tzinfo is None or request_time.utcoffset() is None:
            return False
        dt = datetime.fromisoformat(value.strip())
        if dt.tzinfo is None or dt.utcoffset() is None:
            return False
        if not PLAUSIBLE_YEAR_MIN <= dt.year <= PLAUSIBLE_YEAR_MAX:
            return False
        return dt <= request_time + timedelta(seconds=REQUEST_TIME_SKEW_S)
    except Exception:
        return False


# ---------------------------------------------------------------- layout

def _center(box: object) -> tuple[float, float] | None:
    """Tâm của bbox 4 số hoặc điểm 2 số; None nếu không hợp lệ."""
    try:
        vals = list(box)  # type: ignore[call-overload]
        if not all(_is_number(v) for v in vals):
            return None
        if len(vals) == 4:
            return ((vals[0] + vals[2]) / 2.0, (vals[1] + vals[3]) / 2.0)
        if len(vals) == 2:
            return (float(vals[0]), float(vals[1]))
    except Exception:
        pass
    return None


def normalized_center(bbox: object, image_size: object) -> tuple[float, float] | None:
    """Tâm bbox pixel chia cho (rộng, cao) ảnh; None nếu đầu vào không hợp lệ."""
    try:
        c = _center(bbox)
        if c is None:
            return None
        if isinstance(image_size, dict):
            w, h = image_size.get("width"), image_size.get("height")
        else:
            w, h = image_size  # type: ignore[misc]
        if not (_is_number(w) and _is_number(h)) or w <= 0 or h <= 0:
            return None
        return (c[0] / w, c[1] / h)
    except Exception:
        return None


def layout_distance(
    field_centers: dict[str, tuple[float, float]],
    anchors: dict[str, object],
) -> float:
    """Trung bình khoảng cách Euclid (cắt ở 1.0) giữa tâm chuẩn hóa của trường và
    tâm neo, trên các trường có neo. Trả 0.0 khi không có trường nào để so."""
    try:
        total = 0.0
        n = 0
        for key, fc in field_centers.items():
            if key not in anchors:
                continue
            a = _center(anchors[key])
            f = _center(fc)
            if a is None or f is None:
                continue
            d = math.hypot(f[0] - a[0], f[1] - a[1])
            if not math.isfinite(d):
                continue
            total += min(d, 1.0)
            n += 1
        if n == 0:
            return 0.0
        return min(max(total / n, 0.0), 1.0)
    except Exception:
        return 0.0


def is_in_any_zone(point: tuple[float, float], zones: object) -> bool:
    """Điểm nằm trong ít nhất một vùng (x0, y0, x1, y1), tính cả biên."""
    try:
        px, py = point
        if not (_is_number(px) and _is_number(py)):
            return False
        for z in zones:  # type: ignore[attr-defined]
            x0, y0, x1, y1 = z
            if not all(_is_number(v) for v in (x0, y0, x1, y1)):
                continue
            if min(x0, x1) <= px <= max(x0, x1) and min(y0, y1) <= py <= max(y0, y1):
                return True
        return False
    except Exception:
        return False


# ---------------------------------------------------------------- font

def font_ratio_within_tolerance(ratio: float, expected: float, tolerance: float) -> bool:
    """|ratio - expected| <= tolerance; đầu vào không hữu hạn cho False."""
    try:
        if not (_is_number(ratio) and _is_number(expected) and _is_number(tolerance)):
            return False
        if tolerance < 0:
            return False
        return abs(ratio - expected) <= tolerance
    except Exception:
        return False
