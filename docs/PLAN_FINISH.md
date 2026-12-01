# Kế hoạch hoàn thiện 01/12 đến 03/12 (hạn 03/12, 23:59:59)

Mục tiêu: đưa pháp y ảnh lên sản phẩm như một bước **bổ sung theo yêu cầu**, hoàn thiện giao diện và tài liệu, rồi nộp. Bước này **không đổi kết luận** (ngưỡng hợp nhất chưa hiệu chỉnh với pháp y; xem `docs/DECISIONS.md`, mục 01/12).

## Thiết kế (chọn ngày 01/12 sau khi đo)

- Hàm Lambda `soibill-forensics` dùng chung image, 3.008 MB, mỗi lần gọi chạy một nhóm tile (khoảng 2 tile) và trả xác suất của tile (uint16, nén).
- Route mới `POST /check/{id}/forensics`: Orchestrator đọc kích thước ảnh, chia 10 tile thành khoảng 5 nhóm, gọi 5 lần song song, gộp, tính điểm ảnh, vẽ bản đồ nhiệt (S3), cập nhật kết quả đã lưu (`forensics_state` = `DONE`). Mỗi lượt soi chạy pháp y tối đa một lần.
- Giao diện: hàng "Pháp y ảnh" có nút "Kiểm tra ảnh sâu (khoảng 10 đến 15 giây)"; kết quả hiện mức điểm, và bản đồ nhiệt chỉ khi điểm vượt ngưỡng đã khóa (0,9873). Từ ngữ giữ quy tắc: không trấn an về ảnh, không in điểm thập phân.
- Lý do bất đồng bộ theo yêu cầu thay vì trong `POST /check`: một lượt soi phải dưới 25 giây; pháp y đo được 15 đến 18 giây trên CPU máy dev.

## Cửa chặn (nếu không qua thì dừng, ghi kết quả âm và quay về phương án A)

- **G1 (cuối 01/12):** một lần gọi hàm pháp y xử lý 2 tile trên Lambda ấm ≤ 10 giây; khởi tạo lạnh ≤ 10 giây.
- **G2 (cuối 02/12):** từ lúc bấm nút đến lúc có kết quả ≤ 20 giây, không bị chặn đồng thời khi một người soi.

## Lịch

| Khi | Việc | Ra sản phẩm |
|---|---|---|
| 01/12 sáng | Lõi suy luận, ngưỡng, bản đồ nhiệt, hàm Lambda, test | Mã + test chạy cục bộ |
| 01/12 chiều | Template, Dockerfile, tải `model.onnx` lên CloudShell, deploy riêng hàm pháp y, **đo (G1)** | Số đo thật trên Lambda |
| 02/12 sáng | Route `POST /check/{id}/forensics`, chia việc, gộp, bản đồ nhiệt lên S3, cập nhật kết quả, test | Orchestrator mới |
| 02/12 chiều | Giao diện: nút, màn chờ, hàng pháp y, lớp phủ bản đồ nhiệt, Bảng chuyên viên đọc điểm pháp y | Bản giao diện mới |
| 02/12 tối | Deploy, smoke test, **đo đầu cuối (G2)** | Số đo đầu cuối |
| 03/12 sáng | Tài liệu (SCOPE, DECISIONS, DESIGN, DEPLOY, DEMO_SCRIPT, HANDOFF, tasks), nạp lại sổ giả lập, merge `main`, thử trình duyệt | Bản nộp |
| 03/12 chiều | Slide, video 3 phút, kiểm tra lần cuối, nộp (dự phòng đến 23:59:59) | Nộp |

## Việc cần bạn làm trên CloudShell

1. Tải `models/forensics/model.onnx` (110 MB, bị `.gitignore`) lên `~/soibill-ai/models/forensics/` bằng Actions → Upload file. Nếu không có file này, image không build được.
2. Chạy các lệnh deploy và đo mà tôi đưa ở từng cửa chặn, rồi gửi lại output.

## Không làm (ghi rõ để khỏi hứa quá)

- Không đưa điểm pháp y vào kết luận. Không chấm điểm theo trường (H1 là kết quả âm).
- Không Forensics_Followup tự chạy sau mỗi lượt soi, không LightGBM. Bảng chuyên viên có dữ liệu thật từ 01/12 tối, đăng nhập bằng tài khoản và mật khẩu (không có đặt lại mật khẩu, khóa tài khoản, phân quyền).

## Tiến độ (cập nhật 01/12, tối)

| Việc | Tình trạng |
|---|---|
| Lõi suy luận, ngưỡng, bản đồ nhiệt, hàm Lambda, test | Xong. Chia 5 nhóm qua hàm rồi gộp cho đúng điểm của chạy một lượt (0,9741 trên bill mẫu 3) |
| Template, Dockerfile, model trong image, deploy hàm, **G1** | **Qua.** 2 tile ấm 4,8 giây; 5 nhóm song song 10,5 giây (4 container nguội); lần đầu sau deploy 31 giây |
| Route `POST /check/{id}/forensics`, chia việc, gộp, bản đồ nhiệt lên S3, lưu kết quả | Xong, có test, **đã deploy** (01/12), đã kiểm chứng cả đường có bản đồ nhiệt |
| Giao diện: nút, chờ, kết quả, lớp phủ, bill mẫu tính sẵn | Xong, có test, **đã lên Cloudflare** |
| Deploy route, smoke test, **G2** (bấm nút đến kết quả ≤ 20 giây) | **Qua**: 9 đến 10 giây trên một bill, container ấm. Bản đồ nhiệt đã thử trên AWS với bill val `vn_01125.jpg`: vượt ngưỡng, ô số tiền tô đỏ, kết luận không đổi |
| Tài liệu SCOPE, DECISIONS, DESIGN, DEPLOY, DEMO_SCRIPT, HANDOFF, API, tasks | Đã cập nhật, kể cả số đo G2 |
| Bảng chuyên viên: tài khoản và mật khẩu, hàng chờ thật, chi tiết, quyết định kèm người xử lý | Đã viết và có test (01/12 tối). **Cần deploy** với `OfficerAccounts` (docs/DEPLOY.md, 6g) |
