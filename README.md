# SoiBill

Soi bill chuyển khoản giả bằng AI: đối soát sổ giao dịch trước, pháp y ảnh sau.

Người bán dán ảnh bill và nhận một trong ba kết luận:

| Mã | Hiển thị |
|---|---|
| `RECEIVED` | Đã nhận tiền |
| `NOT_FOUND` | Chưa thấy tiền, đừng giao hàng |
| `TAMPERED_SUSPECTED` | Ảnh có dấu hiệu sửa |

## Năm lớp xử lý

1. Đọc bill (PaddleOCR + Claude Haiku, có kiểm chứng): `src/soibill/bill_reader`
2. Đối soát sổ giao dịch: `src/soibill/ledger`
3. Kiểm tra nhất quán mẫu: `src/soibill/consistency`
4. Pháp y theo trường: `src/soibill/forensics`
5. Trộn bằng chứng và giải thích: `src/soibill/fusion`

## Cấu trúc thư mục

| Thư mục | Nội dung |
|---|---|
| `.kiro/` | Steering và spec của Kiro |
| `data/` | Dữ liệu công khai và SoiBill-VN (nội dung không commit, xem `.gitignore`) |
| `notebooks/` | Notebook huấn luyện và đo, chạy trên Kaggle |
| `src/soibill/` | Mã ứng dụng, mỗi lớp một package |
| `aws/` | Hạ tầng (SAM), Lambda handler, prompt Bedrock |
| `frontend/` | Trang người bán và bảng chuyên viên rủi ro |
| `tests/` | Unit, integration, property, performance |
| `docs/` | Kiến trúc, API, demo |
| `scripts/` | Script tự động hóa |

## Bắt đầu

Xem `docs/SETUP.md`. Sao chép `.env.example` thành `.env` và điền giá trị.

## Giới hạn đã biết

Phần nào đã triển khai, phần nào chỉ nghiên cứu và phần nào ngoài phạm vi: xem `docs/SCOPE.md`.

- `seller_id` do client gửi lên và chưa gắn với tài khoản nào, nên ai cũng có thể đối chiếu với sổ của bất kỳ mã cửa hàng nào. Vì vậy bản demo chỉ dùng dữ liệu giả lập (sổ giả và thương hiệu giả lập).
- Trọng số `RULES_LAYOUT_WEIGHT`, `RULES_VIOLATION_WEIGHT` và bảng ngưỡng của chế độ rules-only (`src/soibill/config.py`) chưa được hiệu chỉnh trên tập kiểm định. Mức rủi ro hiển thị chỉ là ước lượng.
- Pháp y ảnh (lớp 4) chưa được triển khai: mọi kết quả có `forensics.status` = `SKIPPED_NOT_DEPLOYED`, và giao diện ghi "Chưa kiểm tra ảnh".

## Dữ liệu và giấy phép

AIForge-Doc, DocTamper và TruFor chỉ dùng cho nghiên cứu, phi thương mại.
SoiBill-VN chỉ dùng thương hiệu giả lập (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa), không dùng logo hay tên ngân hàng thật.
