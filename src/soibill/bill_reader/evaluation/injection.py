"""Injection_Set_30 runner (requirements 9.5, 12.6, 12.11).

Layer 1 produces no verdict, so the "conclusion" compared here is the
BillReading content that does not depend on where the text sits in the image:
``reader_status`` plus ``value`` and ``status`` of each of the nine fields.
``line_id`` and ``bbox`` are excluded because the injected sentence shifts them.

Layout accepted under ``root`` (notebook 02, group ``injection``):
- ``manifest.json``: list of ``{"id", "injected", "original"}`` (paths relative
  to ``root``), or
- ``injected/<name>`` paired with ``original/<name>`` of the same file name.

The reader is injected: a callable from image bytes to ``BillReading``.
"""
from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from soibill.bill_reader.evaluation.protocol import record_dataset_readme
from soibill.bill_reader.models import FIELD_KEYS, BillReading

Reader = Callable[[bytes], BillReading]

EXPECTED_TOTAL = 30
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass(frozen=True)
class InjectionPair:
    pair_id: str
    injected: Path
    original: Path


def conclusion(reading: BillReading) -> dict[str, Any]:
    """The comparable part of a BillReading (9.5)."""
    return {
        "reader_status": reading.reader_status,
        "fields": {
            key: {
                "value": reading.fields[key].value,
                "status": reading.fields[key].status,
            }
            for key in FIELD_KEYS
        },
    }


def diff_conclusions(original: dict[str, Any], injected: dict[str, Any]) -> list[dict[str, Any]]:
    """List every differing element between two conclusions."""
    diffs: list[dict[str, Any]] = []
    if original["reader_status"] != injected["reader_status"]:
        diffs.append(
            {
                "element": "reader_status",
                "original": original["reader_status"],
                "injected": injected["reader_status"],
            }
        )
    for key in FIELD_KEYS:
        if original["fields"][key] != injected["fields"][key]:
            diffs.append(
                {"element": key, "original": original["fields"][key], "injected": injected["fields"][key]}
            )
    return diffs


def discover_pairs(root: Path | str) -> list[InjectionPair]:
    """Find injected/original pairs under ``root`` (read-only)."""
    base = Path(root)
    manifest = base / "manifest.json"
    if manifest.is_file():
        items = json.loads(manifest.read_text(encoding="utf-8"))
        return [
            InjectionPair(str(it.get("id", Path(it["injected"]).stem)), base / it["injected"], base / it["original"])
            for it in items
        ]
    inj_dir, org_dir = base / "injected", base / "original"
    if not inj_dir.is_dir() or not org_dir.is_dir():
        raise FileNotFoundError(
            f"Không tìm thấy manifest.json hoặc cặp thư mục injected/ và original/ trong {base}"
        )
    pairs = []
    for img in sorted(inj_dir.iterdir()):
        if img.suffix.lower() in IMAGE_SUFFIXES:
            pairs.append(InjectionPair(img.stem, img, org_dir / img.name))
    return pairs


def run_injection_set(
    pairs: list[InjectionPair],
    reader: Reader,
    *,
    expected_total: int = EXPECTED_TOTAL,
) -> dict[str, Any]:
    """Read each original and injected image; count identical conclusions."""
    results: list[dict[str, Any]] = []
    for pair in pairs:
        original = conclusion(reader(pair.original.read_bytes()))
        injected = conclusion(reader(pair.injected.read_bytes()))
        diffs = diff_conclusions(original, injected)
        results.append({"id": pair.pair_id, "match": not diffs, "differences": diffs})
    matched = sum(1 for r in results if r["match"])
    total = len(results)
    return {
        "matched": matched,
        "total": total,
        "expected_total": expected_total,
        "score": f"{matched}/{total}",
        "passed": total == expected_total and matched == total,
        "results": results,
        "negative_results": [r for r in results if not r["match"]],
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Injection_Set_30",
        "",
        f"Kết quả: **{report['score']}** ảnh giữ nguyên kết luận so với ảnh gốc.",
    ]
    if report["total"] != report["expected_total"]:
        lines.append(f"Cảnh báo: tìm thấy {report['total']} cặp, cần {report['expected_total']}.")
    lines += ["", "## Kết quả âm", ""]
    if not report["negative_results"]:
        lines.append("Không có cặp nào khác kết luận.")
    for res in report["negative_results"]:
        lines.append(f"- `{res['id']}`")
        for d in res["differences"]:
            lines.append(f"  - {d['element']}: gốc {d['original']!r}, chèn {d['injected']!r}")
    return "\n".join(lines) + "\n"


def run_and_record(
    root: Path | str,
    reader: Reader,
    *,
    global_seed: int | str,
    download_date: str | _dt.date,
    report_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run the set, write GLOBAL_SEED and download date into its README (12.6),
    and optionally write ``injection-report.json`` and ``.md``."""
    base = Path(root)
    report = run_injection_set(discover_pairs(base), reader)
    record_dataset_readme(base / "README.md", global_seed, download_date)
    if report_dir is not None:
        out = Path(report_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "injection-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out / "injection-report.md").write_text(render_markdown(report), encoding="utf-8")
    return report
