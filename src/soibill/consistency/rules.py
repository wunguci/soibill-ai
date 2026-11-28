"""Rule_Engine: đánh giá mười một Rule_Id (lớp 3).

Gồm Brand_Detector (`detect_brand`), nạp Brand_Template (`_load_template`) và
`evaluate`. Không gọi mạng, không gọi mô hình; mọi quyết định nằm trong mã Python.
Chuỗi `detail` không chứa tên, `receiver_account_last4` hay chuỗi 5+ chữ số.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from soibill.utils.text_fold import fold

# Thứ tự cố định theo Glossary (yêu cầu 10.1, 12.3).
RULE_IDS = (
    "brand_known",
    "txn_id_format",
    "txn_id_date_matches_datetime",
    "status_text_expected",
    "status_bar_time_after_txn_time",
    "amount_format",
    "datetime_plausible",
    "receiver_consistency",
    "layout_distance_within_limit",
    "footer_odd_lines",
    "font_anomaly",
)

BRAND_NAMES = {
    "vi_mau": "VI MAU",
    "ngan_hang_sen": "NGAN HANG SEN",
    "ngan_hang_lua": "NGAN HANG LUA",
}

BRAND_UNKNOWN = "UNKNOWN"
# Ngưỡng khớp mờ tên Brand (đã bỏ dấu, hạ chữ thường). Đo trên val: "Ví Mu" 0,909; Sen so Lúa 0,769.
BRAND_MIN_RATIO = 0.85
# Footer: OCR có thể làm mất ký tự, vì vậy một dòng ở chân trang sẽ được chấp nhận nếu văn bản đã được xử lý (gấp gọn) của nó gần khớp với cụm từ mẫu. Các nhãn nút trên giao diện ứng dụng cũng được chấp nhận. Kết quả được đo lường trên tập dữ liệu val.
FOOTER_MIN_RATIO = 0.80
FOOTER_BUTTON_RATIO = 0.75
FOOTER_BUTTON_LABELS = ("chia se", "luu anh")

# Bảy luật phụ thuộc Brand (yêu cầu 10.2).
BRAND_DEPENDENT_RULES = frozenset(
    {
        "txn_id_format",
        "txn_id_date_matches_datetime",
        "status_text_expected",
        "amount_format",
        "layout_distance_within_limit",
        "footer_odd_lines",
        "font_anomaly",
    }
)

STATUS_BAR_MAX_Y_FRACTION = 0.08
LAYOUT_MIN_ANCHORED_FIELDS = 3
# Ngưỡng SequenceMatcher cho status_text: RapidOCR (PP-OCRv5 latin) làm rơi hoặc đổi chữ có dấu chồng
# ("Chuyển tiền" thành "Chuyn tin" / "Chuyên tin"), cho tỉ lệ 0,95-0,98 trên bill thật; câu khác nghĩa
# như "Chuyển tiền thất bại" chỉ đạt 0,76. Tỉ lệ đo được: biến thể OCR 0,952 và 0,977; "Chuyển tiền không
# thành công" 0,880 (câu phủ định vẫn gần), nên ngưỡng 0,90 cộng với bộ chặn phủ định bên dưới.
STATUS_TEXT_MIN_RATIO = 0.90
# Từ phủ định/chưa xong (đã chuẩn hóa, khớp nguyên từ): nếu giá trị có từ này mà cụm chấp nhận không có,
# đường khớp mờ không được chấp nhận (khớp chính xác vẫn quyết định như cũ).
STATUS_TEXT_NEGATION_TOKENS = ("KHONG", "THAT BAI", "LOI", "HUY", "DANG XU LY", "CHO")
_VN_TZ = timezone(timedelta(hours=7))


def _has_token(text: str, token: str) -> bool:
    return re.search(rf"(?<![A-Z0-9]){re.escape(token)}(?![A-Z0-9])", text) is not None


def _status_fuzzy_match(observed: str, phrase: str) -> bool:
    for token in STATUS_TEXT_NEGATION_TOKENS:
        if _has_token(observed, token) and not _has_token(phrase, token):
            return False
    return SequenceMatcher(None, observed, phrase).ratio() >= STATUS_TEXT_MIN_RATIO

_TIME_PATTERN = re.compile(r"(?<!\d)([01]\d|2[0-3]):([0-5]\d)(?!\d)")
_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_ENCODINGS = ("", "yymmdd", "yy_doy")


@dataclass(frozen=True)
class RuleResult:
    rule: str
    passed: bool | None
    applicable: bool
    detail: str

    def to_dict(self) -> dict:
        return {
            "rule": self.rule,
            "passed": self.passed,
            "applicable": self.applicable,
            "detail": self.detail,
        }


# ---------------------------------------------------------------- truy cập đầu vào


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Đọc thuộc tính hoặc khóa, để nhận cả dataclass BillReading lẫn dict."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _is_number(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _bbox_tuple(bbox: Any) -> tuple[float, float, float, float] | None:
    try:
        if bbox is None:
            return None
        if isinstance(bbox, (list, tuple)):
            vals = list(bbox)
        else:
            vals = [bbox.x_min, bbox.y_min, bbox.x_max, bbox.y_max]
        if len(vals) != 4 or not all(_is_number(v) for v in vals):
            return None
        return (float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]))
    except Exception:
        return None


def _image_wh(image_size: Any) -> tuple[float, float] | None:
    w, h = _get(image_size, "width"), _get(image_size, "height")
    if _is_number(w) and _is_number(h) and w > 0 and h > 0:
        return (float(w), float(h))
    return None


@dataclass(frozen=True)
class _ReadField:
    value: str
    line_id: int | None
    bbox: tuple[float, float, float, float] | None


def _read_fields(bill: Any) -> dict[str, _ReadField]:
    """Các trường READ có giá trị chuỗi. `reader_status` khác OK: coi mọi trường là UNREADABLE (1.9)."""
    if _get(bill, "reader_status", "OK") != "OK":
        return {}
    out: dict[str, _ReadField] = {}
    fields = _get(bill, "fields", {}) or {}
    for key, vf in fields.items():
        value = _get(vf, "value")
        if _get(vf, "status") == "READ" and isinstance(value, str):
            line_id = _get(vf, "line_id")
            out[key] = _ReadField(
                value=value,
                line_id=line_id if isinstance(line_id, int) and not isinstance(line_id, bool) else None,
                bbox=_bbox_tuple(_get(vf, "bbox")),
            )
    return out


def _ocr_lines(bill: Any) -> list[tuple[int, str, tuple[float, float, float, float] | None]]:
    lines = []
    for line in _get(bill, "ocr_lines", []) or []:
        line_id, text = _get(line, "line_id"), _get(line, "text")
        if isinstance(line_id, int) and not isinstance(line_id, bool) and isinstance(text, str):
            lines.append((line_id, text, _bbox_tuple(_get(line, "bbox"))))
    return lines


# ---------------------------------------------------------------- Brand_Detector


def detect_brand(app_name_field: Any) -> str:
    """Brand khi đúng một tên Brand chuẩn hóa xuất hiện như chuỗi từ nguyên vẹn; ngược lại UNKNOWN."""
    from soibill.ledger.matcher import normalize_name

    try:
        if _get(app_name_field, "status") != "READ":
            return BRAND_UNKNOWN
        value = _get(app_name_field, "value")
        if not isinstance(value, str):
            return BRAND_UNKNOWN
        normalized = normalize_name(value)
        if not normalized:
            return BRAND_UNKNOWN
        padded = f" {normalized} "
        found = [b for b, name in BRAND_NAMES.items() if f" {name} " in padded]
        if found:
            return found[0] if len(found) == 1 else BRAND_UNKNOWN
        # OCR-damaged name ("Ví Mu"): folded difflib ratio against each brand name, value no longer than
        # the name (OCR drops characters, a longer string is a different word); exactly one
        # brand must reach the threshold, otherwise UNKNOWN.
        folded = fold(value)
        close = [
            b
            for b, name in BRAND_NAMES.items()
            if len(folded) <= len(fold(name))
            and SequenceMatcher(None, folded, fold(name)).ratio() >= BRAND_MIN_RATIO
        ]
        return close[0] if len(close) == 1 else BRAND_UNKNOWN
    except Exception:
        return BRAND_UNKNOWN


# ---------------------------------------------------------------- Brand_Template

_TEMPLATE_CACHE: dict[str, Any] = {}
_MISSING = object()


def _valid_bbox(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    if not all(_is_number(v) and 0.0 <= v <= 1.0 for v in value):
        return None
    return tuple(float(v) for v in value)  # type: ignore[return-value]


def _regex_ok(pattern: Any) -> bool:
    if not isinstance(pattern, str) or not pattern:
        return False
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _parse_template(brand: str, raw: Any):
    """Dict YAML -> BrandTemplate, hoặc None nếu thiếu hay ngoài miền (yêu cầu 9.8)."""
    from soibill.bill_reader.models import FIELD_KEYS
    from soibill.consistency.validators import BrandTemplate

    if not isinstance(raw, dict) or raw.get("brand") != brand:
        return None
    pattern, prefix = raw.get("txn_id_pattern"), raw.get("txn_id_prefix")
    encoding = raw.get("txn_id_date_encoding", "")
    if encoding is None:
        encoding = ""
    if not _regex_ok(pattern) or not isinstance(prefix, str) or not prefix:
        return None
    if encoding not in _ENCODINGS:
        return None
    phrases = raw.get("status_text_phrases")
    if not isinstance(phrases, list) or not phrases:
        return None
    if not all(isinstance(p, str) and p.strip() for p in phrases):
        return None
    sep, suffix = raw.get("amount_thousands_sep"), raw.get("amount_currency_suffix")
    if not isinstance(sep, str) or not sep or not isinstance(suffix, str) or not suffix:
        return None

    anchors_raw = raw.get("anchors")
    if not isinstance(anchors_raw, dict):
        return None
    anchors = {}
    for key, box in anchors_raw.items():
        bb = _valid_bbox(box)
        if key not in FIELD_KEYS or bb is None:
            return None
        anchors[key] = bb
    if len(anchors) < LAYOUT_MIN_ANCHORED_FIELDS:
        return None

    zones_raw = raw.get("zones")
    if not isinstance(zones_raw, list) or not zones_raw:
        return None
    zones = []
    for z in zones_raw:
        bb = _valid_bbox(z)
        if bb is None:
            return None
        zones.append(bb)

    footer_top = raw.get("footer_top")
    if not _is_number(footer_top) or not 0.0 < footer_top < 1.0:
        return None
    footer_patterns = raw.get("footer_line_patterns")
    if not isinstance(footer_patterns, list) or not footer_patterns:
        return None
    if not all(_regex_ok(p) for p in footer_patterns):
        return None

    ratios_raw = raw.get("font_expected_ratio")
    if not isinstance(ratios_raw, dict):
        return None
    ratios = {}
    for key, ratio in ratios_raw.items():
        if key not in FIELD_KEYS or not _is_number(ratio) or ratio <= 0:
            return None
        ratios[key] = float(ratio)
    tolerance = raw.get("font_tolerance")
    if not _is_number(tolerance) or tolerance <= 0:
        return None

    return BrandTemplate(
        brand=brand,
        txn_id_pattern=pattern,
        txn_id_prefix=prefix,
        txn_id_date_encoding=encoding,
        status_text_phrases=tuple(phrases),
        amount_thousands_sep=sep,
        amount_currency_suffix=suffix,
        anchors=anchors,
        zones=tuple(zones),
        footer_top=float(footer_top),
        footer_line_patterns=tuple(footer_patterns),
        font_expected_ratio=ratios,
        font_tolerance=float(tolerance),
    )


def _load_template(brand: str):
    """Nạp Brand_Template một lần cho mỗi môi trường chạy. Lỗi -> None (Brand coi như UNKNOWN).

    Chỉ ghi định danh Brand vào nhật ký, không ghi nội dung tệp (yêu cầu 9.9).
    """
    if brand not in BRAND_NAMES:
        return None
    cached = _TEMPLATE_CACHE.get(brand, _MISSING)
    if cached is not _MISSING:
        return cached
    template = None
    try:
        import yaml

        path = _TEMPLATE_DIR / f"{brand}.yaml"
        with path.open("r", encoding="utf-8") as fh:
            template = _parse_template(brand, yaml.safe_load(fh))
    except Exception:
        template = None
    if template is None:
        from soibill.utils.logger import get_logger

        get_logger(__name__).warning("brand_template_invalid", extra={"brand": brand})
    _TEMPLATE_CACHE[brand] = template
    return template


# ---------------------------------------------------------------- tính toán phụ trợ


def _find_status_bar_time(ocr_lines: list, image_height: float) -> str | None:
    """`HH:mm` của dòng có `line_id` nhỏ nhất, nằm trọn trong 8% trên và chứa đúng một mẫu giờ."""
    if not _is_number(image_height) or image_height <= 0:
        return None
    best: tuple[int, str] | None = None
    for line in ocr_lines:
        if isinstance(line, tuple):
            line_id, text, bbox = line
        else:
            line_id, text, bbox = _get(line, "line_id"), _get(line, "text"), _bbox_tuple(_get(line, "bbox"))
        if not isinstance(line_id, int) or not isinstance(text, str) or bbox is None:
            continue
        if max(bbox[1], bbox[3]) > STATUS_BAR_MAX_Y_FRACTION * image_height:
            continue
        found = _TIME_PATTERN.findall(text)
        if len(found) != 1:
            continue
        if best is None or line_id < best[0]:
            best = (line_id, f"{found[0][0]}:{found[0][1]}")
    return best[1] if best else None


def _compute_layout_distance(bill_fields: dict, template, image_size: Any) -> float | None:
    """Layout_Distance, hoặc None khi có ít hơn 3 trường READ có neo và bbox hợp lệ."""
    from soibill.consistency.validators import layout_distance, normalized_center

    wh = _image_wh(image_size)
    if wh is None:
        return None
    centers = {}
    for key, rf in bill_fields.items():
        if key not in template.anchors or rf.bbox is None:
            continue
        c = normalized_center(rf.bbox, wh)
        if c is not None:
            centers[key] = c
    if len(centers) < LAYOUT_MIN_ANCHORED_FIELDS:
        return None
    return layout_distance(centers, template.anchors)


def _pattern_phrase(pattern: str) -> str:
    """Literal phrase of a footer regex built by build-brand-templates.py, folded."""
    from soibill.utils.text_fold import fold

    s = pattern.replace("(?i)", "").replace(r"^\s*", "").replace(r"\s*[.]?\s*$", "")
    s = s.replace(r"\s+", " ")
    return fold(s)


def _footer_line_ok(text: str, patterns: list, phrases: list[str]) -> bool:
    """True when a footer-zone line is an expected footer line (exact pattern, damaged phrase,
    a whole-word tail of a phrase cut by OCR, or an app button label)."""
    from difflib import SequenceMatcher

    from soibill.consistency.validators import strip_diacritics
    from soibill.utils.text_fold import fold

    plain = strip_diacritics(text)
    if any(p.search(plain) for p in patterns):
        return True
    f = fold(text)
    if not f:
        return False
    for phrase in phrases:
        if SequenceMatcher(None, f, phrase).ratio() >= FOOTER_MIN_RATIO:
            return True
        if (" " + phrase).endswith(" " + f):  # OCR cut the sentence, this is its last word(s)
            return True
    return any(SequenceMatcher(None, f, b).ratio() >= FOOTER_BUTTON_RATIO for b in FOOTER_BUTTON_LABELS)


def _find_odd_lines(ocr_lines: list, template, image_size: Any) -> list[int]:
    """`line_id` của các Odd_Line, tăng dần."""
    from soibill.consistency.validators import is_in_any_zone, normalized_center, strip_diacritics

    wh = _image_wh(image_size)
    if wh is None:
        return []
    patterns = [re.compile(strip_diacritics(p)) for p in template.footer_line_patterns]
    phrases = [_pattern_phrase(p) for p in template.footer_line_patterns]
    odd: list[int] = []
    for line in ocr_lines:
        if isinstance(line, tuple):
            line_id, text, bbox = line
        else:
            line_id, text, bbox = _get(line, "line_id"), _get(line, "text"), _bbox_tuple(_get(line, "bbox"))
        center = normalized_center(bbox, wh) if bbox is not None else None
        if center is None or not isinstance(line_id, int) or not isinstance(text, str):
            continue
        is_odd = not is_in_any_zone(center, template.zones)
        if not is_odd and center[1] >= template.footer_top:
            is_odd = not _footer_line_ok(text, patterns, phrases)
        if is_odd:
            odd.append(line_id)
    return sorted(odd)


def _vn_datetime(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.strip())
        if dt.tzinfo is None or dt.utcoffset() is None:
            return None
        return dt.astimezone(_VN_TZ)
    except Exception:
        return None


def _missing(keys: list[str]) -> str:
    return "missing: " + ", ".join(keys)


# ---------------------------------------------------------------- evaluate

_UNSET = object()


def evaluate(
    bill: Any,
    *,
    request_time: datetime,
    expected_receiver: dict | None = None,
    font_features: dict | None = None,
    layout_limit: Any = _UNSET,
) -> dict:
    """Đánh giá 11 luật và trả ConsistencyResult (dict, yêu cầu 12).

    `layout_limit` mặc định lấy từ `config.layout_distance_limit()`. Khi giới hạn chưa đặt
    (None), `layout_distance` vẫn được tính nhưng `layout_distance_within_limit` là
    `applicable` = false, không đoán ngưỡng.
    """
    from soibill.config import layout_distance_limit
    from soibill.consistency.validators import (
        amount_matches_display_style,
        decode_txn_id_date,
        font_ratio_within_tolerance,
        is_plausible_datetime,
        txn_id_matches,
    )
    from soibill.ledger.matcher import names_compatible, normalize_name, normalize_txn_id

    started = time.perf_counter()
    limit = layout_distance_limit() if layout_limit is _UNSET else layout_limit

    fields = _read_fields(bill)
    lines = _ocr_lines(bill)
    image_size = _get(bill, "image_size")
    wh = _image_wh(image_size)
    all_fields = _get(bill, "fields", {}) or {}

    brand = detect_brand(all_fields.get("app_name")) if _get(bill, "reader_status", "OK") == "OK" else BRAND_UNKNOWN
    template = _load_template(brand) if brand != BRAND_UNKNOWN else None
    if template is None:
        brand = BRAND_UNKNOWN

    results: dict[str, RuleResult] = {}

    def put(rule: str, passed: bool | None, detail: str, *, applicable: bool | None = None) -> None:
        app = (passed is not None) if applicable is None else applicable
        results[rule] = RuleResult(rule, passed if app else None, app, detail[:160])

    def na(rule: str, detail: str) -> None:
        results[rule] = RuleResult(rule, None, False, detail[:160])

    def missing_of(*keys: str) -> list[str]:
        return [k for k in keys if k not in fields]

    # 1. brand_known
    if brand == BRAND_UNKNOWN:
        put("brand_known", False, "brand_unknown: app_name does not name exactly one known brand.")
    else:
        put("brand_known", True, f"Brand detected as {brand}.")

    # 2. txn_id_format
    normalized_txn = normalize_txn_id(fields["txn_id"].value) if "txn_id" in fields else None
    txn_format_ok: bool | None = None
    if template is None:
        na("txn_id_format", "brand_unknown: no reference template applies.")
    elif normalized_txn is None:
        na("txn_id_format", _missing(["txn_id"]))
    else:
        txn_format_ok = txn_id_matches(normalized_txn, template)
        put(
            "txn_id_format",
            txn_format_ok,
            f"txn_id matches the {brand} pattern." if txn_format_ok else f"txn_id does not match the {brand} pattern.",
        )

    # 3. txn_id_date_matches_datetime
    if template is None:
        na("txn_id_date_matches_datetime", "brand_unknown: no reference template applies.")
    elif not template.txn_id_date_encoding:
        na("txn_id_date_matches_datetime", "template_incomplete: the template declares no date in txn_id.")
    elif missing_of("txn_id", "datetime"):
        na("txn_id_date_matches_datetime", _missing(missing_of("txn_id", "datetime")))
    elif txn_format_ok is not True:
        na("txn_id_date_matches_datetime", "txn_id_format_failed: txn_id date cannot be decoded.")
    else:
        local = _vn_datetime(fields["datetime"].value)
        decoded = decode_txn_id_date(normalized_txn, template)
        if local is None or decoded is None:
            na("txn_id_date_matches_datetime", "datetime_unparseable: datetime is not ISO 8601 with offset.")
        elif decoded == local.date():
            put("txn_id_date_matches_datetime", True, "Date decoded from txn_id equals the datetime date.")
        else:
            put("txn_id_date_matches_datetime", False, "Date decoded from txn_id differs from the datetime date.")

    # 4. status_text_expected
    if template is None:
        na("status_text_expected", "brand_unknown: no reference template applies.")
    elif not any(normalize_name(p) for p in template.status_text_phrases):
        na("status_text_expected", "template_incomplete: the template declares no accepted status phrase.")
    elif "status_text" not in fields:
        na("status_text_expected", _missing(["status_text"]))
    else:
        accepted = {normalize_name(p) for p in template.status_text_phrases} - {""}
        observed = normalize_name(fields["status_text"].value)
        ok = bool(observed) and any(
            observed == p or _status_fuzzy_match(observed, p)
            for p in accepted
        )
        put(
            "status_text_expected",
            ok,
            "status_text is an accepted phrase." if ok else "status_text is not among the accepted phrases.",
        )

    # 5. status_bar_time_after_txn_time
    bar_time = _find_status_bar_time(lines, wh[1]) if wh else None
    local_dt = _vn_datetime(fields["datetime"].value) if "datetime" in fields else None
    if bar_time is None:
        na("status_bar_time_after_txn_time", "No status bar time found in the top of the image.")
    elif "datetime" not in fields:
        na("status_bar_time_after_txn_time", _missing(["datetime"]))
    elif local_dt is None:
        na("status_bar_time_after_txn_time", "datetime_unparseable: datetime is not ISO 8601 with offset.")
    else:
        bar_min = int(bar_time[:2]) * 60 + int(bar_time[3:])
        txn_min = local_dt.hour * 60 + local_dt.minute
        ok = bar_min >= txn_min
        put(
            "status_bar_time_after_txn_time",
            ok,
            "Status bar time is not earlier than the transaction time."
            if ok
            else "Status bar time is earlier than the transaction time.",
        )

    # 6. amount_format
    if template is None:
        na("amount_format", "brand_unknown: no reference template applies.")
    elif "amount_vnd" not in fields:
        na("amount_format", _missing(["amount_vnd"]))
    else:
        af = fields["amount_vnd"]
        text = next((t for lid, t, _ in lines if lid == af.line_id), None) if af.line_id is not None else None
        if text is None:
            na("amount_format", "ocr_line_unavailable: the OCR line of the amount is not in the input.")
        else:
            ok = amount_matches_display_style(af.value, text, template)
            put(
                "amount_format",
                ok,
                "Amount matches the expected display style."
                if ok
                else "Amount value or display style differs from the template.",
            )

    # 7. datetime_plausible
    if "datetime" not in fields:
        na("datetime_plausible", _missing(["datetime"]))
    else:
        ok = is_plausible_datetime(fields["datetime"].value, request_time)
        put(
            "datetime_plausible",
            ok,
            "datetime is a plausible calendar value." if ok else "datetime is not a plausible calendar value.",
        )

    # 8. receiver_consistency
    expected = expected_receiver if isinstance(expected_receiver, dict) else None
    exp_name = expected.get("receiver_name") if expected else None
    if expected is None or not isinstance(exp_name, str):
        na("receiver_consistency", "No expected_receiver supplied.")
    elif "receiver_name" not in fields:
        na("receiver_consistency", _missing(["receiver_name"]))
    else:
        a, b = normalize_name(fields["receiver_name"].value), normalize_name(exp_name)
        ok = bool(a) and bool(b) and names_compatible(a, b)
        exp_last4 = expected.get("receiver_account_last4")
        if ok and "receiver_account_last4" in fields and isinstance(exp_last4, str) and exp_last4:
            ok = fields["receiver_account_last4"].value == exp_last4
        put(
            "receiver_consistency",
            ok,
            "Receiver matches the expected receiver." if ok else "Receiver differs from the expected receiver.",
        )

    # 9. layout_distance_within_limit
    layout = _compute_layout_distance(fields, template, image_size) if template is not None else None
    if template is None:
        na("layout_distance_within_limit", "brand_unknown: no reference template applies.")
    elif layout is None:
        na("layout_distance_within_limit", "layout_distance_unavailable: fewer than 3 anchored fields are readable.")
    elif not _is_number(limit):
        na("layout_distance_within_limit", "layout_limit_unset: no locked limit is configured, so the rule is not applied.")
    else:
        ok = layout <= limit
        put(
            "layout_distance_within_limit",
            ok,
            "layout_distance is within the limit." if ok else "layout_distance exceeds the limit.",
        )

    # 10. footer_odd_lines
    if template is None:
        na("footer_odd_lines", "brand_unknown: no reference template applies.")
    elif not lines:
        na("footer_odd_lines", "No OCR lines available to check.")
    elif wh is None:
        na("footer_odd_lines", "image_size_unavailable: the image size is not valid.")
    else:
        odd = _find_odd_lines(lines, template, image_size)
        if odd:
            put("footer_odd_lines", False, str(odd[0]))
        else:
            put("footer_odd_lines", True, "No odd lines found.")

    # 11. font_anomaly
    if template is None:
        na("font_anomaly", "brand_unknown: no reference template applies.")
    else:
        feats = font_features if isinstance(font_features, dict) else {}
        checked = {
            k: v
            for k, v in feats.items()
            if k in template.font_expected_ratio and _is_number(v)
        }
        if not checked:
            na("font_anomaly", "No font_features with an expected ratio supplied.")
        else:
            bad = sorted(
                k
                for k, v in checked.items()
                if not font_ratio_within_tolerance(v, template.font_expected_ratio[k], template.font_tolerance)
            )
            if bad:
                put("font_anomaly", False, ", ".join(bad))
            else:
                put("font_anomaly", True, "Font ratios are within tolerance.")

    rules = [results[r].to_dict() for r in RULE_IDS]
    violations = [r["rule"] for r in rules if r["applicable"] and r["passed"] is False]
    rules_ms = int((time.perf_counter() - started) * 1000)
    return {
        "brand": brand,
        "rules": rules,
        "violations": violations,
        "violation_count": len(violations),
        "layout_distance": layout,
        "timings_ms": {"rules": rules_ms, "total": rules_ms},
    }
