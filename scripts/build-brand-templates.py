"""Dựng ba Brand_Template YAML cho lớp 3 (ledger-reconcile, tác vụ 7.2).

Nguồn giá trị:
- Ví Mẫu, Ngân hàng Sen: trung vị bbox chuẩn hóa theo Field_Key, tính CHỈ trên
  ảnh genuine tách `train` trong data/soibill-vn/generated/labels.csv
  (không dùng val, test).
- Ngân hàng Lúa: không có ảnh train (tập kiểm tra có chủ đích dùng mẫu chưa thấy),
  nên dùng trực tiếp `anchors_normalized` trong brand_templates.json. Script
  không đọc dòng nào của Lúa trong labels.csv.
- txn_id, status_text, kiểu số tiền, chân trang: từ brand_templates.json.
- font_expected_ratio: dữ liệu không có số đo cỡ chữ. Dùng thay thế là tỉ lệ
  chiều cao bbox trường / trung vị chiều cao bbox các trường của cùng ảnh
  (xấp xỉ của "tỉ lệ chiều cao với dòng OCR trung vị").

GLOBAL_SEED = 42 (script xác định, không có ngẫu nhiên).
Chạy: .venv\\Scripts\\python scripts\\build-brand-templates.py
"""
from __future__ import annotations

import csv
import json
import re
import statistics
import sys
from datetime import date
from pathlib import Path

import yaml

GLOBAL_SEED = 42
ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "data" / "soibill-vn" / "generated"
OUT = ROOT / "src" / "soibill" / "consistency" / "templates"

FIELD_KEYS = [
    "app_name", "status_text", "amount_vnd", "receiver_name",
    "receiver_account_last4", "sender_name", "datetime", "txn_id", "message",
]
FONT_KEYS = ["amount_vnd", "status_text", "receiver_name", "datetime", "txn_id"]
PAD_TRAIN = 0.01
PAD_UNSEEN = 0.02
MIN_TOLERANCE = 0.10
GROWTH: list[float] = []
OCR_LINES = GEN / "ocr_train_lines.json"
OCR_BIN = 0.005
OCR_MIN_SHARE = 0.05


def r4(x: float) -> float:
    return round(float(x), 4)


