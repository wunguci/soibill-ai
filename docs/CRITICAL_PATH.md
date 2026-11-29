# Đường găng forensics-service và fusion-and-ui (từ 28/11)

Bốn mốc, làm theo thứ tự:
1. `build_check_result`
2. Handler điều phối và API: reader, ledger, consistency, fusion; forensics `SKIPPED_NOT_DEPLOYED`
3. Giao diện người bán: tải ảnh, trạng thái chờ, kết quả, bill mẫu bấm thử
4. Chuẩn bị triển khai

Lý do bỏ hoặc hoãn từng task được ghi ngay trong `tasks.md` của mỗi spec. Chỗ spec mâu thuẫn ghi ở `docs/DECISIONS.md`. Các task có dấu `*` đều bỏ, trừ fusion 3.3 và 3.4 (đã xong).

## fusion-and-ui

| Task | Nội dung | Mốc | Trạng thái |
|---|---|---|---|
| 1.1, 1.2, 2.1, 3.1, 3.2, 3.3*, 3.4*, 5.2 | Kiểu, CheckResult, features, Decision_Table, Hard_Rules, templates | trước mốc 1 | Xong |
| 7.1 | `build_check_result` | 1 | Xong |
| 1.5 (thêm) | Siết Confirmed_Match, cờ `TXN_ALREADY_CHECKED` ở phía fusion | 1.5 | Xong. Phần lưu và tra mã giao dịch đã khớp nằm trong 11.1 (mốc 2) |
| 8 | Checkpoint | 1 | Xong |
| 4.1 | Nạp Fusion_Artifact (LightGBM) | - | Hoãn: chờ trưởng nhóm; đang chạy rules-only. `build_check_result` đã nhận `model` để gắn sau |
| 5.1 | Explanation_Verifier | - | Bỏ: không có Explainer nên không có ứng viên cần kiểm; template được test trực tiếp |
| 6.1 | Explainer Nova Micro | - | Bỏ: quyết định 2 |
| 9.1 | `orchestrator_logic.py` | 2 | Xong (chờ duyệt commit). Rút gọn: thứ tự kiểm tra, deadline (không có Explainer), Synthetic_Result, Check_Id, hết hạn. Bỏ followup, Monotone_Update, cụm radar, CSV |
| 10.1 | Fusion_Handler | 2 | Xong (chờ duyệt commit). Làm |
| 11.1 | Tiếp nhận và `POST /check` | 2 | Xong (chờ duyệt commit). Làm, gồm **dấu mã giao dịch đã khớp** (`TXN_ALREADY_CHECKED`, `PutItem` có điều kiện), **trần lượt soi** (pool công khai và pool giám khảo tách riêng; trần phiên mỗi ngày, cả pool mỗi ngày, trọn đời; mỗi trần một `UpdateItem` có điều kiện; 429 `RATE_LIMITED`, `DAILY_CAPACITY` kèm `Retry-After`, hoặc `LIFETIME_CAPACITY`) và bộ đếm Check_Id. Không gọi Forensics_Followup |
| 11.2 | Route người bán | 2 | Xong (chờ duyệt commit). Rút gọn: `GET /check/{id}` và `DELETE /check/{id}` (xóa theo yêu cầu, 16.8). Bỏ `GET /checks` (history) và ledger view |
| 11.3 | Route Officer | - | Bỏ: ngoài phạm vi |
| 11.9 | Forensics_Followup | - | Bỏ: ngoài phạm vi và phương án A |
| 13 | Checkpoint | 2 | Xong (chờ duyệt commit). Làm |
| 14.1 | Nền frontend | 3 | Làm, không có sidebar Officer |
| 14.3 | Trang chủ và tải ảnh | 3 | Rút gọn: bỏ chip trạng thái sổ và 5 lượt gần nhất (cần ledger view và history) |
| 14.4 | Màn hình kết quả | 3 | Làm, có "Chưa kiểm tra ảnh" cho `SKIPPED_NOT_DEPLOYED` và "Chưa đối chiếu được" cho chế độ không có sổ |
| 14.5 | History, Ledger, Settings | - | Bỏ: ngoài phạm vi |
| 14.6 | Kịch bản demo | 3 | Rút gọn: kịch bản 1 đến 3. Bỏ kịch bản 4 (cần ảnh F2) và `scripts/prepare-demo-scenarios.py` (đã có `frontend/public/demo/demo.json`) |
| 14.7, 14.8 | Officer Console, radar | - | Bỏ: ngoài phạm vi |
| 15 | Checkpoint | 3 | Làm |
| 12.1 | SAM: API, hàm, bảng, bucket | 4 | Rút gọn: không có hàm forensics, followup, ledger view, JWT authorizer, SNS. Không thêm `AWS::IAM::*` |
| 12.2 | Static site (CloudFront) | - | Hoãn: chờ trưởng nhóm |
| 17 | Checkpoint cuối | 4 | Làm |
| 16.1 đến 16.5 | Evaluation_Harness | - | Bỏ: ngoài phạm vi. Kết quả 3 kịch bản demo được báo tay sau mỗi mốc |

Đề xuất thêm cho mốc 4 (chưa có task): cập nhật `docs/DEPLOY.md` cho Orchestrator và Fusion_Handler, và mở rộng `scripts/smoke-test-layers.sh` thành smoke test `POST /check`. Hai việc này cần người dùng duyệt, vì `scripts/` nằm ngoài các thư mục được commit.

## forensics-service

| Task | Nội dung | Mốc | Trạng thái |
|---|---|---|---|
| 1.1, 1.2 | Kiểu, kết quả, `build_skipped_result` | trước mốc 1 | Xong |
| 2.1, 3.1, 3.2, 4.1, 5.1, 6.1, 6.2, 7.1 | Lõi pháp y (ngưỡng, tile, ONNX, heatmap, chấm điểm, meta ảnh) | - | Bỏ: phương án A, không có đường gọi tới |
| 9.1 | Forensics_Handler | - | Bỏ: phương án A |
| 10.1 | Container và SAM | - | Bỏ: phương án A |
| 12.1 đến 12.6 | Evaluation_Harness | - | Bỏ: ngoài phạm vi |
| 8, 11, 13 | Checkpoint | - | Bỏ: không còn task để kiểm |
