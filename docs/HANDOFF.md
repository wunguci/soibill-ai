# Bàn giao: forensics-service và fusion-and-ui

Tài liệu cho người tiếp tục hai spec còn lại của SoiBill. Đọc hết mục 1 đến 4 trước khi chạy task.

## 1. SoiBill trong một đoạn

Người bán dán ảnh bill chuyển khoản và nhận một trong ba kết luận trong dưới 5 giây (p95): `RECEIVED` (Đã nhận tiền), `NOT_FOUND` (Chưa thấy tiền, đừng giao hàng), `TAMPERED_SUSPECTED` (Ảnh có dấu hiệu sửa). Hệ thống có 5 lớp:

| Lớp | Spec | Trạng thái |
|---|---|---|
| 1. Đọc bill (OCR + Nova Lite + kiểm tra từng trường) | `bill-reader` | Xong, đang thử deploy |
| 2. Đối soát sổ, 3. Kiểm tra mẫu bill | `ledger-reconcile` | Xong, đang thử deploy |
| 4. Pháp y ảnh (ONNX trên Lambda) | `forensics-service` | **Chưa làm (0/66 task)** |
| 5. Hợp nhất, giải thích, API, web app | `fusion-and-ui` | **Chưa làm (0/90 task)** |

Quy tắc sản phẩm, đo lường và công nghệ nằm ở `.kiro/steering/` (`product.md`, `evaluation.md`, `tech.md`). Kiro tự áp dụng các quy tắc này. Ba luật cứng không bao giờ bị ghi đè:
1. Có sổ mà không có giao dịch khớp thì không bao giờ ra `RECEIVED`.
2. Mã giao dịch khớp nhưng số tiền lệch thì ít nhất là `TAMPERED_SUSPECTED`.
3. LLM chỉ trích xuất và diễn đạt; mọi quyết định nằm trong code Python.

## 2. Ràng buộc của tài khoản AWS sandbox (bắt buộc)

Đã xác nhận bằng FAQ của BTC và `scripts/aws-role-probe.sh`:

- **Không có access key, không tạo được IAM role hay user.** Mọi thao tác AWS làm trong CloudShell (us-east-1). Xem `docs/DEPLOY.md`.
- **Mọi Lambda dùng role `hackathon-bedrock-lambda`** qua tham số `ExecutionRoleArn`. Role này chỉ có Bedrock (Nova) và CloudWatch Logs. Quyền S3, DynamoDB và gọi Lambda **phải** cấp bằng resource policy trong `aws/template.yaml`: bucket policy, `ResourcePolicy` của bảng, `AWS::Lambda::Permission`. Không được thêm `AWS::IAM::*`.
- **Chỉ Amazon Nova.** Đọc bill dùng `us.amazon.nova-lite-v1:0`, giải thích dùng `us.amazon.nova-micro-v1:0`. Không dùng được Claude.
- **Lambda tối đa 3.008 MB (2 vCPU).** Forensics chạy ONNX 2 luồng.
- **Không có AWS Budgets hay Billing.** Tài khoản tự khóa ở 20 USD và bị xóa ngày 15/12/2026.
- **Log ở `/aws/lambda/<tên hàm>`**, khai báo trong template với 7 ngày lưu.
- **Một image dùng chung.** Docker trong CloudShell dùng storage driver `vfs`: mỗi lớp image là một bản sao đầy đủ (0,6–1 GB), đĩa chỉ 16 GB. Mọi hàm dùng chung `aws/lambda/Dockerfile` (một lớp COPY, một lớp RUN) và chọn handler bằng `ImageConfig.Command`. Hàm mới (forensics, fusion…) thêm thư viện vào `requirements-reader.txt`, thêm file vào `.dockerignore` và lệnh `cp` trong lớp RUN; không tạo Dockerfile hay lớp mới. Model forensics 110 MB nên tải từ S3 vào `/tmp` lúc cold start nếu image quá lớn.
- **OCR dùng RapidOCR** (PP-OCRv5 trên ONNX Runtime), không dùng PaddlePaddle.

## 3. Quyết định đã chốt (đừng đổi)

Chi tiết ở mục "Revision 2026-11-27b" và "Revision 2026-11-27" đầu mỗi `design.md`.

- **Forensics chạy bất đồng bộ.** Pha 1 (`POST /check`) chỉ chạy lớp 1 → 2 và 3 song song → fusion, rồi trả kết luận với `forensics_state` = `PENDING` hoặc `SKIPPED`. Lambda `followup.py` chạy forensics, chạy lại fusion và chỉ được giữ hoặc nâng mức nghiêm trọng (`NOT_FOUND` lên `TAMPERED_SUSPECTED`). Khi sổ khớp hoàn toàn (`RECEIVED`) thì bỏ qua forensics.
- **Mô hình pháp y:** `soibill-forensics-v2`, ONNX fp32 `model.onnx`. Đầu vào RGB 0..1, mô hình tự chuẩn hóa và tính SRM; đầu ra là logits, cần sigmoid. Xem `src/soibill/forensics/inference_contract.json`.
- **Chấm đủ tile** 512, chồng lấn 64, một phiên ONNX. Không dùng INT8, không chấm riêng tile của trường, không chạy song song nhiều phiên. Notebook 06b–06d đã thử các phương án này và loại.
- **Điểm ảnh** = `agg_top0_5` (trung bình 0,5% điểm ảnh cao nhất của toàn bản đồ). Điểm trường chỉ dùng để chỉ ra trường đáng ngờ.
- **Ngưỡng đã khóa trên tập val**, không sửa: `src/soibill/forensics/thresholds.json`, gồm `soibill_vn_synthetic` 0,9873 và `document_scan` 0,9884. Tập test chỉ chạy một lần, dự kiến ngày 29/11.

