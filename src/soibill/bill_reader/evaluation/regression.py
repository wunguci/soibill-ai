"""Regression_Set_20 check (requirements 12.4 and 12.5).

Run after ``aws/bedrock/prompts.yaml`` changes::

    python -m soibill.bill_reader.evaluation.regression            # compare
    python -m soibill.bill_reader.evaluation.regression --record   # write the reference

Comparison is per Field_Key and per bill. A key regresses when any bill that was
correct in the reference run is now wrong, even if another bill improved. The run
fails and names each regressed key with its previous and current Field_Accuracy.

Inputs (nothing is invented when they are missing; the exit code is non-zero):
- ``data/splits/regression-set-20.json``: ``{"bills": [{"id", "image", "labels"}]}``,
  exactly 20 bills; ``image`` is relative to the repo root; ``labels`` maps Field_Key
  to the expected value or null (same convention as ``metrics.field_matches``).
- ``data/metrics/bill-reader-regression-reference.json``: per-bill per-key correctness
  and the sha256 of the prompts file the reference was made with.

Exit codes: 0 pass, 1 regression, 2 input missing/invalid or reader failure.
The test split is never read.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from soibill.bill_reader.evaluation.metrics import field_matches
from soibill.bill_reader.models import FIELD_KEYS, BillReading

REPO_ROOT = Path(__file__).resolve().parents[4]
REGRESSION_SET_PATH = REPO_ROOT / "data" / "splits" / "regression-set-20.json"
REFERENCE_PATH = REPO_ROOT / "data" / "metrics" / "bill-reader-regression-reference.json"
PROMPTS_PATH = REPO_ROOT / "aws" / "bedrock" / "prompts.yaml"
REGRESSION_SET_SIZE = 20

EXIT_PASS, EXIT_REGRESSION, EXIT_INPUT_ERROR = 0, 1, 2

# A reader maps an image path to a BillReading. Injectable for tests.
Reader = Callable[[Path], BillReading]


class RegressionInputError(Exception):
    """The set, the reference or the reader is missing or unusable."""


@dataclass(frozen=True)
class KeyRegression:
    key: str
    previous: float  # Field_Accuracy percent, one decimal
    current: float
    previous_correct: int
    current_correct: int
    regressed_bills: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "previous": self.previous,
            "current": self.current,
            "previous_correct": self.previous_correct,
            "current_correct": self.current_correct,
            "regressed_bills": list(self.regressed_bills),
        }


@dataclass(frozen=True)
class RegressionReport:
    n_bills: int
    accuracy: dict[str, dict[str, float]] = field(default_factory=dict)  # key -> previous/current
    regressions: tuple[KeyRegression, ...] = ()
    prompts_changed: bool = True

    @property
    def failed(self) -> bool:
        return bool(self.regressions)

    def render(self) -> str:
        lines = [
            f"Regression_Set_20: {self.n_bills} bills. "
            + ("FAILED (regression error)" if self.failed else "PASSED"),
            "",
            "Field_Key | previous | current",
        ]
        for key in FIELD_KEYS:
            a = self.accuracy.get(key)
            if a:
                lines.append(f"{key} | {a['previous']:.1f}% | {a['current']:.1f}%")
        if self.failed:
            lines += ["", "Regressed keys:"]
            for r in self.regressions:
                lines.append(
                    f"- {r.key}: previous {r.previous:.1f}% ({r.previous_correct}/{self.n_bills}), "
                    f"current {r.current:.1f}% ({r.current_correct}/{self.n_bills}); "
                    f"bills now wrong: {', '.join(r.regressed_bills)}"
                )
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_bills": self.n_bills,
            "failed": self.failed,
            "prompts_changed": self.prompts_changed,
            "accuracy": self.accuracy,
            "regressions": [r.to_dict() for r in self.regressions],
        }


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def prompts_sha256(path: Path | str = PROMPTS_PATH) -> str:
    p = Path(path)
    if not p.is_file():
        raise RegressionInputError(f"Không tìm thấy tệp prompt: {p}")
    # CRLF -> LF so a Windows checkout (core.autocrlf) hashes the same as the deployed LF file
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _load_json(path: Path, what: str) -> Any:
    if not path.is_file():
        raise RegressionInputError(f"Không tìm thấy {what}: {path}. Không bịa kết quả; dừng lại.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RegressionInputError(f"Không đọc được {what} ({path}): {exc}") from exc


def load_regression_set(path: Path | str = REGRESSION_SET_PATH) -> list[dict[str, Any]]:
    data = _load_json(Path(path), "danh sách Regression_Set_20")
    bills = data.get("bills") if isinstance(data, dict) else None
    if not isinstance(bills, list):
        raise RegressionInputError(f"{path}: thiếu danh sách 'bills'.")
    ids = []
    for b in bills:
        if not (isinstance(b, dict) and isinstance(b.get("id"), str)
                and isinstance(b.get("image"), str) and isinstance(b.get("labels"), dict)):
            raise RegressionInputError(f"{path}: mỗi bill cần 'id', 'image', 'labels'.")
        ids.append(b["id"])
    if len(bills) != REGRESSION_SET_SIZE or len(set(ids)) != len(ids):
        raise RegressionInputError(
            f"{path}: cần đúng {REGRESSION_SET_SIZE} bill khác nhau, có {len(bills)}."
        )
    return bills


def load_reference(path: Path | str = REFERENCE_PATH) -> dict[str, Any]:
    data = _load_json(Path(path), "lần chạy tham chiếu")
    bills = data.get("bills") if isinstance(data, dict) else None
    if not isinstance(bills, dict) or not isinstance(data.get("prompts_sha256"), str):
        raise RegressionInputError(f"{path}: thiếu 'bills' hoặc 'prompts_sha256'.")
    return data


# --------------------------------------------------------------------------
# Running and comparing
# --------------------------------------------------------------------------


def run_reader(
    bills: list[dict[str, Any]], reader: Reader, root: Path = REPO_ROOT
) -> dict[str, dict[str, bool]]:
    """Per-bill per-key correctness. A reader failure aborts: it is not a wrong answer."""
    result: dict[str, dict[str, bool]] = {}
    for b in bills:
        image = root / b["image"]
        if not image.is_file() and not getattr(reader, "offline", False):
            raise RegressionInputError(f"Không tìm thấy ảnh của bill {b['id']}: {image}")
        try:
            reading = reader(image)
        except Exception as exc:  # noqa: BLE001 - report which bill failed
            raise RegressionInputError(f"Reader lỗi ở bill {b['id']}: {exc!r}") from exc
        result[b["id"]] = {k: field_matches(reading, k, b["labels"]) for k in FIELD_KEYS}
    return result


def _pct(correct: int, n: int) -> float:
    return round(100.0 * correct / n, 1) if n else 0.0


def compare(
    reference: Mapping[str, Mapping[str, bool]],
    current: Mapping[str, Mapping[str, bool]],
    prompts_changed: bool = True,
) -> RegressionReport:
    missing = sorted(set(reference) - set(current))
    if missing or set(current) - set(reference):
        raise RegressionInputError(
            "Danh sách bill khác lần chạy tham chiếu: "
            f"thiếu {missing}, thừa {sorted(set(current) - set(reference))}."
        )
    ids = sorted(reference)
    accuracy: dict[str, dict[str, float]] = {}
    regressions: list[KeyRegression] = []
    for key in FIELD_KEYS:
        if any(key not in reference[b] for b in ids):
            raise RegressionInputError(f"Lần chạy tham chiếu thiếu khóa {key}.")
        prev = sum(bool(reference[b][key]) for b in ids)
        cur = sum(bool(current[b][key]) for b in ids)
        accuracy[key] = {"previous": _pct(prev, len(ids)), "current": _pct(cur, len(ids))}
        lost = tuple(b for b in ids if reference[b][key] and not current[b][key])
        if lost:
            regressions.append(
                KeyRegression(key, _pct(prev, len(ids)), _pct(cur, len(ids)), prev, cur, lost)
            )
    return RegressionReport(len(ids), accuracy, tuple(regressions), prompts_changed)


def record_reference(
    reader: Reader,
    set_path: Path | str = REGRESSION_SET_PATH,
    reference_path: Path | str = REFERENCE_PATH,
    prompts_path: Path | str = PROMPTS_PATH,
    root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Write a new reference run. Only called with an explicit ``--record``."""
    bills = load_regression_set(set_path)
    record = {
        "set": "Regression_Set_20",
        "date": _dt.date.today().isoformat(),
        "prompts_sha256": prompts_sha256(prompts_path),
        "bills": run_reader(bills, reader, root),
    }
    out = Path(reference_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def run_regression(
    reader: Reader,
    set_path: Path | str = REGRESSION_SET_PATH,
    reference_path: Path | str = REFERENCE_PATH,
    prompts_path: Path | str = PROMPTS_PATH,
    root: Path = REPO_ROOT,
) -> RegressionReport:
    """Load the set and the reference, run the reader on all 20 bills, compare."""
    bills = load_regression_set(set_path)
    reference = load_reference(reference_path)
    sha = prompts_sha256(prompts_path)
    current = run_reader(bills, reader, root)
    return compare(reference["bills"], current, prompts_changed=sha != reference["prompts_sha256"])


# --------------------------------------------------------------------------
# Default reader and CLI
# --------------------------------------------------------------------------


def default_reader(image: Path) -> BillReading:
    """Local pipeline: validate, OCR, Nova extraction, verification (needs AWS access)."""
    from soibill.bill_reader import extractor, ocr, verifier
    from soibill.bill_reader.models import (
        READER_STATUS_OK,
        ImageSize,
        all_unreadable_fields,
    )
    from soibill.utils.image_utils import ImageError, validate_and_prepare

    prepared = validate_and_prepare(Path(image).read_bytes())
    if isinstance(prepared, ImageError):
        raise RuntimeError(f"ảnh không hợp lệ: {prepared.value}")
    size = ImageSize(prepared.width, prepared.height)
    lines = ocr.recognize(prepared)
    if isinstance(lines, ocr.OcrError) or not lines:
        return BillReading(all_unreadable_fields(), [], size, "OCR_FAILED")
    extracted = extractor.extract(prepared.data, lines)
    if isinstance(extracted, extractor.ExtractorError):
        return BillReading(all_unreadable_fields(), lines, size, extracted.value)
    return BillReading(verifier.verify_all(extracted, lines), lines, size, READER_STATUS_OK)


def main(argv: list[str] | None = None, reader: Reader | None = None) -> int:
    ap = argparse.ArgumentParser(description="Regression_Set_20 check (bill-reader 12.4, 12.5)")
    ap.add_argument("--record", action="store_true", help="write the reference run (explicit)")
    ap.add_argument("--set", default=str(REGRESSION_SET_PATH))
    ap.add_argument("--reference", default=str(REFERENCE_PATH))
    ap.add_argument("--prompts", default=str(PROMPTS_PATH))
    ap.add_argument("--root", default=str(REPO_ROOT), help="base directory of image paths")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--from-run", default=None,
                    help="saved run directory (data/reader-runs/<run>): use its <id>.json readings, no AWS call")
    args = ap.parse_args(argv)
    rd = reader or default_reader
    if args.from_run:
        from soibill.bill_reader.evaluation.run_report import saved_run_reader

        rd = saved_run_reader(args.from_run)
    try:
        if args.record:
            rec = record_reference(rd, args.set, args.reference, args.prompts, Path(args.root))
            print(f"Đã ghi lần chạy tham chiếu: {args.reference} (prompt sha256 {rec['prompts_sha256'][:12]})")
            return EXIT_PASS
        report = run_regression(rd, args.set, args.reference, args.prompts, Path(args.root))
    except RegressionInputError as exc:
        print(f"LỖI ĐẦU VÀO: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) if args.json else report.render())
    return EXIT_REGRESSION if report.failed else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())

