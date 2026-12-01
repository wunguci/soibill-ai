# Triển khai SoiBill từ AWS CloudShell

Tài khoản sandbox của cuộc thi không cấp access key và không cho tạo IAM role. Vì vậy mọi thao tác với AWS làm trong **AWS CloudShell, region us-east-1**. Máy cá nhân chỉ dùng để viết code và chạy test không cần AWS.

Các ràng buộc đã kiểm tra bằng `scripts/aws-role-probe.sh` (2026-11-27):
- Mọi Lambda dùng role `hackathon-bedrock-lambda` do BTC tạo. Role này chỉ có Bedrock (Nova) và CloudWatch Logs. Quyền S3, DynamoDB và gọi Lambda được cấp bằng resource policy trong `aws/template.yaml`, nên template không có `AWS::IAM::*` nào.
- Chỉ dùng được Amazon Nova: `us.amazon.nova-2-lite-v1:0` để đọc bill, `us.amazon.nova-micro-v1:0` để viết giải thích.
- Lambda tối đa 3.008 MB (2 vCPU).
- CloudShell có SAM CLI và Docker, còn khoảng 9,6 GB đĩa. Image PaddlePaddle (khoảng 3 GB) không build được trong chừng đó đĩa, nên OCR chạy PP-OCRv5 qua RapidOCR trên ONNX Runtime.
- Không có Billing hay Budgets. Tài khoản tự khóa khi chi tới 20 USD, và mọi tài nguyên bị xóa ngày 15/12/2026.

## 1. Mở CloudShell

Đăng nhập AWS Console, chọn region **N. Virginia (us-east-1)** ở góc trên bên phải, rồi bấm biểu tượng `>_`.

## 2. Lấy mã nguồn

Repo riêng tư cần một GitHub fine-grained token chỉ đọc (Contents: Read-only, chỉ cho repo này). Khi git hỏi `Password`, dán token đó.

```bash
git config --global credential.helper 'cache --timeout=3600'
cd ~
git clone https://github.com/<tài khoản>/soibill-ai.git
cd soibill-ai && git checkout dev
```

Mỗi lần sửa code trên máy: `git push`, rồi trong CloudShell chạy `git pull`.

## 3. Đưa model forensics vào (khi template có hàm forensics)

`model.onnx` (110 MB) không có trong git. Bấm **Actions → Upload file**, chọn `models/forensics/model.onnx` trên máy, rồi chạy:

```bash
mkdir -p ~/soibill-ai/models/forensics && mv ~/model.onnx ~/soibill-ai/models/forensics/
```

## 3b. Probe trước khi deploy mốc 4

Trước lần deploy đầu có Orchestrator, chạy probe để biết sandbox có cho phép những gì template cần không:

```bash
cd ~/soibill-ai && bash scripts/aws-probe-api.sh 2>&1 | tee ~/probe-api.txt
```

Script tạo ba stack tạm `soibill-probe-api-*` và luôn xóa chúng khi kết thúc, kể cả khi lỗi hay bấm Ctrl+C. Nó không tạo IAM và không gọi Bedrock. Cuối output là bảng `[PASS]`/`[FAIL]` cho từng mục:
- bảng DynamoDB có ResourcePolicy ghi cả `.../index/*`, và role đọc, ghi được bảng đó (gồm `UpdateItem` có điều kiện và Query trên GSI);
- presigned POST do role ký, tải lên từ CloudShell, rồi role đọc lại được;
- tạo và gọi được HTTP API, CORS preflight, và lỗi 429 khi bị giới hạn tốc độ có mang header CORS không;
- tạo và gọi được Lambda Function URL.

Mục nào `[FAIL]` thì gửi output cho Kiro. Phương án dự phòng tương ứng nằm trong `docs/DECISIONS.md`, mục "Phương án dự phòng".

## 4. Build và deploy

```bash
docker system prune -af            # dọn image cũ: Docker ở đây dùng vfs, mỗi lớp là một bản sao đầy đủ
df -h /                            # cần còn khoảng 5 GB trở lên
cd ~/soibill-ai/aws
sam build 2>&1 | tee ~/build.txt
sam deploy --guided --stack-name soibill --region us-east-1 --resolve-s3 --resolve-image-repos 2>&1 | tee ~/deploy.txt
```

Khi `--guided` hỏi tham số:

