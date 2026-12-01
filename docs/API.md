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
