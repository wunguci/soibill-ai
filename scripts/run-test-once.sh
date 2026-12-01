#!/usr/bin/env bash
# The ONE run of the test split, from AWS CloudShell (docs/TEST_RUN.md has every step and the checklist).
#   bash scripts/run-test-once.sh verify                                  # images match TEST_IMAGES.sha256
#   bash scripts/run-test-once.sh layers --run-name <VAL_RUN>             # rehearsal on VAL: consistency + ledger Lambdas
#   bash scripts/run-test-once.sh run --run-name test-final --confirm-once   # THE test run (668 bills), resumable
# `run` creates data/metrics/bill-reader-test-run.json (the one-time marker) and never deletes it. Rerun the SAME
# command with the SAME --run-name to resume after expired credentials. Any other run name is refused.
# Exit code 75 = credentials expired: this script repeats with fresh credentials, at most 20 rounds.
# Cost: about 0.0015 USD per bill for the reader (about 1 USD for 668 bills), a few cents for the other Lambdas.
set -u
cd "$(dirname "$0")/.."
export AWS_PAGER=""
cmd="${1:-}"
rounds=1
if [ "$cmd" = "run" ] || [ "$cmd" = "layers" ]; then rounds=20; fi
rc=0
for round in $(seq 1 "$rounds"); do
  ( set -o pipefail
    eval "$(aws configure export-credentials --format env)"
    docker run --rm -v "$PWD":/w \
      -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN -e AWS_REGION=us-east-1 \
      -e GLOBAL_SEED="${GLOBAL_SEED:-42}" -e HOME=/tmp -e PYTHONUNBUFFERED=1 \
      -e PYTHONPATH=/w/src:/var/task -w /w \
      --entrypoint python readerfunction:soibill -m soibill.bill_reader.evaluation.final_run "$@" 2>&1 \
      | grep -v "RapidOCR\] main.py" )
  rc=$?
  [ $rc -eq 75 ] || break
  echo "credentials refreshed, round $round"
done
exit $rc