| Tham số | Giá trị |
|---|---|
| `ExecutionRoleArn` | `arn:aws:iam::<ACCOUNT_ID>:role/hackathon-bedrock-lambda` (thay `<ACCOUNT_ID>` bằng số tài khoản của đội: `aws sts get-caller-identity --query Account --output text`) |
| `BedrockReaderModelId` | giữ `us.amazon.nova-2-lite-v1:0` |
| `AllowedOrigins` | giữ `http://localhost:5173` (chạy giao diện trên máy). Thêm origin khác, cách nhau bằng dấu phẩy, khi đã chọn nơi host giao diện. Không dùng `*`. |
| `JudgeCodeSha256` | digest của mã giám khảo (mục 6b), hoặc để trống. Giá trị này bị ẩn (NoEcho). |
| `PublicSessionDaily` … `LifetimeCapJudge` | giữ mặc định 10, 40, 60, 200, 500, 1500 (mục 6b) |
| `UploadsPublicDaily`, `UploadsJudgeDaily` | giữ 300 và 600 (số URL tải lên mỗi ngày) |
| `ReaderDeadlineMs`, `ParallelDeadlineMs` | giữ 15000 và 4000 (một lượt soi dưới 25 giây) |
| `DemoMode` | giữ `true` |
| Các tham số còn lại | giữ mặc định (đã khóa trên tập val) |
| Confirm changes before deploy | `y` |
| Allow SAM CLI IAM role creation | `n` (template không tạo role) |
| Save arguments to configuration file | `y` |

Từ lần sau chỉ cần `sam build && sam deploy`. Nếu đã lưu `samconfig.toml` từ lần deploy trước khi có Orchestrator, chạy lại `sam deploy --guided` một lần để nhập các tham số mới.

Stack có bốn hàm dùng chung một image (`aws/lambda/Dockerfile`, chọn handler bằng `ImageConfig.Command`): `<stack>-reader`, `<stack>-ledger`, `<stack>-consistency` và `<stack>-orchestrator`. Chỉ Orchestrator có route HTTP (HTTP API với `POST /uploads`, `POST /check`, `GET /check/{id}`, `DELETE /check/{id}`). Bảng `<stack>-checks` lưu lượt soi, bộ đếm lượt và đệm bill mẫu. Không có hàm forensics (phương án A). Giao diện không nằm trong stack này mà chạy trên Cloudflare Pages (mục 6e).

Xem output của stack:

```bash
aws cloudformation describe-stacks --stack-name soibill --query "Stacks[0].Outputs" --output table
```

## 5. Nạp sổ giả lập vào DynamoDB

Python của CloudShell có thể cũ hơn 3.10, trong khi code cần 3.12. Vì vậy chạy loader trong container Lambda Python 3.12, dùng credential tạm thời của phiên CloudShell. Credential này chỉ nằm trong biến môi trường và hết hạn theo phiên, không lưu ra file.

Chạy trong dấu ngoặc `( ... )` để credential tạm chỉ tồn tại trong subshell. Nếu `eval` chạy thẳng trong shell, credential đó sẽ hết hạn sau ít phút nhưng vẫn được dùng trước credential tự làm mới của CloudShell, và các lệnh `aws`/`sam` sau đó báo `refreshed credentials are still expired`. Khi gặp lỗi này, chạy `unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION`.

```bash
cd ~/soibill-ai
( eval "$(aws configure export-credentials --format env)"
  docker run --rm -v "$PWD":/w -w /w \
    -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
    -e AWS_REGION=us-east-1 -e LEDGER_TABLE=soibill-ledger -e PYTHONPATH=src \
    --entrypoint python public.ecr.aws/lambda/python:3.12 \
    -m soibill.ledger.loader --file data/soibill-vn/ledger-mock/ledger.json )
```

Kết quả mong đợi: `total=1152 valid=1152 rejected=0`.

### Hạn của sổ giả

Loader đặt `expires_at` = lúc nạp + 7 ngày (spec ledger-reconcile, `TTL_SECONDS` trong `src/soibill/ledger/loader.py`). Sau hạn đó, DynamoDB xóa mục và Ledger_Client coi mục là vắng: bill mẫu 1 sẽ ra `NOT_FOUND` thay vì `RECEIVED`. Đệm bill mẫu cũng giữ 7 ngày, nên kết quả cũ không che lỗi này lâu hơn sổ. Nếu nạp ngày 29/11, sổ hết hạn ngày 06/12. Hạn cuối nộp là 03/12, nhưng buổi demo có thể muộn hơn, và tài khoản bị xóa ngày 15/12.

