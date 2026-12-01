#!/usr/bin/env bash
# SoiBill smoke test of the HTTP API, run in AWS CloudShell after `sam deploy` (docs/DEPLOY.md, 6c).
#   cd ~/soibill-ai && bash scripts/smoke-test-check.sh
# For each demo image listed in frontend/public/demo/demo.json: 1 POST /uploads, 2 presigned S3 upload, 3 POST /check,
# 4 GET /check/{id}, 5 DELETE /check/{id}. Every step prints its HTTP status.
# The API address comes from the stack output ApiUrl, or from API_URL when set. No key, token or private
# address is stored here: the Client_Token is random per run, and a judge code is read only from the
# environment variable JUDGE_CODE when it is set (never written to a file or printed).
# Each scenario names its expected verdict in demo.json; the script prints OK or MISMATCH next to it. Scenario 4
# is sent with no seller (the injected line must not change the verdict); scenario 7 uses its own seller;
# scenario 5 is not in the demo cache, so it is a real check every run (one unit of the public quota).
# The first run of a demo image is a real check (one Nova 2 Lite call, one unit of the public quota).
# Later runs are answered from the demo cache: cached=true, no Nova call, no quota used, and steps 4 and 5
# are skipped because the cached check belongs to the first run.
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
echo "api=$API"
FAILED=0
SCEN="$(python3 - "$DEMO/demo.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
for s in m["scenarios"]:
    if s.get("file"):
        seller = "-" if s.get("no_ledger") else s.get("seller_id", m["seller_id"])
        print(f"{s['file']} {seller} {s['expected_verdict']}")
PY
)"

while read -r FILE S EXPECT; do
  [ "$S" = "-" ] && S=""
  f="${FILE%.*}"; CT="image/png"; [ "${FILE##*.}" = "jpg" ] && CT="image/jpeg"
  echo; echo "== $f (expected $EXPECT)"
  code=$(curl -sS -X POST "$API/uploads" -H "X-Client-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "{\"content_type\": \"$CT\"}" -o "$OUT/$f.upload.json" -w "%{http_code}")
  echo "  1 POST /uploads      $code"
  if [ "$code" != "200" ]; then cat "$OUT/$f.upload.json"; echo; FAILED=1; continue; fi
  # Build the multipart form from the presigned fields; the file part must come last.
  python3 - "$OUT/$f.upload.json" "$DEMO/$FILE" "$OUT/$f.curl" "$CT" <<'PY'
import json, shlex, sys
up = json.load(open(sys.argv[1]))
args = ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", up["upload_url"]]
for k, v in up["upload_fields"].items():
    args += ["-F", f"{k}={v}"]
args += ["-F", f"file=@{sys.argv[2]};type={sys.argv[4]}"]
open(sys.argv[3], "w").write(" ".join(shlex.quote(a) for a in args))
open(sys.argv[3] + ".key", "w").write(up["image_key"])
PY
  code=$(bash "$OUT/$f.curl")
  echo "  2 S3 upload          $code (expected 204)"
  if [ "$code" != "204" ]; then FAILED=1; continue; fi
  KEY="$(cat "$OUT/$f.curl.key")"
  BODY="$(python3 - "$KEY" "$S" <<'PY'
import json, os, sys
body = {"image_key": sys.argv[1]}
if sys.argv[2]:
    body["seller_id"] = sys.argv[2]
if os.environ.get("JUDGE_CODE"):
    body["judge_code"] = os.environ["JUDGE_CODE"]
print(json.dumps(body))
PY
)"
  out=$(curl -sS -X POST "$API/check" -H "X-Client-Token: $TOKEN" -H "Content-Type: application/json" \
    -d "$BODY" -o "$OUT/$f.check.json" -w "%{http_code} %{time_total}")
  echo "  3 POST /check        ${out% *} in ${out#* }s"
  python3 - "$OUT/$f.check.json" "$EXPECT" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
if "error_code" in r:
    print(f"    [ERROR] {r['error_code']}: {r.get('message')}")
    sys.exit(0)
print(f"    verdict {r['verdict']} ({r['verdict_vi']}) {'OK' if r['verdict'] == sys.argv[2] else 'MISMATCH (expected ' + sys.argv[2] + ')'}  ledger {r['ledger']['status']}  risk_level {r['risk_level']}  cached {r['cached']}")
print(f"    layer_status {r['pipeline']['fusion']['layer_status']}  forensics_state {r['forensics_state']}")
print(f"    flags {r['flags']}")
print(f"    timings_ms {r['timings_ms']}")
open(sys.argv[1] + ".id", "w").write(r["check_id"] + (" cached" if r["cached"] else ""))
PY
  if [ ! -f "$OUT/$f.check.json.id" ]; then FAILED=1; continue; fi
  read -r ID CACHED < "$OUT/$f.check.json.id"; rm -f "$OUT/$f.check.json.id"
  if [ "${CACHED:-}" = "cached" ]; then
    echo "  4 GET /check/$ID   skipped (cached result of an earlier run)"
    echo "  5 DELETE             skipped (cached result of an earlier run)"
    continue
  fi
  code=$(curl -sS "$API/check/$ID" -H "X-Client-Token: $TOKEN" -o /dev/null -w "%{http_code}")
  echo "  4 GET /check/$ID   $code"
  code=$(curl -sS -X DELETE "$API/check/$ID" -H "X-Client-Token: $TOKEN" -o /dev/null -w "%{http_code}")
  echo "  5 DELETE             $code (expected 204)"
done <<< "$SCEN"
echo; echo "Saved responses in $OUT (they hold bill values; delete them after reading: rm -rf $OUT)."
exit $FAILED