def load_train_boxes(brand: str) -> list[dict[str, list[float]]]:
    """Bbox chuẩn hóa của từng bill genuine train của brand (không đọc split khác)."""
    out = []
    with open(GEN / "labels.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["split"] != "train" or row["kind"] != "genuine" or row["brand"] != brand:
                continue
            w, h = float(row["width"]), float(row["height"])
            fields = json.loads(row["fields"])
            out.append({k: [b[0] / w, b[1] / h, b[2] / w, b[3] / h] for k, b in fields.items()})
    return out


def load_ocr_bands(brand: str, path: Path = OCR_LINES) -> tuple[list[list[float]], int] | None:
    """Dải y có dòng OCR trên >= 5% bill train của brand; None nếu không có file/bill."""
    if not path.exists():
        return None
    bills = [b["lines"] for b in json.loads(path.read_text(encoding="utf-8"))["bills"].values()
             if b["brand"] == brand]
    if not bills:
        return None
    return ocr_bands(bills), len(bills)


def ocr_bands(bills: list[list[list[float]]]) -> list[list[float]]:
    """Mỗi bill: danh sách [y_tâm, y_min, y_max]. Trả các đoạn [y0, y1] đã gộp (chưa đệm)."""
    nbin = int(round(1.0 / OCR_BIN))
    count = [0] * nbin
    for lines in bills:
        covered = set()
        for _, y0, y1 in lines:
            lo = max(0, int(y0 / OCR_BIN))
            hi = min(nbin - 1, int(y1 / OCR_BIN))
            covered.update(range(lo, hi + 1))
        for i in covered:
            count[i] += 1
    need = OCR_MIN_SHARE * len(bills)
    bands: list[list[float]] = []
    start = None
    for i in range(nbin + 1):
        keep = i < nbin and count[i] >= need
        if keep and start is None:
            start = i
        elif not keep and start is not None:
            bands.append([r4(start * OCR_BIN), r4(i * OCR_BIN)])
            start = None
    return bands


def median_box(boxes: list[list[float]]) -> list[float]:
    return [r4(statistics.median(b[i] for b in boxes)) for i in range(4)]


def heights_ratio(per_bill: list[dict[str, list[float]]]) -> list[dict[str, float]]:
    res = []
    for fb in per_bill:
        hs = {k: b[3] - b[1] for k, b in fb.items() if k != "footer"}
        med = statistics.median(hs.values())
        res.append({k: hs[k] / med for k in FONT_KEYS if k in hs})
    return res


def footer_regex(line: str) -> str:
    words = [re.escape(w) for w in line.split()]
    return r"(?i)^\s*" + r"\s+".join(words) + r"\s*[.]?\s*$"


def build_brand(key: str, bt: dict, train: list[dict[str, list[float]]] | None):
    if train:
        names = set().union(*[set(t) for t in train])
        anchors = {k: median_box([t[k] for t in train]) for k in FIELD_KEYS}
        zone_keys = sorted(names)
        zones = []
        for k in zone_keys:
            bs = [t[k] for t in train if k in t]
            y0 = max(0.0, min(b[1] for b in bs) - PAD_TRAIN)
            y1 = min(1.0, max(b[3] for b in bs) + PAD_TRAIN)
            zones.append([0.0, r4(y0), 1.0, r4(y1)])
        ocr = load_ocr_bands(key)
        if ocr is not None:
            for b0, b1 in ocr[0]:
                zones.append([0.0, r4(max(0.0, b0 - PAD_TRAIN)), 1.0, r4(min(1.0, b1 + PAD_TRAIN))])
        ratios = heights_ratio(train)
        expected = {k: r4(statistics.median(r[k] for r in ratios)) for k in FONT_KEYS}
        devs = sorted(abs(r[k] - expected[k]) for r in ratios for k in FONT_KEYS)
        tol = devs[min(len(devs) - 1, int(0.99 * len(devs)))]
        # footer_top: ngưỡng một giá trị tách "message" (trên) khỏi "footer" (dưới)
        # tốt nhất trên các bill train (chiều cao thiết bị khác nhau nên không tách hết).
        # Chiều cao thiết bị khác nhau nên không có ngưỡng nào tách hết. Ưu tiên
        # không gắn nhầm dòng "message" của bill thật vào chân trang: đặt ngưỡng
        # ngay trên message_y1 lớn nhất; các dòng lạ ngoài vùng chân trang vẫn bị
        # bắt bởi `zones`.
        msg = [t["message"][3] for t in train]
        footer_top = r4(max(msg) + 0.002)
        miss = sum(t["footer"][1] < footer_top for t in train)
        GROWTH.append(max(msg) / statistics.median(msg))
        print(f"{key}: footer_top={footer_top}; footer bắt đầu trên ngưỡng ở {miss}/{len(train)} bill")
        message_y1 = footer_y0 = None
        source = f"{len(train)} bill genuine train"
        if ocr is not None:
            source += f"; dải OCR từ {ocr[1]} bill (ocr_train_lines.json, dải >= 5% bill)"
    else:
        an = bt["anchors_normalized"]
        anchors = {k: [r4(v) for v in an[k]] for k in FIELD_KEYS}
        zones = []
        for k, b in sorted(an.items()):
            zones.append([0.0, r4(max(0.0, b[1] - PAD_UNSEEN)), 1.0, r4(min(1.0, b[3] + PAD_UNSEEN))])
        hs = {k: b[3] - b[1] for k, b in an.items() if k != "footer"}
        med = statistics.median(hs.values())
        expected = {k: r4(hs[k] / med) for k in FONT_KEYS}
        tol = None
        message_y1 = an["message"][3]
        footer_y0 = an["footer"][1]
        source = "brand_templates.json (không có bill train)"
    if message_y1 is not None:
        # Lúa: cùng nguyên tắc, nhân hệ số dãn (max/trung vị message_y1) đo trên hai brand có train.
        footer_top = r4(min(0.99, message_y1 * statistics.mean(GROWTH) + 0.002))
    assert 0.0 < footer_top < 1.0, key
    # gộp vùng chồng lấn để zones gọn
    zones.sort(key=lambda z: z[1])
    merged: list[list[float]] = []
    for z in zones:
        if merged and z[1] <= merged[-1][3]:
            merged[-1][3] = max(merged[-1][3], z[3])
        else:
            merged.append(list(z))
    amount = bt["amount_style"]
    template = {
        "brand": key,
        "txn_id_pattern": bt["txn_regex"],
        "txn_id_prefix": bt["badge"] if key != "ngan_hang_sen" else "FT",
        "txn_id_date_encoding": "yy_doy" if key == "ngan_hang_sen" else "yymmdd",
        "status_text_phrases": list(bt["status_text"]),
        "amount_thousands_sep": amount["thousands_separator"],
        "amount_currency_suffix": amount["suffix"],
        "anchors": anchors,
        "zones": merged,
        "footer_top": footer_top,
        "footer_line_patterns": [footer_regex(x) for x in bt["footer_lines"]],
        "font_expected_ratio": expected,
        "font_tolerance": tol,
    }
    return template, source


def main() -> int:
    bts = json.loads((GEN / "brand_templates.json").read_text(encoding="utf-8"))
    built = {}
    for key in ("vi_mau", "ngan_hang_sen"):
        built[key] = build_brand(key, bts[key], load_train_boxes(key))
    # Lúa: không có train; dung sai lấy lớn nhất của hai brand đã đo.
    lua, lua_src = build_brand("ngan_hang_lua", bts["ngan_hang_lua"], None)
    tols = [t["font_tolerance"] for t, _ in built.values()]
    lua["font_tolerance"] = max(tols)
    built["ngan_hang_lua"] = (lua, lua_src)
    OUT.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    for key, (tpl, source) in built.items():
        tpl["font_tolerance"] = max(MIN_TOLERANCE, r4(tpl["font_tolerance"]))
        header = (
            f"# Brand_Template: {key}. Sinh bởi scripts/build-brand-templates.py\n"
            f"# GLOBAL_SEED: {GLOBAL_SEED}. Ngày sinh: {today}. Nguồn giá trị: {source}.\n"
            "# Tọa độ chuẩn hóa 0..1. Tỉ lệ cỡ chữ là xấp xỉ từ bbox trường, không phải\n"
            "# số đo dòng OCR. Chỉ thương hiệu giả lập; không có logo hay ảnh nhúng.\n"
        )
        body = yaml.safe_dump(tpl, allow_unicode=True, sort_keys=False, width=100)
        (OUT / f"{key}.yaml").write_text(header + body, encoding="utf-8", newline="\n")
        print("wrote", key, source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