## 4. Chuẩn bị máy

```powershell
git clone <repo> ; cd soibill-ai ; git checkout dev
py -m venv .venv
.venv\Scripts\pip install pytest hypothesis pillow pyyaml numpy cfn-lint onnxruntime
.venv\Scripts\python -m pytest tests -q        # hiện có 133 test, tất cả phải qua
.venv\Scripts\cfn-lint aws\template.yaml       # phải ra 0 lỗi
```

Dữ liệu không có trong git, cần tải từ Kaggle (tài khoản `penguinguci`):

| Cần | Lấy từ | Đặt vào |
|---|---|---|
| `model.onnx` (110 MB) | Output notebook `soibill-04b-forensics-training-v2`, thư mục `soibill-forensics-v2/` | `models/forensics/model.onnx` |
| Ảnh SoiBill-VN (`images/`, `masks/`, `clean/`…) | Output notebook `soibill-02-generate-soibill-vn`, thư mục `soibill-vn/` | `data/soibill-vn/generated/` (trừ `demo/` và `ledger.json`, hai thứ này đã có trong git) |

`labels.csv`, `ledger.json`, `data/splits/*`, ảnh demo và `data/metrics/*` đã có trong git.

Máy Windows: khi chạy script có in tiếng Việt, đặt `$env:PYTHONIOENCODING='utf-8'`. Nếu console không hiện gì, ghi output ra file rồi đọc.

## 5. Chạy task trong Kiro

1. Mở `.kiro/specs/forensics-service/tasks.md`, chạy toàn bộ task (Run all tasks), hoặc từng task theo thứ tự.
2. Xong forensics-service mới làm `.kiro/specs/fusion-and-ui/tasks.md`. Không chạy hai spec song song, vì cả hai sửa `aws/template.yaml`.
3. Task có dấu `*` là test tùy chọn; bỏ qua được nếu thiếu thời gian.
4. Sau mỗi spec: `pytest` phải qua hết, `cfn-lint` phải ra 0 lỗi, rồi commit và push.

## 6. Giao diện giữa các lớp đã có

Các handler được gọi trực tiếp bằng `lambda.invoke`, không qua API Gateway.

| Hàm | Event vào | Kết quả |
|---|---|---|
| Reader (`aws/lambda/handler_reader.py`) | `{"image_key": "uploads/<random>"}` | BillReading: `fields` (9 khóa, mỗi khóa có `value`, `line_id`, `bbox`, `status`), `ocr_lines`, `image_size`, `reader_status`, `timings_ms`; hoặc `{"error_code", "message"}` |
| Ledger (`handler_ledger.py`) | `{"bill_reading", "seller_id", "request_time"}` | ReconcileResult: `status` (`match`, `mismatch`, `not_found`, `ambiguous`, `no_ledger`, `unavailable`), `reason`, `txn_id`, `fields` (5 phép so), `matched_on`, `mismatched_fields`, `candidates_count`, `timings_ms` |
| Consistency (`handler_consistency.py`) | `{"bill_reading", "request_time", "expected_receiver"?, "font_features"?}` | ConsistencyResult: `brand`, `rules` (11 luật), `violations`, `violation_count`, `layout_distance`, `timings_ms` |

Code dùng chung nên tái sử dụng:
- `src/soibill/config.py`: đọc biến môi trường; thêm biến mới theo cùng kiểu.
- `src/soibill/utils/logger.py`: log JSON, tự che tên và số tài khoản.
- `src/soibill/utils/image_utils.py`: kiểm tra ảnh và thu nhỏ cạnh dài về 2.000 px. Forensics phải dùng đúng hàm này.
- `src/soibill/bill_reader/evaluation/protocol.py`: chốt chạy test một lần, hậu xử lý ngẫu nhiên, ghi seed vào README.
- `data/metrics/evaluation-results.json`: mỗi spec chỉ ghi vào khóa của mình (hiện có `ledger_reconcile`).

## 7. Việc đang dở và rủi ro

- Đang thử deploy reader, ledger và consistency bằng `scripts/smoke-test-layers.sh`. Kết quả mong đợi: demo 1 `match`, demo 2 `not_found`, demo 3 `mismatch`.
- Prompt đọc bill chưa chạy với Nova thật. Cần đo trên Regression_Set_20 (`python -m soibill.bill_reader.evaluation.regression --record`).
- Thông số lớp sổ (dung sai 300 giây, cửa sổ 1.800 giây, ngưỡng bố cục 0,105) đang khóa bằng nhãn đúng. Phải khóa lại khi có output thật của reader.
- Ảnh F2 (250 ảnh trong `f2_pending/`) chưa được sinh bằng Nova Canvas. Kịch bản demo 4 cần F2.
- Forensics ở 3.008 MB có thể mất 10–25 giây mỗi bill. Nếu vượt mục tiêu thì ghi là kết quả âm, không đổi mô hình.

## 8. Mốc thời gian

| Ngày | Việc |
|---|---|
| Đến 28/11 | Code xong forensics-service và fusion-and-ui |
| 29/11 | Deploy toàn hệ thống, chạy tập test một lần (notebook 07) |
| 01/12 | Nộp bản đầu |
| 03/12 23:59 | Hạn cuối |
