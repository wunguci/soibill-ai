# Tech stack

- Python 3.12, mã ứng dụng trong `src/soibill/`, mỗi lớp một package.
- Suy luận trên AWS Lambda (container image cho OCR và ONNX Runtime), API Gateway HTTP API.
- Bedrock: Claude Haiku 4.5 (đọc bill, giải thích), Amazon Nova Canvas (sinh ảnh F2, chạy một lần).
- Lưu trữ: DynamoDB (ledger, checks; TTL 7 ngày), S3 (ảnh tải lên, tự xóa sau 7 ngày).
- Hạ tầng bằng AWS SAM, dựng lại được trong một lệnh.
- Huấn luyện pháp y chạy trên Kaggle (notebook trong `notebooks/`); Kiro không sửa notebook.
- Không để khóa hay bí mật trong mã; dùng biến môi trường (xem `.env.example`).
- Che số tài khoản và tên trong nhật ký.
- Ngân sách AWS dưới 20 USD; cảnh báo ở 10 và 16 USD.