Xem ngày hết hạn sớm nhất của sổ:

```bash
aws dynamodb scan --table-name soibill-ledger --projection-expression expires_at --output json \
  | python3 -c "import json,sys,datetime as d; v=[int(i['expires_at']['N']) for i in json.load(sys.stdin)['Items']]; print(len(v), 'mục, hết hạn sớm nhất', d.datetime.fromtimestamp(min(v)).isoformat() if v else '-')"
```

Đề xuất (chọn một, chưa làm):
1. **Nạp lại trước mỗi buổi demo, không đổi mã (khuyên dùng).** Chạy lại đúng lệnh nạp ở trên trong vòng 7 ngày trước buổi demo. Loader ghi đè từng mục bằng `PutItem` nên chạy lại an toàn; mỗi lần khoảng 1.152 lượt ghi, chi phí không đáng kể. Sau khi nạp lại, xóa đệm bill mẫu để lần soi đầu chạy với sổ mới: `aws dynamodb scan --table-name soibill-checks --filter-expression "begins_with(check_id, :d)" --expression-attribute-values '{":d":{"S":"demo#"}}' --projection-expression check_id --output json`, rồi `delete-item` từng khóa in ra.
2. **Thêm tùy chọn `--ttl-days` cho loader** (mặc định 7, tối đa 15) để sổ giả sống tới hết đời tài khoản. Cách này đổi mã của spec ledger-reconcile (yêu cầu 7 ngày), nên cần trưởng nhóm duyệt trước. Ước lượng khoảng 0,1 ngày kèm test.

## 6. Kiểm tra nhanh

```bash
cd ~/soibill-ai && bash scripts/smoke-test-layers.sh 2>&1 | tee ~/smoke.txt
```

Kết quả mong đợi: demo 1 `match`, demo 2 `not_found`, demo 3 `mismatch` có `amount_vnd`.

## 6a. Kiểm tra API và URL tải lên

Lấy địa chỉ API:

```bash
API=$(aws cloudformation describe-stacks --stack-name soibill --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text); echo "$API"
TOKEN=$(python3 -c 'import secrets; print("manual_" + secrets.token_urlsafe(24))')
```

Thử ký URL tải lên (`POST /uploads`). Kết quả mong đợi: HTTP 200 với `upload_url`, `upload_fields` và `image_key` dạng `uploads/<22 ký tự>`:

```bash
curl -sS -X POST "$API/uploads" -H "X-Client-Token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"content_type": "image/png"}' | tee /tmp/upload.json; echo
```

Thử tải một ảnh demo lên bằng URL vừa ký. Kết quả mong đợi: `204`.

```bash
python3 - <<'PY' > /tmp/upload.sh
import json, shlex
up = json.load(open("/tmp/upload.json"))
args = ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}\n", up["upload_url"]]
for k, v in up["upload_fields"].items():
    args += ["-F", f"{k}={v}"]
args += ["-F", "file=@frontend/public/demo/scenario1_received.png;type=image/png"]
print(" ".join(shlex.quote(a) for a in args))
PY
bash /tmp/upload.sh
```

Các lỗi thường gặp:
- `401 UNAUTHORIZED`: thiếu header `X-Client-Token` hoặc token ngắn hơn 22 ký tự.
- S3 trả `403` khi tải lên: URL đã hết hạn (300 giây), hoặc thiếu trường trong form. Trường `file` phải là phần cuối.
- Trình duyệt báo lỗi CORS: origin của trang chưa có trong tham số `AllowedOrigins`. Thêm origin rồi deploy lại.

Kiểm tra trần lượt soi: gọi `POST /check` quá `PublicSessionDaily` lần trong một ngày với cùng token phải ra `429 RATE_LIMITED` kèm `Retry-After`, và log của hàm reader không có lần gọi Bedrock mới.

## 6b. Hạn mức và mã giám khảo

Orchestrator có hai pool lượt soi tách riêng: công khai và giám khảo. Mỗi pool có trần theo phiên mỗi ngày, trần cả pool mỗi ngày (giờ +07:00) và trần trọn đời không reset. Chạm trần nào cũng trả HTTP 429 với thông báo tiếng Việt, trước khi gọi bất kỳ lớp nào, nên không tốn lượt gọi Bedrock.

