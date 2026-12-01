# API

`POST /check`: nhận ảnh bill, trả `check_id`, `verdict`, `verdict_vi`, `risk`, `ledger`, `fields`, `consistency`, `forensics`, `explanation_vi`, `stop_point`.

Schema chi tiết sẽ bổ sung khi viết spec `fusion-and-ui`.

## `POST /check/{id}/forensics` (01/12)

Pháp y ảnh theo yêu cầu cho một lượt soi của chính trình duyệt này (cùng `X-Client-Token`). Mất khoảng 10 đến 15 giây. **Không đổi `verdict`, `risk_level` hay `flags`.**

- Thành công (200): `CheckResult` với `forensics_state` = `DONE`, `forensics.status` = `OK`, `forensics.image_above_threshold` (đúng/sai so với ngưỡng đã khóa), và `forensics.heatmap_url` (ảnh PNG trong suốt, chỉ có khi vượt ngưỡng). Gọi lần hai trả đúng kết quả đã lưu, không chạy lại.
- Không chạy được (200): `forensics_state` = `FAILED`, `forensics.status` = `MODEL_UNAVAILABLE`, kết luận giữ nguyên; gọi lại được.
- 404 `CHECK_NOT_FOUND`: lượt soi không tồn tại, đã hết hạn hoặc thuộc trình duyệt khác. Kết quả của bill mẫu lấy từ bộ nhớ đệm không dùng được route này (ảnh không được giữ lại).
- 503 `SERVICE_UNAVAILABLE`: chưa cấu hình hàm pháp y.
- Giới hạn tốc độ riêng: 1 lần mỗi giây, đột biến 2.

## Bảng chuyên viên (01/12)

Xác thực bằng `Authorization: Bearer <token>`, không dùng `X-Client-Token`. Tắt (503 `SERVICE_UNAVAILABLE`) khi chưa đặt `OFFICER_ACCOUNTS`. Thiếu, sai hoặc hết hạn token: 401 `OFFICER_UNAUTHORIZED`.

- `POST /officer/login` thân `{"username": "...", "password": "..."}` trả `{"token", "username", "expires_in"}` (8 giờ). Sai tên hoặc mật khẩu: 401 sau 0,6 giây, cùng một thông báo cho cả hai trường hợp. Giới hạn 1 lần mỗi giây.
- `GET /officer/queue` trả `{"items": [...]}`: tối đa 50 lượt soi bị đánh dấu, mới nhất trước. Mỗi dòng gồm mã lượt soi, thời gian, số tiền, kết luận, trạng thái sổ, số luật mẫu đạt, trạng thái pháp y, mã cửa hàng rút gọn (6 ký tự đầu của băm), quyết định và `decided_by`. Không có tên người gửi, số tài khoản hay ảnh.
- `GET /officer/checks/{id}` trả `CheckResult` đầy đủ kèm `officer_decision`, `officer_by`, `officer_at`, `forensics.image_url` và `forensics.heatmap_url` (đường dẫn ký sẵn, 15 phút).
- `POST /officer/checks/{id}/decision` thân `{"decision": "confirmed" | "rejected"}`; ghi vào lượt soi cùng tên người dùng và giờ, ghi đè được (lần sau thay lần trước). Trả `{"check_id", "decision", "officer_by", "officer_at"}`. 404 nếu lượt soi không còn.
