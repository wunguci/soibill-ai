#!/usr/bin/env bash
# Run the deployed bill reader on the 195 validation bills from AWS CloudShell and save the readings.
# Saved files: data/reader-runs/<run-name>/<id>.json and run.json (gitignored: they hold OCR text and names).
#
# One-time setup on the laptop (repo root):
#   .venv\Scripts\python -m soibill.bill_reader.evaluation.batch_run pack     # writes ..\soibill-val-images.zip
# One-time setup in CloudShell (us-east-1):
#   1. Actions > Upload file > soibill-val-images.zip   (lands in ~)
#   2. cd ~/soibill-ai && git pull && unzip -o ~/soibill-val-images.zip
#   3. sam build            # builds the image readerfunction:soibill used below
#   4. bash scripts/run-reader-batch.sh verify        # every image must match VAL_IMAGES.sha256
# Run (sequential, resumable: rerun the same command after credentials expire):
#   bash scripts/run-reader-batch.sh run --run-name val-nova2lite-20261127 --limit 3     # small trial
#   bash scripts/run-reader-batch.sh run --run-name val-nova2lite-20261127
# Options of `run`: --ids a,b,c  --limit N  --max-usd 1.0  --bucket NAME  --function soibill-reader
#   --stack soibill  --seed N  --postprocess (off by default, see batch_run.py)
# Cost: about 0.0015 USD per bill, about 0.30 USD for the 195 bills. Progress lines: i/n id status ms cold|warm.
# Results are copied back through the read-write mount; then copy data/reader-runs/<run-name> to the laptop
# (for example `zip -r run.zip data/reader-runs/<run-name>` and Actions > Download file).
# Exit code 75 means the credentials expired mid-run: `run` repeats with fresh credentials, at most 20 rounds.
set -u
cd "$(dirname "$0")/.."
export AWS_PAGER=""
rounds=1
[ "${1:-}" = "run" ] && rounds=20
rc=0
for round in $(seq 1 "$rounds"); do
  ( set -o pipefail
    eval "$(aws configure export-credentials --format env)"
    docker run --rm -v "$PWD":/w \
      -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN -e AWS_REGION=us-east-1 \
      -e GLOBAL_SEED="${GLOBAL_SEED:-42}" -e HOME=/tmp -e PYTHONUNBUFFERED=1 \
      -e PYTHONPATH=/w/src:/var/task -w /w \
      --entrypoint python readerfunction:soibill -m soibill.bill_reader.evaluation.batch_run "$@" 2>&1 \
      | grep -v "RapidOCR\] main.py" )
  rc=$?
  [ $rc -eq 75 ] || break
  echo "credentials refreshed, round $round"
done
exit $rc