| Biến | Mặc định khi thiếu |
|---|---|
| `PUBLIC_SESSION_DAILY` | 10 |
| `PUBLIC_GLOBAL_DAILY` | 40 |
| `JUDGE_SESSION_DAILY` | 60 |
| `JUDGE_GLOBAL_DAILY` | 200 |
| `LIFETIME_CAP_PUBLIC` | 500 |
| `LIFETIME_CAP_JUDGE` | 1500 |
| `UPLOADS_PUBLIC_DAILY` | 300 (URL tải lên mỗi ngày, `POST /uploads`) |
| `UPLOADS_JUDGE_DAILY` | 600 (khi có mã giám khảo hợp lệ) |

Sinh mã giám khảo ngẫu nhiên (ít nhất 20 ký tự) và digest SHA-256 của nó, ngay trong CloudShell:

```bash
python3 - <<'PY'
import hashlib, secrets
code = secrets.token_urlsafe(24)   # 32 ký tự
print("Mã gửi riêng cho giám khảo:", code)
print("JUDGE_CODE_SHA256:", hashlib.sha256(code.encode()).hexdigest())
PY
```

- Chỉ đặt **digest** vào biến `JUDGE_CODE_SHA256` của hàm Orchestrator (tham số template hoặc Console). Nhiều mã thì nối các digest bằng dấu phẩy.
- Gửi mã cho giám khảo qua kênh riêng. Không ghi mã vào repo, nhóm chat chung, log hay ảnh chụp màn hình.
- Server so sánh bằng `hmac.compare_digest` trên SHA-256. Mã sai được coi như không có mã: lượt soi tính vào pool công khai, và không có thông báo nào khác biệt.
- Đổi mã: sinh mã mới, thay digest, deploy lại. Mã cũ hết hiệu lực ngay.

## 6c. Smoke test `POST /check`

Sau khi stack có Orchestrator và output `ApiUrl` (và sổ giả đã nạp ở mục 5):

```bash
cd ~/soibill-ai && bash scripts/smoke-test-check.sh 2>&1 | tee ~/smoke-check.txt
```

Script tạo một Client_Token ngẫu nhiên. Với mỗi ảnh demo, nó in mã HTTP của từng bước: 1 `POST /uploads`, 2 tải lên S3 (mong đợi 204), 3 `POST /check`, 4 `GET /check/{id}`, 5 `DELETE /check/{id}` (mong đợi 204). Sau bước 3 nó in kết luận, `cached`, `layer_status`, cờ và `timings_ms` của từng lớp. Kết quả mong đợi: demo 1 `RECEIVED`, demo 2 `NOT_FOUND`, demo 3 `TAMPERED_SUSPECTED`. Từ lần chạy thứ hai, kết quả lấy từ đệm (`cached True`) và script bỏ qua bước 4, 5. Script trả mã thoát khác 0 khi một bước 1 đến 3 lỗi. Script dùng 3 lượt của pool công khai; muốn dùng pool giám khảo thì chạy `JUDGE_CODE=<mã> bash scripts/smoke-test-check.sh`. Mã chỉ nằm trong biến môi trường của lệnh đó. Xóa `/tmp/soibill-smoke-check` sau khi đọc, vì thư mục chứa giá trị trên bill.

## 6d. Chạy giao diện người bán với API thật

Giao diện đọc địa chỉ API từ biến build `VITE_API_URL`. Trên máy (Node 20 trở lên):

```powershell
cd frontend
npm ci
Set-Content .env.local "VITE_API_URL=<giá trị ApiUrl>"   # .env.local không commit (.gitignore: .env.*)
npm run dev                                              # mở http://localhost:5173
```

- `http://localhost:5173` đã có trong `AllowedOrigins` mặc định, nên CORS của API và của Upload_Bucket đều cho phép.
- Chạy trên origin khác thì thêm origin đó vào `AllowedOrigins` rồi `sam deploy`.
- Build bản tĩnh: `npm run build` (đọc `VITE_API_URL` lúc build), kết quả ở `frontend/dist/`. Nơi host bản tĩnh chưa chọn.
- Ba bill mẫu tự dùng mã cửa hàng mẫu `shop_cohanh`. Lần đầu mỗi bill mẫu chạy thật; các lần sau server trả kết quả đã lưu (`cached` = true), không gọi Bedrock và không tính lượt.

## 6e. Giao diện trên Cloudflare Pages

