# Trang xem trước SoiBill

Trang tĩnh, dữ liệu giả lập, không gọi API. Dùng để xem giao diện màn hình kết quả.

## Chạy

Từ thư mục gốc của repo:

```
.venv\Scripts\python -m http.server 5500 -d frontend
```

Mở `http://localhost:5500/preview/`. Không cần npm hay bước build.

Trang đọc `../public/demo/demo.json` và ảnh trong `../public/demo/`. Kịch bản không có ảnh bị vô hiệu hóa.

## Thay thế

Trang này sẽ được thay bằng ứng dụng web của spec fusion-and-ui (task 14). Khi ứng dụng đó sẵn sàng, xóa thư mục `frontend/preview/`.
