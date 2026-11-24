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

## Dữ liệu và giấy phép

AIForge-Doc, DocTamper và TruFor chỉ dùng cho nghiên cứu, phi thương mại.
SoiBill-VN chỉ dùng thương hiệu giả lập (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa), không dùng logo hay tên ngân hàng thật.