Giao diện người bán là trang tĩnh, đặt ngoài AWS tại `https://soibill-ai.pages.dev` (Cloudflare Pages, nối với nhánh `main` của kho mã; mỗi lần push vào `main` là Cloudflare build lại). Nó gọi thẳng API và bucket ảnh của stack, nên hai nơi này phải cho phép origin đó (CORS).

Cấu hình dự án Pages (đã dùng ngày 30/11):

| Ô | Giá trị |
|---|---|
| Production branch | `main` |
| Framework preset | React (Vite) |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Root directory | `frontend` |
| Biến môi trường | `VITE_API_URL` = địa chỉ `ApiUrl` của stack; `NODE_VERSION` = `20` |

`VITE_API_URL` phải đặt trong Cloudflare vì `frontend/.env.local` nằm ngoài git. Giá trị được ghi cứng vào bản build, nên đổi địa chỉ API (xóa rồi tạo lại stack) thì phải build lại.

Cho phép origin ở phía AWS: thêm địa chỉ vào tham số `AllowedOrigins` (danh sách cách nhau bằng dấu phẩy, mỗi mục là `https://...` không có dấu `/` cuối, hoặc `http://localhost...`; không dùng `*`) rồi `sam deploy`:

```bash
cd ~/soibill-ai/aws && sam build 2>&1 | tail -2
sam deploy --no-confirm-changeset --resolve-s3 --resolve-image-repos --parameter-overrides \
  ExecutionRoleArn=arn:aws:iam::<ACCOUNT_ID>:role/hackathon-bedrock-lambda \
  BedrockReaderModelId=us.amazon.nova-2-lite-v1:0 OcrTimeoutS=5 BedrockTimeoutS=4 \
  LedgerTxnTimeToleranceS=300 LedgerFuzzyWindowS=1800 LayoutDistanceLimit=0.1039 \
  AllowedOrigins="http://localhost:5173,https://soibill-ai.pages.dev"
aws lambda get-function-configuration --function-name soibill-orchestrator --query "Environment.Variables.ALLOWED_ORIGIN"
```

`sam deploy` chỉ ghi đè các tham số được liệt kê, và giữ giá trị cũ của tham số còn lại, nên luôn truyền đủ các giá trị đã khóa (bài học ngày 30/11 với `LayoutDistanceLimit`).

Kiểm tra CORS (cả API và bucket ảnh, vì trình duyệt cần cả hai):

```bash
O=https://soibill-ai.pages.dev
curl -s -i -X OPTIONS "<ApiUrl>/check" -H "Origin: $O" -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type,x-client-token" | grep -i "^HTTP\|access-control"
curl -s -i -X OPTIONS "https://<UploadBucketName>.s3.amazonaws.com/" -H "Origin: $O" -H "Access-Control-Request-Method: POST" | grep -i "^HTTP\|access-control"
```

Cả hai phải có `access-control-allow-origin` đúng bằng `https://soibill-ai.pages.dev`. Một origin lạ không được có dòng này.

Lưu ý:
- Bản xem trước của các nhánh khác `main` có địa chỉ riêng (dạng `https://<mã>.soibill-ai.pages.dev`), khác origin nên bị CORS chặn. Tắt Preview deployments trong dự án Pages.
- Sau mỗi lần `sam deploy` có image mới, lần gọi đầu có thể chậm: chạy `bash scripts/warm-up.sh` hai lần, từ thư mục gốc `~/soibill-ai` (không phải `aws/`).
- Sổ giả lập hết hạn 7 ngày sau lúc nạp (mục 5). Nạp lại trước khi giám khảo thử.
- Địa chỉ Cloudflare đặt theo tên dự án; không có tên miền riêng. `frontend/wrangler.jsonc` thuộc luồng Workers và Pages không dùng đến.

## 7. Tiết kiệm chi phí

- Mọi log group giữ 7 ngày.
- Xóa image cũ trên ECR khi không dùng.
- Không chạy EC2.
- Ảnh tải lên và heatmap tự xóa sau 7 ngày.
- Theo dõi chi phí ước tính từ log (token và thời gian Lambda), vì không xem được Billing.

## 8. Gỡ stack

```bash
aws s3 rm "s3://$(aws cloudformation describe-stacks --stack-name soibill --query "Stacks[0].Outputs[?OutputKey=='UploadBucketName'].OutputValue" --output text)" --recursive
sam delete --stack-name soibill --region us-east-1
```

