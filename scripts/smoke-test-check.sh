#!/usr/bin/env bash
# SoiBill smoke test of the HTTP API (POST /uploads -> presigned upload -> POST /check -> GET -> DELETE),
# run in AWS CloudShell after the Orchestrator is deployed (docs/DEPLOY.md, section "Smoke test POST /check").
#   cd ~/soibill-ai && bash scripts/smoke-test-check.sh
# The API address comes from the stack output ApiUrl, or from API_URL when set. No key, token or private
# address is stored here: the Client_Token is random per run, and a judge code is read only from the
# environment variable JUDGE_CODE when it is set (never written to a file or printed).
# Expected: scenario1 RECEIVED, scenario2 NOT_FOUND, scenario3 TAMPERED_SUSPECTED (layer 4 SKIPPED_*).
# Each scenario uses one check of the daily caps and one short Nova 2 Lite call.
set -u
STACK="${STACK:-soibill}"
export AWS_DEFAULT_REGION="${REGION:-us-east-1}" AWS_PAGER=""
DEMO="frontend/public/demo"
OUT="/tmp/soibill-smoke-check"; mkdir -p "$OUT"
API="${API_URL:-$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text 2>/dev/null)}"
API="${API%/}"
if [ -z "$API" ] || [ "$API" = "None" ]; then echo "No ApiUrl output in stack $STACK and no API_URL. Deploy first."; exit 1; fi
TOKEN="$(python3 -c 'import secrets; print("smoke_" + secrets.token_urlsafe(24))')"
SELLER="$(python3 -c "import json;print(json.load(open('$DEMO/demo.json'))['seller_id'])")"
echo "api=$API"

for f in scenario1_received scenario2_template_not_in_ledger scenario3_amount_raised; do
  echo; echo "== $f"
  curl -sS -X POST "$API/uploads" -H "X-Client-Token: $TOKEN" -H "Content-Type: application/json" \
    -d '{"content_type": "image/png"}' -o "$OUT/$f.upload.json" -w "  POST /uploads %{http_code}\n"
  # Build the multipart form from the presigned fields; the file part must come last.
  python3 - "$OUT/$f.upload.json" "$DEMO/$f.png" "$OUT/$f.curl" <<'PY'
import json, shlex, sys
up = json.load(open(sys.argv[1]))
args = ["curl", "-sS", "-o", "/dev/null", "-w", "  S3 upload %{http_code}\\n", up["upload_url"]]
for k, v in up["upload_fields"].items():
    args += ["-F", f"{k}={v}"]
args += ["-F", f"file=@{sys.argv[2]};type=image/png"]
open(sys.argv[3], "w").write(" ".join(shlex.quote(a) for a in args))
open(sys.argv[3] + ".key", "w").write(up["image_key"])
PY
  bash "$OUT/$f.curl"
  KEY="$(cat "$OUT/$f.curl.key")"
  BODY="$(python3 - "$KEY" "$SELLER" <<'PY'
import json, os, sys
body = {"image_key": sys.argv[1], "seller_id": sys.argv[2]}
if os.environ.get("JUDGE_CODE"):
    body["judge_code"] = os.environ["JUDGE_CODE"]
print(json.dumps(body))
PY
)"
  curl -sS -X POST "$API/check" -H "X-Client-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "$BODY" -o "$OUT/$f.check.json" -w "  POST /check %{http_code} in %{time_total}s\n"
  python3 - "$OUT/$f.check.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
if "error_code" in r:
    print(f"  [ERROR] {r['error_code']}: {r.get('message')}")
    sys.exit(0)
print(f"  verdict {r['verdict']} ({r['verdict_vi']})  ledger {r['ledger']['status']}  risk_level {r['risk_level']}")
print(f"  layer_status {r['pipeline']['fusion']['layer_status']}  forensics_state {r['forensics_state']}")
print(f"  flags {r['flags']}")
print(f"  timings_ms {r['timings_ms']}")
open(sys.argv[1] + ".id", "w").write(r["check_id"])
PY
  if [ -f "$OUT/$f.check.json.id" ]; then
    ID="$(cat "$OUT/$f.check.json.id")"
    curl -sS "$API/check/$ID" -H "X-Client-Token: $TOKEN" -o /dev/null -w "  GET /check/$ID %{http_code}\n"
    curl -sS -X DELETE "$API/check/$ID" -H "X-Client-Token: $TOKEN" -o /dev/null -w "  DELETE %{http_code}\n"
    rm -f "$OUT/$f.check.json.id"
  fi
done
echo; echo "Saved responses in $OUT (they hold bill values; delete them after reading: rm -rf $OUT)."
