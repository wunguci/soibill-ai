#!/usr/bin/env bash
# Cửa chặn G1 (docs/PLAN_FINISH.md): đo hàm pháp y trên Lambda thật. Chạy từ ~/soibill-ai trong CloudShell.
#   bash scripts/measure-forensics.sh
# Làm: chép một bill mẫu lên bucket (khóa tạm), gọi hàm 2 tile ba lần (lần đầu có thể là khởi động nguội),
# rồi gọi 5 nhóm song song như Orchestrator sẽ làm. In thời gian; xóa khóa tạm khi xong.
# Không in điểm hay xác suất. Chỉ dùng bill mẫu của giao diện, không phải ảnh của tập test.
set -u
cd "$(dirname "$0")/.."
export AWS_PAGER=""
STACK="${STACK:-soibill}"
FN="$STACK-forensics"
BUCKET=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='UploadBucketName'].OutputValue" --output text) || exit 1
KEY="uploads/measure-forensics-0000000000"
IMG="frontend/public/demo/scenario3_amount_raised.png"
[ -f "$IMG" ] || { echo "thiếu $IMG"; exit 1; }
aws s3 cp "$IMG" "s3://$BUCKET/$KEY" --only-show-errors || exit 1
trap 'aws s3 rm "s3://$BUCKET/$KEY" --only-show-errors; rm -rf /tmp/soibill-forensics' EXIT
mkdir -p /tmp/soibill-forensics

call() { # $1 = nhóm tile (vd 0,1), $2 = tên file ra
  local t0 t1
  t0=$(date +%s%N)
  aws lambda invoke --function-name "$FN" --cli-binary-format raw-in-base64-out \
    --payload "{\"image_key\":\"$KEY\",\"tile_indexes\":[$1]}" "/tmp/soibill-forensics/$2" \
    --query 'FunctionError' --output text > "/tmp/soibill-forensics/$2.err" 2>&1
  t1=$(date +%s%N)
  python3 - "$2" $(( (t1 - t0) / 1000000 )) <<'EOF'
import json, sys
name, wall = sys.argv[1], int(sys.argv[2])
try:
    r = json.load(open(f"/tmp/soibill-forensics/{name}"))
except Exception as exc:
    print(f"{name}: không đọc được phản hồi ({type(exc).__name__}) wall={wall} ms"); sys.exit(0)
if not r.get("ok"):
    print(f"{name}: LỖI {r.get('error') or r} wall={wall} ms"); sys.exit(0)
t = r["timings_ms"]
print(f"{name}: ok cold={r['cold']} wall={wall} ms | hàm: load={t['load']} decode={t['decode']} infer={t['inference']} total={t['total']} ms")
EOF
}

echo "== $FN, 2 tile mỗi lần, lần lượt"
call 0,1 a1
call 0,1 a2
call 2,3 a3

echo "== 5 nhóm song song (cách Orchestrator sẽ chạy)"
t0=$(date +%s%N)
for g in "0,1" "2,3" "4,5" "6,7" "8,9"; do call "$g" "p_${g/,/_}" & done
wait
t1=$(date +%s%N)
echo "tổng thời gian chờ 5 nhóm song song: $(( (t1 - t0) / 1000000 )) ms"
echo "Mục tiêu G1: lần gọi ấm 2 tile <= 10000 ms; nhóm song song <= 12000 ms; không có LỖI/Throttle."
