#!/usr/bin/env bash
# Debug the bill reader on the demo images in AWS CloudShell: prints the OCR lines, the raw Nova response
# and the verified fields, so prompt problems can be diagnosed. Output goes to the terminal only; nothing
# is logged or stored. Uses the locally built image `readerfunction:soibill` (run `sam build` first) and
# the temporary credentials of the CloudShell session, inside a subshell.
#   cd ~/soibill-ai && bash scripts/debug-extract.sh [model-id]
set -u
MODEL="${1:-us.amazon.nova-2-lite-v1:0}"
cat > /tmp/soibill_debug_extract.py <<'EOF'
import glob, json, sys, time
sys.path.insert(0, "/var/task")
from soibill.utils.image_utils import validate_and_prepare
from soibill.bill_reader import ocr, extractor, verifier
raw_texts = []
_orig = extractor._call_bedrock
def spy(*a, **k):
    t = _orig(*a, **k); raw_texts.append(t); return t
extractor._call_bedrock = spy
model = sys.argv[1]
for f in sorted(glob.glob("/w/frontend/public/demo/*.png")):
    raw_texts.clear()
    prep = validate_and_prepare(open(f, "rb").read())
    lines = ocr.recognize(prep, timeout_s=10)
    print("\n" + "=" * 100 + "\n" + f.split("/")[-1])
    for l in lines:
        print(f"  [{l.line_id}] {l.text}")
    t = time.time()
    fields = extractor.extract(prep.data, lines, model_id=model)
    print(f"--- Nova raw ({round(time.time() - t, 2)} s):")
    for r in raw_texts:
        print(r)
    if isinstance(fields, dict):
        v = verifier.verify_all(fields, lines)
        print("--- verified:")
        for k, x in v.items():
            print(f"  {k:24s} {x.status:10s} value={x.value!r} line_id={x.line_id}   (Nova proposed: value={fields[k].value!r} line_id={fields[k].line_id})")
    else:
        print("--- extractor error:", fields)
EOF
cd "$(dirname "$0")/.."
( eval "$(aws configure export-credentials --format env)"
  docker run --rm -v "$PWD":/w:ro -v /tmp/soibill_debug_extract.py:/probe/x.py:ro \
    -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN -e AWS_REGION=us-east-1 \
    -e BEDROCK_READER_MODEL_ID="$MODEL" -e HOME=/tmp \
    --entrypoint python readerfunction:soibill /probe/x.py "$MODEL" 2>&1 | grep -v "RapidOCR\] main.py" )
