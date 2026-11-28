# Tech stack

- Python 3.12, mã ứng dụng trong `src/soibill/`, mỗi lớp một package.
- Suy luận trên AWS Lambda (container image cho OCR và ONNX Runtime), API Gateway HTTP API.
- Bedrock: chỉ Amazon Nova (tài khoản sandbox không dùng được Claude). Nova 2 Lite đọc bill (`us.amazon.nova-2-lite-v1:0`; Nova Lite bản 1 bị loại vì tự sửa dấu tiếng Việt), Nova Micro viết giải thích (`us.amazon.nova-micro-v1:0`), Nova Canvas sinh ảnh F2 (chạy một lần).
- Lưu trữ: DynamoDB (ledger, checks; TTL 7 ngày), S3 (ảnh tải lên, tự xóa sau 7 ngày).
- Hạ tầng bằng AWS SAM, dựng lại được trong một lệnh, deploy từ AWS CloudShell ở us-east-1 (tài khoản không cấp access key).
- IAM: mọi Lambda dùng role `hackathon-bedrock-lambda` do BTC tạo (tham số `ExecutionRoleArn`). Không tạo role, user hay access key. Quyền S3, DynamoDB và gọi Lambda cấp bằng resource policy trong `aws/template.yaml`.
- Lambda tối đa 3.008 MB (2 vCPU); log ở `/aws/lambda/<tên hàm>`, giữ 7 ngày.
- Huấn luyện pháp y chạy trên Kaggle (notebook trong `notebooks/`); Kiro không sửa notebook.
- Không để khóa hay bí mật trong mã; dùng biến môi trường (xem `.env.example`).
- Che số tài khoản và tên trong nhật ký.
- Ngân sách AWS dưới 20 USD; tài khoản sandbox tự khóa ở 20 USD và không xem được Billing, nên tự ước tính chi phí từ log (token, thời gian Lambda). Tài nguyên bị xóa ngày 15/12/2026.
