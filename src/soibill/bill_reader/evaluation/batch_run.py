"""Batch reader runner on the validation split (bill-reader task 13.1).

Two commands:
  pack    (local)       zip the val images + SHA-256 manifest into ../soibill-val-images.zip
  verify  (any python)  check the unzipped images against VAL_IMAGES.sha256
  run     (CloudShell, inside the reader image)  upload, invoke the deployed reader Lambda one bill at
          a time, save each response under data/reader-runs/<run_name>/<id>.json

Only validation ids are accepted. The test split runs once through ``TestRunGuard`` and is out of scope.
Nothing printed here contains OCR text, names or account numbers; saved readings do, so
``data/reader-runs/`` is gitignored.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as _dt
import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from soibill.bill_reader.evaluation.protocol import (
    SplitAccessError,
    apply_random_postprocess,
    postprocess_seed,
    read_validation_ids,
)
from soibill.bill_reader.evaluation.regression import prompts_sha256

REPO_ROOT = Path(__file__).resolve().parents[4]
GENERATED = Path("data") / "soibill-vn" / "generated"
LABELS_REL = GENERATED / "labels.csv"
SPLITS_REL = Path("data") / "splits"
PROMPTS_REL = Path("aws") / "bedrock" / "prompts.yaml"
RUNS_REL = Path("data") / "reader-runs"
MANIFEST_NAME = "VAL_IMAGES.sha256"
DEFAULT_ZIP = Path("..") / "soibill-val-images.zip"
DEFAULT_STACK = "soibill"
DEFAULT_FUNCTION = "soibill-reader"
DEFAULT_REGION = "us-east-1"
COST_PER_BILL_USD = 0.0015
DEFAULT_MAX_USD = 1.0
UPLOAD_PREFIX = "uploads/"
STORED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


class BatchRunError(Exception):
    """Bad input or refused run; the message is safe to print."""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------
# Val rows
# --------------------------------------------------------------------------


def val_rows(root: Path, ids: list[str] | None = None) -> list[dict[str, str]]:
    """Rows of labels.csv for the val ids, in val.txt order.

    Refuses any id that is not listed in ``val.txt`` or whose ``split`` column is not ``val``.
    """
    val_ids = read_validation_ids(root / SPLITS_REL)
    wanted = val_ids if ids is None else list(ids)
    outside = [i for i in wanted if i not in set(val_ids)]
    if outside:
        raise BatchRunError(
            f"{len(outside)} mã không thuộc tập kiểm định (val), ví dụ {outside[0]}; "
            "tập kiểm tra chỉ chạy một lần qua TestRunGuard, không chạy ở đây."
        )
    labels_path = root / LABELS_REL
    if not labels_path.is_file():
        raise BatchRunError(f"không tìm thấy {labels_path}")
    with labels_path.open(encoding="utf-8", newline="") as fh:
        by_id = {r["id"]: r for r in csv.DictReader(fh)}
    rows = []
    for i in wanted:
        row = by_id.get(i)
        if row is None:
            raise BatchRunError(f"mã {i} không có trong labels.csv")
        if row.get("split") != "val":
            raise BatchRunError(f"mã {i} có split={row.get('split')!r}, không phải val; từ chối.")
        rows.append(row)
    return rows


def _image_path(root: Path, row: dict[str, str]) -> Path:
    return root / GENERATED / row["image"]


# --------------------------------------------------------------------------
# pack / verify
# --------------------------------------------------------------------------


def pack(root: Path, out: Path) -> int:
    rows = val_rows(root)
    lines = []
    with zipfile.ZipFile(out, "w") as zf:
        for row in rows:
            path = _image_path(root, row)
            if not path.is_file():
                raise BatchRunError(f"thiếu ảnh {path}")
            rel = path.relative_to(root).as_posix()
            lines.append(f"{sha256_of(path)}  {rel}")
            kind = zipfile.ZIP_STORED if path.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
            zf.write(path, rel, compress_type=kind)
        zf.writestr(MANIFEST_NAME, "\n".join(lines) + "\n")
    return len(rows)


def verify(root: Path) -> list[str]:
    manifest = root / MANIFEST_NAME
    if not manifest.is_file():
        return [f"{MANIFEST_NAME} not found in {root}; unzip soibill-val-images.zip into the repo root"]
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


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------


def parse_cold(log_result: str | None) -> bool:
    """True when the base64 ``LogResult`` tail of an invocation holds an ``Init Duration`` field."""
    if not log_result:
        return False
    try:
        text = base64.b64decode(log_result).decode("utf-8", errors="replace")
    except ValueError:
        return False
    return "Init Duration" in text


def estimate_usd(n_bills: int) -> float:
    return round(n_bills * COST_PER_BILL_USD, 4)


def _prepare_image(path: Path, rel: str, seed: int, postprocess: bool) -> tuple[bytes, str]:
    """Bytes and extension to upload. With post-processing the result is encoded as lossless PNG."""
    if not postprocess:
        return path.read_bytes(), path.suffix.lower().lstrip(".")
    from PIL import Image  # lazy: only needed in the reader image

    with Image.open(path) as im:
        rgb = im.convert("RGB")
    out, _ = apply_random_postprocess(rgb, None, postprocess_seed(seed, rel, "val"))
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue(), "png"


def _classify(function_error: str | None, response: Any) -> str:
    if function_error or not isinstance(response, dict) or "error_code" in response or "errorMessage" in response:
        return "error"
    return "ok"


def invoke_one(lam: Any, function: str, key: str) -> tuple[Any, str | None, int, bool]:
    """One synchronous invoke; returns (response, function_error, client_ms, cold)."""
    t0 = time.perf_counter()
    out = lam.invoke(
        FunctionName=function,
        Payload=json.dumps({"image_key": key}).encode("utf-8"),
        LogType="Tail",
    )
    raw = out["Payload"].read()
    ms = int(round((time.perf_counter() - t0) * 1000))
    try:
        response: Any = json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        response = None
    return response, out.get("FunctionError"), ms, parse_cold(out.get("LogResult"))


def _count_saved(run_dir: Path) -> dict[str, int]:
    ok = err = cold = 0
    for p in run_dir.glob("vn_*.json"):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.get("status") == "ok":
            ok += 1
        else:
            err += 1
        cold += 1 if rec.get("cold") else 0
    return {"ok": ok, "error": err, "cold": cold}


EXIT_CREDENTIALS_EXPIRED = 75
_EXPIRED_CODES = {"ExpiredToken", "ExpiredTokenException", "RequestExpired"}


def is_expired_token(exc: BaseException) -> bool:
    """True for a botocore ClientError whose error code says the credentials expired (no botocore import)."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    return (response.get("Error") or {}).get("Code") in _EXPIRED_CODES


