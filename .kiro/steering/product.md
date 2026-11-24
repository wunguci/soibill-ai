# SoiBill

Mục tiêu: trả lời "tiền trong bill đã vào sổ chưa, ảnh có bị sửa không" trong dưới 5 giây.

Ba kết luận duy nhất: RECEIVED (Đã nhận tiền), NOT_FOUND (Chưa thấy tiền, đừng giao hàng), TAMPERED_SUSPECTED (Ảnh có dấu hiệu sửa).

Luật cứng, chạy sau cùng, không mô hình nào ghi đè:
1. Có sổ mà không có giao dịch khớp -> không bao giờ RECEIVED.
2. Mã giao dịch khớp nhưng số tiền lệch -> ít nhất TAMPERED_SUSPECTED.
3. LLM chỉ trích xuất và diễn đạt; mọi quyết định nằm trong mã Python.

Câu chữ không buộc tội: dùng "Chưa thấy tiền", không dùng "Bill giả", "lừa đảo", "gian lận".

Dữ liệu: chỉ thương hiệu giả lập Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa. Không dùng logo, tên ngân hàng thật.

Đo lường: không chỉnh ngưỡng trên tập kiểm tra; ghi seed và ngày tải dữ liệu.