Trước ngày 15/12/2026, lưu kết quả đo (`data/metrics/`) và mã nguồn ra ngoài tài khoản.

## 6f. Pháp y ảnh theo yêu cầu (01/12)

Hàm `soibill-forensics` dùng chung image; image chứa `models/forensics/model.onnx` (105 MB).

1. **Tải model lên CloudShell.** File bị `.gitignore` (`models/**`), nên `git pull` không có nó: Actions → Upload file, rồi `mkdir -p ~/soibill-ai/models/forensics && mv ~/model.onnx ~/soibill-ai/models/forensics/`. Thiếu file thì `sam build` dừng ở bước kiểm tra trong Dockerfile ("forensics model missing").
2. Đĩa: cần còn khoảng 5 GB (`df -h /`). Build: `cd ~/soibill-ai/aws && sam build --use-container`.
3. Deploy đủ tham số như mục 6e (luôn truyền `LayoutDistanceLimit=0.1039` và các giá trị đã khóa).
4. Đo hàm: `bash scripts/measure-forensics.sh` (từ `~/soibill-ai`). Mục tiêu: lần gọi ấm 2 tile ≤ 10 giây; năm nhóm song song ≤ 12 giây.
5. Làm ấm: `bash scripts/warm-up.sh` hai lần. Script đánh thức cả năm container pháp y; không làm ấm thì lần đầu mất 10 đến 31 giây.
6. Kiểm tra đầu cuối trên trang web: tải một bill của bạn, bấm "Kiểm tra ảnh sâu".

Sau khi CloudShell bị tải lại, kho image Docker bị xóa: build lại trước khi deploy. Tệp `models/forensics/model.onnx` nằm trong thư mục home nên được giữ.

## 6g. Tài khoản chuyên viên (01/12 tối)

Bảng chuyên viên tắt cho đến khi có ít nhất một tài khoản. Mỗi tài khoản là một mục `tên:muối:băm` (băm PBKDF2-SHA256 của mật khẩu); AWS không lưu mật khẩu. Tạo mục bằng script (trong CloudShell hoặc trên máy, cần Python 3.8 trở lên):

```bash
cd ~/soibill-ai
python3 scripts/make-officer-account.py chuyenvien --generate      # mật khẩu ngẫu nhiên, hiện một lần
python3 scripts/make-officer-account.py lethu                      # hoặc tự gõ mật khẩu (nhập ẩn, hai lần)
```

Tên đăng nhập: 3 đến 32 ký tự gồm a-z, 0-9, dấu chấm, gạch ngang, gạch dưới. Mật khẩu: 8 đến 128 ký tự. Dòng **MUC TAI KHOAN** là thứ đưa lên AWS; dòng **MAT KHAU** nhóm ghi vào nơi riêng (không git, không nhóm chat chung, không gửi cho trợ lý). Nhiều tài khoản thì nối các mục bằng dấu phẩy, không có khoảng trắng.

Deploy với tham số `OfficerAccounts` (đặt trong ngoặc kép) cùng các giá trị đã khóa. Ví dụ:

```bash
OFFICER_ACCOUNTS="chuyenvien:<muối>:<băm>,lethu:<muối>:<băm>"
sam deploy ... OfficerAccounts="$OFFICER_ACCOUNTS"
```

`sam deploy` giữ giá trị cũ của tham số bị bỏ qua, nhưng khi thêm hoặc bỏ tài khoản phải truyền **cả danh sách mới**. Bỏ một tài khoản khỏi danh sách rồi deploy là thu hồi nó, mọi phiên đang mở của tài khoản đó hết hiệu lực ngay. Đổi mật khẩu: tạo mục mới cùng tên và thay vào danh sách. Tham số `OfficerCodeSha256` của bản trước đã bị bỏ.

Kiểm tra sau khi deploy:

```bash
aws apigatewayv2 get-routes --api-id rlmiplg4p3 --query "Items[?contains(RouteKey,'officer')].RouteKey" --output text   # 4 route
API=$(aws cloudformation describe-stacks --stack-name soibill --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
curl -s -X POST "$API/officer/login" -d "{\"username\":\"chuyenvien\",\"password\":\"$(openssl rand -hex 6)\"}"; echo   # mật khẩu ngẫu nhiên, sai: lỗi OFFICER_UNAUTHORIZED
```
Đăng nhập thật bằng trang `#/chuyen-vien`. Hiện tên tài khoản ở header và mỗi quyết định ghi kèm tên đó.