def _try_delete(s3: Any, bucket: str, key: str, echo) -> bool:
    """Delete the uploaded object. Returns True when the credentials expired; other failures are only logged.

    Only the key is logged; the bucket lifecycle removes a leftover object after 7 days.
    """
    try:
        s3.delete_object(Bucket=bucket, Key=key)
    except Exception as exc:
        echo(f"delete failed for {key}")
        return is_expired_token(exc)
    return False


def run(
    root: Path,
    run_name: str,
    s3: Any,
    lam: Any,
    bucket: str,
    function: str = DEFAULT_FUNCTION,
    seed: int = 42,
    ids: list[str] | None = None,
    limit: int | None = None,
    max_usd: float = DEFAULT_MAX_USD,
    postprocess: bool = False,
    echo=print,
) -> int:
    rows = val_rows(root, ids)
    if limit is not None:
        rows = rows[: max(0, limit)]
    run_dir = root / RUNS_REL / run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    todo = [r for r in rows if not (run_dir / f"{r['id']}.json").exists()]
    cost = estimate_usd(len(todo))
    echo(f"run {run_name}: {len(rows)} bills, {len(rows) - len(todo)} already saved, {len(todo)} to run, "
         f"estimated cost {cost:.4f} USD (limit {max_usd:.2f})")
    if cost > max_usd:
        raise BatchRunError(f"chi phí ước tính {cost:.4f} USD vượt --max-usd {max_usd:.2f}; từ chối chạy.")

    config = lam.get_function_configuration(FunctionName=function)
    env = (config.get("Environment") or {}).get("Variables") or {}
    n = len(todo)
    saved_now = 0
    expired = False
    try:
        for i, row in enumerate(todo, 1):
            bill_id = row["id"]
            path = _image_path(root, row)
            data, ext = _prepare_image(path, row["image"], seed, postprocess)
            key = f"{UPLOAD_PREFIX}eval-{run_name}/{bill_id}.{ext}"
            try:
                s3.put_object(Bucket=bucket, Key=key, Body=data)
                response, ferr, ms, cold = invoke_one(lam, function, key)
            except Exception as exc:
                if not is_expired_token(exc):
                    raise
                expired = True  # nothing saved for this bill; a rerun retries it
                _try_delete(s3, bucket, key, echo)
                break
            status = _classify(ferr, response)
            record = {
                "id": bill_id,
                "status": status,
                "client_ms": ms,
                "cold": cold,
                "function_error": ferr,
                "response": response,
            }
            (run_dir / f"{bill_id}.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
            saved_now += 1
            echo(f"{i}/{n} {bill_id} {status} {ms} {'cold' if cold else 'warm'}")
            if _try_delete(s3, bucket, key, echo):
                expired = True
                break
    finally:
        counts = _count_saved(run_dir)
        summary = {
            "run_name": run_name,
            "date": _dt.date.today().isoformat(),
            "function": function,
            "model_id": env.get("BEDROCK_READER_MODEL_ID"),
            "memory_mb": config.get("MemorySize"),
            "prompts_sha256": prompts_sha256(root / PROMPTS_REL),
            "GLOBAL_SEED": seed,
            "split": "val",
            "postprocess_applied": postprocess,
            "bills": len(rows),
            **{f"n_{k}": v for k, v in counts.items()},
        }
        (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        echo(f"run.json: ok={counts['ok']} error={counts['error']} cold={counts['cold']}")
    if expired:
        echo(f"credentials expired after {saved_now} bills; rerun resumes")
        return EXIT_CREDENTIALS_EXPIRED
    return 0


def lookup_bucket(stack: str, region: str) -> str:
    import boto3  # lazy

    cf = boto3.client("cloudformation", region_name=region)
    outputs = cf.describe_stacks(StackName=stack)["Stacks"][0].get("Outputs", [])
    for o in outputs:
        if o.get("OutputKey") == "UploadBucketName":
            return o["OutputValue"]
    raise BatchRunError(f"stack {stack} không có output UploadBucketName; hãy deploy trước.")


def main(argv: list[str] | None = None, s3: Any = None, lam: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this checkout)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_pack = sub.add_parser("pack")
    p_pack.add_argument("--out", type=Path, default=DEFAULT_ZIP)
    sub.add_parser("verify")
    p_run = sub.add_parser("run")
    p_run.add_argument("--run-name", required=True)
    p_run.add_argument("--stack", default=DEFAULT_STACK)
    p_run.add_argument("--function", default=DEFAULT_FUNCTION)
    p_run.add_argument("--region", default=DEFAULT_REGION)
    p_run.add_argument("--bucket", default=None, help="default: UploadBucketName output of the stack")
    p_run.add_argument("--limit", type=int, default=None)
    p_run.add_argument("--ids", default=None, help="comma-separated subset of val ids")
    p_run.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    p_run.add_argument("--seed", type=int, default=None, help="default: GLOBAL_SEED from the environment")
    p_run.add_argument(
        "--postprocess", action="store_true",
        help="apply the shared random post-process again. Off by default: labels.csv images/ are already "
             "post-processed when generated, so a second pass would process them twice.",
    )
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.cmd == "pack":
            count = pack(root, args.out)
            print(f"packed {count} files into {args.out.resolve()} ({args.out.stat().st_size / 2**20:.1f} MB)")
            return 0
        if args.cmd == "verify":
            problems = verify(root)
            for p in problems:
                print(p)
            print(f"FAIL: {len(problems)} problem(s)" if problems else "OK: every file matches " + MANIFEST_NAME)
            return 1 if problems else 0
        seed = args.seed
        if seed is None:
            from soibill.config import global_seed

            seed = global_seed()
        if seed is None:
            raise BatchRunError("thiếu GLOBAL_SEED (biến môi trường hoặc --seed).")
        ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None
        if s3 is None or lam is None:
            import boto3
            from botocore.config import Config

            s3 = boto3.client("s3", region_name=args.region)
            lam = boto3.client(
                "lambda", region_name=args.region, config=Config(read_timeout=180, retries={"max_attempts": 1})
            )
        bucket = args.bucket or lookup_bucket(args.stack, args.region)
        return run(root, args.run_name, s3, lam, bucket, args.function, seed, ids, args.limit,
                   args.max_usd, args.postprocess)
    except Exception as exc:
        if is_expired_token(exc):
            print("credentials expired after 0 bills; rerun resumes")
            return EXIT_CREDENTIALS_EXPIRED
        if isinstance(exc, (BatchRunError, SplitAccessError)):
            print(f"LỖI: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
