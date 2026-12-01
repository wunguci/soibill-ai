#!/usr/bin/env bash
# SoiBill warm-up: wakes the Lambda functions so the first real check is not a cold start. Run in AWS CloudShell
# after `sam deploy` and a few minutes before a demo (Lambda recycles idle environments).
#   cd ~/soibill-ai && bash scripts/warm-up.sh
# What it sends (no Bedrock call, no bill image, no check quota used):
#   reader        {"image_key": "uploads/warmup"}  the reader waits for the OCR engine before it reads S3, so this
#                 starts the container and loads OCR; the object does not exist, so it answers STORAGE_ERROR
#   ledger        {}                                answers an input error
#   consistency   {}                                answers an input error
#   forensics     {}  five at once                  answers INVALID_REQUEST; every container loads the 105 MB model
#                 while it starts, and the on-demand check fans out over five invocations, so five are warmed
#   orchestrator  GET /check/chk_20000101_0001      answers 404 (unknown id)
# A slow first reply is the cold start. Run it twice: the second run should take well under a second per function.
set -u
STACK="${STACK:-soibill}"
export AWS_DEFAULT_REGION="${REGION:-us-east-1}" AWS_PAGER=""
OUT="/tmp/soibill-warm"; mkdir -p "$OUT"

o() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }
READER="$(o ReaderFunctionName)"; LEDGER="$(o LedgerFunctionName)"; CONS="$(o ConsistencyFunctionName)"
FORENSICS="$(o ForensicsFunctionName)"; ORCH="$(o OrchestratorFunctionName)"; API="$(o ApiUrl)"; API="${API%/}"
if [ -z "$READER" ] || [ "$READER" = "None" ]; then echo "Stack $STACK has no outputs. Deploy first."; exit 1; fi

invoke() {  # invoke <label> <function> <json payload>
  local t0 t1 err
  t0=$(date +%s%3N)
  err=$(aws lambda invoke --function-name "$2" --cli-binary-format raw-in-base64-out --payload "$3" \
        "$OUT/$1.json" --query 'FunctionError' --output text 2>&1 | tr -d '\n')
  t1=$(date +%s%3N)
  printf '  %-13s %6d ms  %s\n' "$1" $((t1 - t0)) "$([ "$err" = "None" ] && echo "answered" || echo "FunctionError: $err")"
}

echo "warming $STACK ($AWS_DEFAULT_REGION)"
invoke reader "$READER" '{"image_key": "uploads/warmup"}'
invoke ledger "$LEDGER" '{}'
invoke consistency "$CONS" '{}'
if [ -n "$FORENSICS" ] && [ "$FORENSICS" != "None" ]; then
  for i in 1 2 3 4 5; do invoke "forensics$i" "$FORENSICS" '{}' & done
  wait
fi

if [ -n "$API" ] && [ "$API" != "None" ]; then
  TOKEN="$(python3 -c 'import secrets; print("warm_" + secrets.token_urlsafe(24))')"
  t0=$(date +%s%3N)
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Client-Token: $TOKEN" "$API/check/chk_20000101_0001")
  t1=$(date +%s%3N)
  printf '  %-13s %6d ms  HTTP %s (404 or 401 is expected)\n' orchestrator $((t1 - t0)) "$code"
else
  echo "  orchestrator  skipped (no ApiUrl output)"
fi
echo "done. Run it again to see warm times; replies are in $OUT (no bill data)."
