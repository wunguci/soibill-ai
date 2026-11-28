#!/usr/bin/env bash
# SoiBill smoke test of the deployed layers 1-3 (reader, ledger, consistency), run in AWS CloudShell.
# Prerequisites: `sam deploy` of stack soibill done (docs/DEPLOY.md step 4) and the ledger loaded (step 5).
#   cd ~/soibill-ai && bash scripts/smoke-test-layers.sh
# Uploads the three demo images to uploads/smoke-*.png, sends each through reader -> ledger and consistency,
# and prints a summary. Expected ledger status: scenario1 match, scenario2 not_found, scenario3 mismatch (amount_vnd).
# Cost: 3 short Nova 2 Lite calls and a few Lambda/S3/DynamoDB requests (well below 0.01 USD).

set -u
STACK="${STACK:-soibill}"
export AWS_DEFAULT_REGION="${REGION:-us-east-1}" AWS_PAGER=""
DEMO="frontend/public/demo"
OUT="/tmp/soibill-smoke"; mkdir -p "$OUT"

o() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
BUCKET="$(o UploadBucketName)"; READER="$(o ReaderFunctionName)"
LEDGER="$(o LedgerFunctionName)"; CONS="$(o ConsistencyFunctionName)"
echo "bucket=$BUCKET reader=$READER ledger=$LEDGER consistency=$CONS"
[ -z "$BUCKET" ] || [ "$BUCKET" = "None" ] && { echo "Stack $STACK has no outputs. Deploy first."; exit 1; }
SELLER="$(python3 -c "import json;print(json.load(open('$DEMO/demo.json'))['seller_id'])")"
NOW="$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"

invoke() {  # invoke <function> <payload file> <out file>; prints duration
  local t0=$(date +%s%3N)
  aws lambda invoke --function-name "$1" --payload "fileb://$2" --cli-read-timeout 180 "$3" \
    --query "FunctionError" --output text > "$3.err" 2>&1
  echo $(( $(date +%s%3N) - t0 ))
}

for f in scenario1_received scenario2_template_not_in_ledger scenario3_amount_raised; do
  key="uploads/smoke-$f.png"
  aws s3 cp "$DEMO/$f.png" "s3://$BUCKET/$key" --quiet || { echo "[FAIL] upload $f"; continue; }
  echo "{\"image_key\": \"$key\"}" > "$OUT/$f.reader.in"
  ms=$(invoke "$READER" "$OUT/$f.reader.in" "$OUT/$f.reader.out")
  python3 - "$OUT/$f.reader.out" "$SELLER" "$NOW" "$OUT/$f" <<'PY'
import json, sys
src, seller, now, base = sys.argv[1:5]
r = json.load(open(src))
json.dump({"bill_reading": r, "seller_id": seller, "request_time": now}, open(base + ".ledger.in", "w"))
json.dump({"bill_reading": r, "request_time": now}, open(base + ".cons.in", "w"))
PY
  lms=$(invoke "$LEDGER" "$OUT/$f.ledger.in" "$OUT/$f.ledger.out")
  cms=$(invoke "$CONS" "$OUT/$f.cons.in" "$OUT/$f.cons.out")
  python3 - "$OUT/$f" "$f" "$ms" "$lms" "$cms" <<'PY'
import json, sys
base, name, ms, lms, cms = sys.argv[1:6]
def load(p):
    try: return json.load(open(p))
    except Exception as e: return {"errorMessage": f"unreadable output: {e}"}
r, l, c = load(base + ".reader.out"), load(base + ".ledger.out"), load(base + ".cons.out")
print(f"\n== {name}")
if "errorMessage" in r or "error_code" in r:
    print(f"  reader  [FAIL] {ms} ms  {r.get('error_code') or r.get('errorType')}: {str(r.get('message') or r.get('errorMessage'))[:300]}")
else:
    f = r.get("fields", {})
    read = [k for k, v in f.items() if v.get("status") == "READ"]
    print(f"  reader  {r.get('reader_status')}  {ms} ms (timings {r.get('timings_ms')})")
    print(f"          READ {len(read)}/9: " + ", ".join(f"{k}={f[k].get('value')!r}" for k in ("amount_vnd", "txn_id", "datetime", "sender_name") if k in read))
    print(f"          UNREADABLE: {[k for k in f if k not in read]}")
for tag, x, t in (("ledger", l, lms), ("consist", c, cms)):
    if "errorMessage" in x:
        print(f"  {tag} [FAIL] {t} ms  {x.get('errorType')}: {x['errorMessage'][:300]}")
    elif tag == "ledger":
        g = x.get("ledger", {})
        print(f"  ledger  {g.get('status')} / {g.get('reason')}  {t} ms  txn_id={g.get('txn_id')} matched_on={g.get('matched_on')} mismatched={g.get('mismatched_fields')}")
    else:
        print(f"  consist brand={x.get('brand')} violations={x.get('violations')} layout_distance={x.get('layout_distance')}  {t} ms")
PY
done
echo
echo "Raw outputs are in $OUT. Logs: aws logs tail /aws/lambda/$READER --since 15m"
echo "Send this whole output to Kiro."
