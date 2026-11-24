# Kiến trúc

Năm lớp xử lý. Lớp 2, 3, 4 chạy song song sau lớp 1.

1. Đọc bill: PaddleOCR + Claude Haiku, mỗi giá trị trỏ về một dòng OCR.
2. Đối soát: khớp mã giao dịch, số tiền, thời gian, người gửi với sổ.
3. Nhất quán: định dạng mã, logic thời gian, khoảng cách bố cục với mẫu.
4. Pháp y theo trường: bản đồ nhiệt, điểm từng trường.
5. Trộn và giải thích: LightGBM đơn điệu + isotonic + luật cứng; Haiku diễn đạt.

Chi tiết sẽ bổ sung trong `design.md` của từng spec.
