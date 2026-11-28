# Quyết định khi spec mâu thuẫn

Nhật ký các chỗ spec (`.kiro/specs/forensics-service`, `.kiro/specs/fusion-and-ui`) mâu thuẫn với nhau, với quyết định của nhóm hoặc với môi trường. Mỗi mục ghi ngày, mâu thuẫn, lựa chọn và lý do. Requirements và design sẽ được cập nhật theo các mục này vào 02/12.

Quyết định phạm vi của nhóm (28/11), làm nền cho các mục bên dưới:
- Forensics theo phương án A: không triển khai Lambda forensics; `layer_status.forensics` = `SKIPPED_NOT_DEPLOYED`.
- Không có Explainer Nova Micro; giải thích luôn dùng template.
- Ngoài phạm vi: Officer Console, history, ledger view, settings, radar, followup, Evaluation_Harness đầy đủ.
- Coi như không có LightGBM (chạy rules-only); không làm task 12.2 (static site) khi chưa có trả lời của trưởng nhóm.

| Ngày | Mâu thuẫn | Lựa chọn | Lý do |
|---|---|---|---|
| 28/11 | Task ghi Python 3.12, `pyproject.toml` ghi `>=3.12`; .venv của nhóm là 3.11.9. | Viết mã tương thích 3.11 (không `type X = ...`, không PEP 695). Giữ nguyên `pyproject.toml`. | Test phải chạy trên .venv hiện có. |
| 28/11 | Forensics_Status trong spec không có giá trị cho "chưa triển khai". | Thêm `SKIPPED_NOT_DEPLOYED` vào `FORENSICS_STATUSES` và vào tập `layer_status.forensics`. Kết quả có 9 khóa, mọi điểm null, không cờ. | Phương án A. Giá trị trung tính, không nói gì về ảnh. |
| 28/11 | Design fusion ghi CheckResult 22 khóa; requirement 11.1 liệt kê 24 khóa. | Dùng 24 khóa của 11.1. | Requirement là nguồn chính; task 1.2 cũng ghi vậy. |
| 28/11 | 4.10 thêm `FORENSICS_UNAVAILABLE` cho mọi trạng thái forensics không chờ, không bỏ qua; áp cho `SKIPPED_NOT_DEPLOYED` thì nghe như có lỗi. | `SKIPPED_NOT_DEPLOYED` không thêm cờ, nhưng `reduced_confidence` = true. Giao diện hiển thị "Chưa kiểm tra ảnh". | Quyết định của người dùng. Ảnh chưa được kiểm tra nên độ tin cậy thấp hơn, nhưng không có lỗi. |
| 28/11 | 4.9 nói mọi `layer_status` khác `OK` làm giảm độ tin cậy; design nói "false-able khi skipped". | Chỉ `SKIPPED_NO_SELLER` và `SKIPPED_CONFIRMED_MATCH` không làm giảm. Chế độ không có sổ vẫn giảm qua điều kiện `ledger.status = no_ledger` và có cờ riêng `NO_LEDGER_REDUCED_CONFIDENCE` (có test). | Hai giá trị đó là bỏ qua có chủ đích; 4.9 đã tự loại trừ `SKIPPED_NO_SELLER`. |
| 28/11 | 4.12 chỉ nói `TXN_ID_NOT_COMPARED` cho trường hợp ứng viên mờ đơn lẻ. | Thêm cờ khi ledger `match` mà `txn_id` không nằm trong `matched_on` hay `mismatched_fields`. | Dữ liệu ledger không ghi riêng "khớp mờ"; điều kiện này bao trường hợp 4.12. Confirmed_Match (glossary) không đòi `txn_id`, nên RECEIVED vẫn có thể ra mà không so `txn_id`; cờ cho người xem biết điều đó. |
| 28/11 | 9.9 có bản tham chiếu "A clean image is not enough", nhưng cũng cấm ám chỉ ảnh chưa bị sửa. | Văn bản: "Chỉ có ảnh thì chưa đủ, cần có dòng ghi trong sổ." | Không gọi ảnh là sạch. |
| 28/11 | 5.8 nâng risk lên `risk_threshold`; 11.3 đòi risk có 4 chữ số thập phân. Làm tròn thường có thể cho giá trị dưới ngưỡng. | Làm tròn lên 4 chữ số (`_ceil4`). | Property test của Hard rule 2 tìm ra lỗi này. |
| 28/11 | Marker `slow` cần đăng ký trong cấu hình pytest, nhưng `pyproject.toml` được giữ nguyên. | Đăng ký trong `tests/fusion/conftest.py` (`pytest_configure`). Hook chạy `-m "not slow"`; `pytest tests` đầy đủ vẫn chạy. | Không sửa `pyproject.toml`. |
| 28/11 | 11.2 đòi `verdict_vi` là nhãn cố định của Verdict; người dùng yêu cầu chế độ không có sổ hiển thị "Chưa đối chiếu được". | Khi `ledger.status` = `no_ledger`, NOT_FOUND có nhãn "Chưa đối chiếu được". Verdict và Severity giữ nguyên. Nhãn vẫn cố định theo cặp (verdict, chế độ sổ); validator kiểm tra. | Không có sổ thì hệ thống không biết tiền đã về hay chưa; "Chưa thấy tiền" gợi ý sai là đã tra sổ. |
| 28/11 | Design `build_check_result(evidence, explain_cutoff_ms_remaining, artifact, bedrock_client)`. | Chữ ký: `build_check_result(evidence, *, check_id, created_at, expires_at, forensics_state, demo, timings_ms, model=None, ...)`. Không có tham số Bedrock. `model` là đối tượng có `score`, `entry`, `model_version`. | Không có Explainer. Loader Fusion_Artifact (task 4.1) chưa làm; giao diện `model` cho phép gắn sau. |
| 28/11 | 6.8 thêm `FUSION_MODEL_UNAVAILABLE` khi thiếu Fusion_Artifact. Đang chạy rules-only có chủ đích. | Vẫn thêm cờ cho mọi kết quả rules-only do thiếu model; `risk_calibrated` = false; `reduced_confidence` = true. | Đúng 6.8 và báo trung thực rằng risk là ước lượng. |
| 28/11 | `forensics_state` chỉ có `PENDING`, `DONE`, `FAILED`, `SKIPPED`; chưa có giá trị cho "chưa triển khai". | Dùng `SKIPPED` khi forensics chưa triển khai. | `FAILED` sẽ kèm `FORENSICS_UNAVAILABLE` (2.12), ngược với quyết định không thêm cờ. |
| 28/11 | Giá trị rules-only (`RULES_VIOLATION_WEIGHT`, `RULES_LAYOUT_WEIGHT`, bảng ngưỡng) phải khóa trên val (7.2). | Giữ giá trị tạm, ghi "chưa hiệu chỉnh trên val" trong mã, `RULES_ONLY_LOCK_DATE` = None. Không chỉnh cho khớp demo. | Chưa có output thật của reader trên val. |
