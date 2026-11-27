"""Dựng lại và kiểm tra sổ giả lập data/soibill-vn/ledger-mock/ledger.json.

Nguồn sự thật là ledger.json do notebook 02 sinh trên Kaggle (khớp với ảnh đã render).
Script này dựng sổ kỳ vọng từ data/soibill-vn/generated/labels.csv:
  - mỗi bill genuine và f4 (train/val/test), cộng demo_genuine và demo_f4, có in_ledger=1
    -> một bản ghi; số tiền là ledger_amount (F4: số tiền CHƯA nâng, khác số hiện trên ảnh);
  - f1, f3_perfect, f3_error, f2_base, demo_f3 và các bản sinh đôi injection không vào sổ,
    mã giao dịch của F3 không bao giờ xuất hiện trong sổ.
labels.csv chỉ giữ tên người gửi rút gọn ("HO NGOC L.") và giờ phút, nên hai trường này
chỉ được so theo tiền tố; các trường còn lại so chính xác.

Mặc định chạy --check (không ghi). Chỉ --write mới ghi đè ledger.json.
Mã thoát: 0 khớp, 1 lệch hoặc vi phạm kiểm tra.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VN = ROOT / "data" / "soibill-vn"
LABELS = VN / "generated" / "labels.csv"
LEDGER = VN / "ledger-mock" / "ledger.json"

BRANDS = {"vi_mau", "ngan_hang_sen", "ngan_hang_lua"}
LEDGER_KINDS = {"genuine", "f4", "demo_genuine", "demo_f4"}
KEYS = ["seller_id", "txn_id", "amount_vnd", "datetime", "sender_name",
        "receiver_account_last4", "brand"]
LONG_DIGITS = re.compile(r"\d{5,}")

csv.field_size_limit(sys.maxsize)


def build_expected() -> tuple[list[dict], list[dict]]:
    """Trả về (bản ghi kỳ vọng, các hàng F3 để kiểm tra rò rỉ)."""
    expected, f3_rows = [], []
    with LABELS.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            kind = row["kind"]
            if kind.startswith("f3") or kind == "demo_f3":
                f3_rows.append(row)
            if kind not in LEDGER_KINDS:
                continue
            if row["in_ledger"] != "1":
                continue
            gt = json.loads(row["gt"])
            expected.append({
                "seller_id": row["seller_id"],
                "txn_id": row["ledger_txn_id"],
                "amount_vnd": int(row["ledger_amount"]),
                "datetime": gt["datetime"],
                "sender_name": gt["sender_name"],
                "receiver_account_last4": gt["receiver_account_last4"],
                "brand": row["brand"],
                "_kind": kind,
                "_split": row["split"],
                "_shown": int(gt["amount_vnd"]),
            })
    return expected, f3_rows


def compare(expected: list[dict], actual: list[dict]) -> list[str]:
    problems: list[str] = []
    exp = {e["txn_id"]: e for e in expected}
    act = {a["txn_id"]: a for a in actual}
    if len(exp) != len(expected):
        problems.append(f"txn_id trùng trong sổ kỳ vọng: {len(expected) - len(exp)}")
    if len(act) != len(actual):
        problems.append(f"txn_id trùng trong ledger.json: {len(actual) - len(act)}")
    problems.append(f"INFO số bản ghi: kỳ vọng={len(expected)}, ledger.json={len(actual)}")
    missing = sorted(set(exp) - set(act))
    extra = sorted(set(act) - set(exp))
    if missing:
        problems.append(f"thiếu {len(missing)} txn_id trong ledger.json: {missing[:5]}")
    if extra:
        problems.append(f"thừa {len(extra)} txn_id trong ledger.json: {extra[:5]}")
    for t in sorted(set(exp) & set(act)):
        e, a = exp[t], act[t]
        for k in ("seller_id", "amount_vnd", "receiver_account_last4", "brand"):
            if e[k] != a[k]:
                problems.append(f"{t}: {k} lệch (kỳ vọng {e[k]!r}, thực tế {a[k]!r})")
        if a["datetime"][:16] != e["datetime"][:16]:
            problems.append(f"{t}: datetime lệch ({e['datetime']} vs {a['datetime']})")
        prefix = e["sender_name"].rstrip(".")
        if not a["sender_name"].startswith(prefix):
            problems.append(f"{t}: sender_name không khớp tiền tố ({e['sender_name']} vs {a['sender_name']})")
    return problems


def verify(actual: list[dict], expected: list[dict], f3_rows: list[dict]) -> list[str]:
    errs: list[str] = []
    f3_txn = {r["ledger_txn_id"] for r in f3_rows if r["ledger_txn_id"]}
    f3_txn |= {json.loads(r["gt"]).get("txn_id") for r in f3_rows if r["gt"]}
    f3_txn.discard(None)
    f3_txn.discard("")
    shown = {e["txn_id"]: e for e in expected}
    for a in actual:
        t = a["txn_id"]
        if list(a) != KEYS:
            errs.append(f"{t}: khóa không đúng thứ tự/đủ bộ: {list(a)}")
        if a["brand"] not in BRANDS:
            errs.append(f"{t}: thương hiệu ngoài ba thương hiệu giả lập: {a['brand']!r}")
        if t in f3_txn:
            errs.append(f"{t}: txn_id của bill Group_F3 có trong sổ")
        if not re.fullmatch(r"\d{4}", str(a["receiver_account_last4"])):
            errs.append(f"{t}: receiver_account_last4 không phải đúng 4 chữ số")
        for k in ("sender_name", "brand"):
            if LONG_DIGITS.search(str(a[k])):
                errs.append(f"{t}: {k} chứa chuỗi từ 5 chữ số trở lên")
        e = shown.get(t)
        if e and e["_kind"] in ("f4", "demo_f4") and a["amount_vnd"] == e["_shown"]:
            errs.append(f"{t}: F4 trong sổ bằng số tiền hiện trên ảnh (phải là số chưa nâng)")
        if e and e["_kind"] in ("genuine", "demo_genuine") and a["amount_vnd"] != e["_shown"]:
            errs.append(f"{t}: bill thật có số tiền sổ khác số tiền hiện trên ảnh")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="so sánh, không ghi (mặc định)")
    g.add_argument("--write", action="store_true", help="ghi đè ledger.json bằng sổ dựng lại")
    args = ap.parse_args()

    expected, f3_rows = build_expected()
    if args.write:
        out = [{k: e[k] for k in KEYS} for e in expected]
        errs = verify(out, expected, f3_rows)
        if errs:
            print("\n".join(errs[:20]))
            print(f"KHÔNG ghi: {len(errs)} vi phạm")
            return 1
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Đã ghi {len(out)} bản ghi vào {LEDGER}")
        return 0

    actual = json.loads(LEDGER.read_text(encoding="utf-8"))
    problems = compare(expected, actual)
    errs = verify(actual, expected, f3_rows)
    kinds: dict[str, int] = {}
    for e in expected:
        kinds[f"{e['_kind']}/{e['_split']}"] = kinds.get(f"{e['_kind']}/{e['_split']}", 0) + 1
    print("Kỳ vọng theo kind/split:", dict(sorted(kinds.items())))
    for p in problems + errs:
        print(p)
    bad = [p for p in problems if not p.startswith("INFO")] + errs
    print("KẾT QUẢ:", "LỆCH" if bad else "KHỚP", f"({len(bad)} vấn đề)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
