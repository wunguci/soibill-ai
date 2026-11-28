"""Pack and verify the files that git does not hold, so a teammate can continue the project.

From the repo root:
  python scripts/handoff_data.py pack      # writes ../soibill-handoff-data.zip
  python scripts/handoff_data.py verify    # after unzipping the archive into the repo root

The archive holds the forensics model and the SoiBill-VN images (about 620 MB) plus HANDOFF_DATA.sha256,
a SHA-256 for every file. verify recomputes each hash and exits with code 1 on any missing or changed file.
Raw datasets (data/raw, about 32 GB) are not included: only the Kaggle notebooks read them.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

MANIFEST_NAME = "HANDOFF_DATA.sha256"
INCLUDED = (
    "models/forensics/model.onnx",
    "data/soibill-vn/generated/images",
    "data/soibill-vn/generated/clean",
    "data/soibill-vn/generated/masks",
    "data/soibill-vn/generated/edited_clean",
    "data/soibill-vn/generated/f2_pending",
)
STORED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".zip"}  # already compressed


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect(root: Path, included=INCLUDED) -> list[Path]:
    files: list[Path] = []
    for rel in included:
        target = root / rel
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            files.extend(p for p in sorted(target.rglob("*")) if p.is_file() and "__pycache__" not in p.parts)
        else:
            raise FileNotFoundError(f"missing {rel}")
    return files


def pack(root: Path, out: Path, included=INCLUDED) -> int:
    files = collect(root, included)
    lines = []
    with zipfile.ZipFile(out, "w") as zf:
        for path in files:
            rel = path.relative_to(root).as_posix()
            lines.append(f"{sha256_of(path)}  {rel}")
            kind = zipfile.ZIP_STORED if path.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            zf.write(path, rel, compress_type=kind)
        zf.writestr(MANIFEST_NAME, "\n".join(lines) + "\n")
    return len(files)


def verify(root: Path) -> list[str]:
    manifest = root / MANIFEST_NAME
    if not manifest.is_file():
        return [f"{MANIFEST_NAME} not found in {root}; unzip the archive into the repo root"]
    problems = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected, rel = line.split("  ", 1)
        path = root / rel
        if not path.is_file():
            problems.append(f"missing  {rel}")
        elif sha256_of(path) != expected:
            problems.append(f"changed  {rel}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_pack = sub.add_parser("pack")
    p_pack.add_argument("--out", type=Path, default=Path("..") / "soibill-handoff-data.zip")
    sub.add_parser("verify")
    args = parser.parse_args(argv)
    root = Path.cwd()
    if args.cmd == "pack":
        count = pack(root, args.out)
        size_mb = args.out.stat().st_size / 2**20
        print(f"packed {count} files into {args.out.resolve()} ({size_mb:.0f} MB)")
        return 0
    problems = verify(root)
    for problem in problems:
        print(problem)
    if problems:
        print(f"FAIL: {len(problems)} problem(s)")
        return 1
    print("OK: every file matches HANDOFF_DATA.sha256")
    return 0


if __name__ == "__main__":
    sys.exit(main())
