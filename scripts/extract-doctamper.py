#!/usr/bin/env python
"""Extract a seeded sample of images and masks from a DocTamper LMDB.

LMDB layout (see https://github.com/qcf-568/DocTamper/blob/main/vizlmdb.py):
  image-%09d  encoded image bytes (JPEG/PNG)
  label-%09d  encoded mask image, decode as grayscale
  num-samples (optional)

Images are written byte-for-byte as stored. Re-encoding a JPEG would destroy
the compression traces that forensic models rely on. Masks are decoded and
saved as lossless PNG with their raw pixel values; the thresholds in
data/raw/doctamper/README.md apply to those values.

Usage:
  python scripts/extract-doctamper.py [--subset DocTamperV1-FCD] [--n 2000]
"""

import argparse
import os
import random
import sys
from pathlib import Path

import cv2
import lmdb
import numpy as np

SEED = int(os.environ.get("GLOBAL_SEED", "42"))


def image_ext(buf: bytes) -> str:
    if buf[:3] == b"\xff\xd8\xff":
        return "jpg"
    if buf[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return "bin"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--subset", default="DocTamperV1-FCD")
    parser.add_argument("--n", type=int, default=2000, help="number of samples to extract")
    parser.add_argument("--src", default="data/raw/doctamper")
    parser.add_argument("--out", default="data/doctamper-extracted")
    args = parser.parse_args()

    src = Path(args.src) / args.subset
    if not (src / "data.mdb").exists():
        print(f"Không thấy {src / 'data.mdb'}. Giải nén DocTamper vào {Path(args.src)} trước.")
        return 1

    img_dir = Path(args.out) / "images"
    mask_dir = Path(args.out) / "masks"
    img_dir.mkdir(parents=True, exist_ok=True)
    mask_dir.mkdir(parents=True, exist_ok=True)

    env = lmdb.open(str(src), readonly=True, lock=False, readahead=False, meminit=False)
    with env.begin(write=False) as txn:
        raw = txn.get(b"num-samples")
        total = int(raw) if raw else env.stat()["entries"] // 2
        indices = list(range(total))
        random.Random(SEED).shuffle(indices)
        indices = sorted(indices[: args.n])

        done = skipped = 0
        for idx in indices:
            img_buf = txn.get(f"image-{idx:09d}".encode())
            lbl_buf = txn.get(f"label-{idx:09d}".encode())
            if img_buf is None or lbl_buf is None:
                skipped += 1
                continue
            mask = cv2.imdecode(np.frombuffer(lbl_buf, dtype=np.uint8), 0)
            if mask is None:
                skipped += 1
                continue
            name = f"{idx:09d}"
            (img_dir / f"{name}.{image_ext(img_buf)}").write_bytes(img_buf)
            cv2.imwrite(str(mask_dir / f"{name}.png"), mask)
            done += 1
            if done % 500 == 0:
                print(f"  {done} mẫu...")
    env.close()

    print(f"Xong: {done} mẫu, bỏ qua {skipped}, tổng trong LMDB {total}, seed {SEED}")
    print(f"Ảnh: {img_dir.resolve()}\nMask: {mask_dir.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
