"""Chạy OCR sản xuất trên bill genuine TRAIN, chỉ lưu hình học dòng (không lưu chữ).

Mục đích (ledger-reconcile, tác vụ 13.2): cho build-brand-templates.py biết các dải y
mà dòng OCR thật xuất hiện, để vùng hợp lệ (zones) phủ cả phần đầu ứng dụng.

- Chỉ đọc kind == genuine và split == train; từ chối mọi id không nằm trong data/splits/train.txt.
- Mỗi bill lưu: y tâm, y_min, y_max chuẩn hóa (0..1) của từng dòng, không có văn bản.
- Chạy lại được: bill đã có trong file được bỏ qua; file ghi lại sau mỗi 20 bill.
- Cùng thiết lập Lambda: validate_and_prepare, recognize (PP-OCRv5 latin, 2 luồng, use_cls=False).
- GLOBAL_SEED = 42 dùng cho mẫu ngẫu nhiên khi đặt --max-per-brand (mặc định: toàn bộ).

Chạy: .venv\\Scripts\\python scripts\\ocr-train-lines.py [--max-per-brand N]
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from datetime import date
from pathlib import Path

GLOBAL_SEED = 42
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
GEN = ROOT / "data" / "soibill-vn" / "generated"
OUT = GEN / "ocr_train_lines.json"
TRAIN_IDS = ROOT / "data" / "splits" / "train.txt"
OCR_TIMEOUT_S = 30.0
OCR_MODELS = {
    "det": "ch_PP-OCRv5_det_mobile",
    "rec": "latin_PP-OCRv5_rec_mobile",
    "det_limit_side_len": 1280,
    "threads": 2,
    "use_cls": False,
}


def select_bills(max_per_brand: int | None) -> list[dict[str, str]]:
    train_ids = set(TRAIN_IDS.read_text(encoding="utf-8").split())
    rows = []
    with open(GEN / "labels.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["split"] != "train" or row["kind"] != "genuine":
                continue
            if row["id"] not in train_ids:
                raise SystemExit(f"{row['id']} không có trong data/splits/train.txt: từ chối")
            rows.append(row)
    if max_per_brand:
        rng = random.Random(GLOBAL_SEED)
        picked = []
        for brand in sorted({r["brand"] for r in rows}):
            group = [r for r in rows if r["brand"] == brand]
            if len(group) > max_per_brand:
                group = rng.sample(group, max_per_brand)
            picked.extend(group)
        rows = picked
    return rows


def save(data: dict) -> None:
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    tmp.replace(OUT)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-brand", type=int, default=None)
    args = ap.parse_args()

    from soibill.bill_reader import ocr
    from soibill.utils.image_utils import ImageError, validate_and_prepare

    rows = select_bills(args.max_per_brand)
    if OUT.exists():
        data = json.loads(OUT.read_text(encoding="utf-8"))
    else:
        data = {"bills": {}, "failures": {}}
    data.update(
        {"global_seed": GLOBAL_SEED, "date": date.today().isoformat(), "ocr_models": OCR_MODELS,
         "max_per_brand": args.max_per_brand}
    )
    data.setdefault("failures", {})
    bills = data["bills"]
    todo = [r for r in rows if r["id"] not in bills]
    print(f"{len(rows)} bill genuine train, còn {len(todo)} cần OCR", flush=True)
    ocr.warm_up()
    t0 = time.time()
    for n, row in enumerate(todo, 1):
        raw = (GEN / row["image"]).read_bytes()
        prepared = validate_and_prepare(raw)
        if isinstance(prepared, ImageError):
            data["failures"][row["id"]] = prepared.value
            continue
        lines = ocr.recognize(prepared, timeout_s=OCR_TIMEOUT_S)
        if isinstance(lines, ocr.OcrError):
            data["failures"][row["id"]] = lines.value
            continue
        h = prepared.height
        bills[row["id"]] = {
            "brand": row["brand"],
            "lines": [
                [
                    round((l.bbox.y_min + l.bbox.y_max) / 2 / h, 4),
                    round(l.bbox.y_min / h, 4),
                    round(l.bbox.y_max / h, 4),
                ]
                for l in lines
            ],
        }
        if n % 20 == 0 or n == len(todo):
            data["elapsed_s_last_run"] = round(time.time() - t0, 1)
            save(data)
            el = time.time() - t0
            print(f"{n}/{len(todo)} ({el:.0f}s, còn ~{el / n * (len(todo) - n):.0f}s)", flush=True)
    data["elapsed_s_last_run"] = round(time.time() - t0, 1)
    save(data)
    print(f"xong: {len(bills)} bill, {len(data['failures'])} lỗi, {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
