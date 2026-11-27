"""Split discipline and dataset recording for the bill-reader evaluation.

Covers requirements 12.6 to 12.9 and 12.12:
- one shared seeded random post-process for every image (genuine and altered),
- validation split only for locking thresholds and configuration,
- test split runs once; a persisted marker blocks a second run,
- ``GLOBAL_SEED`` and the download date are written into dataset READMEs.

Only the simulated brands Ví Mẫu, Ngân hàng Sen and Ngân hàng Lúa are allowed.
"""

from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
SPLITS_DIR = REPO_ROOT / "data" / "splits"
POSTPROCESS_PATH = REPO_ROOT / "data" / "soibill-vn" / "generated" / "postprocess.py"
TEST_RUN_MARKER_PATH = REPO_ROOT / "data" / "metrics" / "bill-reader-test-run.json"

ALLOWED_BRANDS = ("Ví Mẫu", "Ngân hàng Sen", "Ngân hàng Lúa")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ProtocolError(Exception):
    """Base class for evaluation protocol errors."""


class PostprocessUnavailableError(ProtocolError):
    """The canonical post-process module (notebook 02) is not present."""


class TestSetAlreadyUsedError(ProtocolError):
    """The test set has already been run once."""

    __test__ = False  # not a pytest class


class SplitAccessError(ProtocolError):
    """A split was requested for a purpose it may not serve."""


# --------------------------------------------------------------------------
# Shared seeded random post-process (12.7)
# --------------------------------------------------------------------------

_SPLIT_TAGS = {"val": "valpp", "train": "trainpp", "test": "testpp"}


def postprocess_seed(global_seed: int | str, rel_path: str, split: str = "val") -> str:
    """Per-image seed string, e.g. ``"<GLOBAL_SEED>-valpp-<relative path>"``."""
    tag = _SPLIT_TAGS.get(split, f"{split}pp")
    return f"{global_seed}-{tag}-{rel_path}"


def load_postprocess(path: Path | str | None = None) -> ModuleType:
    """Load the canonical ``postprocess.py`` produced by notebook 02.

    Fails with a clear message when the file is missing; no substitute is used.
    """
    target = Path(path) if path is not None else POSTPROCESS_PATH
    if not target.is_file():
        raise PostprocessUnavailableError(
            f"Không tìm thấy bước hậu xử lý ngẫu nhiên chuẩn tại {target}. "
            "Chép postprocess.py do notebook 02 tạo ra vào đường dẫn này."
        )
    spec = importlib.util.spec_from_file_location("soibill_pp", target)
    if spec is None or spec.loader is None:
        raise PostprocessUnavailableError(f"Không nạp được {target}.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def apply_random_postprocess(
    image: Any,
    mask: Any,
    seed: str,
    module: ModuleType | None = None,
) -> tuple[Any, Any]:
    """Apply the shared post-process to one image (genuine or altered).

    Mirrors ``apply_pp`` in the notebooks: ``postprocess(img, mask, {}, seed)``
    and, for jpg output, one more chat JPEG pass.
    """
    pp = module if module is not None else load_postprocess()
    image, mask, _, params, fmt = pp.postprocess(image, mask, {}, seed)
    if fmt == "jpg":
        image = pp._jpeg(image, params["chat_jpeg_q"])
    return image, mask


# --------------------------------------------------------------------------
# Split discipline (12.8)
# --------------------------------------------------------------------------


def _read_ids(path: Path) -> list[str]:
    if not path.is_file():
        raise SplitAccessError(f"Không tìm thấy tệp chia tập: {path}")
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def read_validation_ids(splits_dir: Path | str | None = None) -> list[str]:
    """Ids in ``data/splits/val.txt``: the only split used to lock thresholds
    and configuration."""
    base = Path(splits_dir) if splits_dir is not None else SPLITS_DIR
    return _read_ids(base / "val.txt")


def read_test_ids(
    guard: "TestRunGuard",
    splits_dir: Path | str | None = None,
) -> list[str]:
    """Ids in ``data/splits/test.txt``. Requires a guard that has been
    claimed, so the test split cannot be read outside the single run."""
    if not guard.claimed:
        raise SplitAccessError(
            "Phải gọi TestRunGuard.claim() trước khi đọc tập kiểm tra."
        )
    base = Path(splits_dir) if splits_dir is not None else SPLITS_DIR
    return _read_ids(base / "test.txt")


# --------------------------------------------------------------------------
# Test-set run-once guard (12.8, 12.9)
# --------------------------------------------------------------------------


class TestRunGuard:
    """Persist a marker when the test set run starts; refuse any second run.

    The marker is never deleted or rewritten by this code.
    """

    __test__ = False  # not a pytest class

    def __init__(self, marker_path: Path | str | None = None) -> None:
        self.marker_path = Path(marker_path) if marker_path is not None else TEST_RUN_MARKER_PATH
        self.claimed = False

    def is_used(self) -> bool:
        return self.marker_path.exists()

    def claim(self, global_seed: int | str, note: str = "") -> dict[str, Any]:
        """Record the single test-set run, or raise if it already happened."""
        if self.is_used():
            raise TestSetAlreadyUsedError(self._used_message())
        record = {
            "test_set_used": True,
            "global_seed": str(global_seed),
            "date": _dt.date.today().isoformat(),
            "note": note,
        }
        self.marker_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # "x" mode fails if another process created the marker meanwhile.
            with open(self.marker_path, "x", encoding="utf-8") as fh:
                json.dump(record, fh, ensure_ascii=False, indent=2)
        except FileExistsError as exc:
            raise TestSetAlreadyUsedError(self._used_message()) from exc
        self.claimed = True
        return record

    def _used_message(self) -> str:
        detail = ""
        try:
            data = json.loads(self.marker_path.read_text(encoding="utf-8"))
            detail = f" (lần chạy ngày {data.get('date', '?')})"
        except (OSError, ValueError):
            pass
        return (
            "Tập kiểm tra đã được dùng"
            f"{detail}. Chỉ được chạy một lần; không chạy lại. "
            f"Bản ghi: {self.marker_path}"
        )


# --------------------------------------------------------------------------
# Dataset README recording (12.6)
# --------------------------------------------------------------------------

_SEED_LINE_RE = re.compile(r"^\s*GLOBAL_SEED\s*:.*$", re.IGNORECASE)
_DATE_LINE_RE = re.compile(r"^\s*Download date\s*:.*$", re.IGNORECASE)


def record_dataset_readme(
    readme_path: Path | str,
    global_seed: int | str,
    download_date: str | _dt.date,
) -> None:
    """Write ``GLOBAL_SEED`` and ``Download date`` (YYYY-MM-DD) into a README.

    Idempotent: existing lines are replaced in place, missing ones appended,
    and a second call with the same values leaves the file unchanged.
    """
    date_str = download_date.isoformat() if isinstance(download_date, _dt.date) else str(download_date)
    if not _DATE_RE.match(date_str):
        raise ValueError(f"Ngày tải phải có dạng YYYY-MM-DD, nhận được: {date_str!r}")
    _dt.date.fromisoformat(date_str)

    seed_line = f"GLOBAL_SEED: {global_seed}"
    date_line = f"Download date: {date_str}"

    path = Path(readme_path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def upsert(pattern: re.Pattern[str], new: str) -> None:
        for i, ln in enumerate(lines):
            if pattern.match(ln):
                lines[i] = new
                return
        lines.append(new)

    upsert(_SEED_LINE_RE, seed_line)
    upsert(_DATE_LINE_RE, date_line)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
