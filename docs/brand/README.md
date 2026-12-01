# Logo SoiBill

Biểu tượng: tờ bill có mép răng cưa ở đáy, kèm kính lúp ở góc phải dưới ("soi bill"). Nền xanh chàm `#3346D3`, nét trắng. Không dùng hồng hay tím đậm và không có hình dạng của ví hay ngân hàng nào (sản phẩm chỉ dùng thương hiệu giả lập).

| File | Dùng cho |
|---|---|
| `soibill-logo-mark.svg` | Biểu tượng vector (cùng bản với `frontend/public/logo-mark.svg` và `favicon.svg`) |
| `soibill-logo-mark-512.png` | Biểu tượng 512 px, nền trong suốt (slide, tài liệu) |
| `soibill-logo-horizontal.png` | Biểu tượng và chữ "SoiBill" nằm ngang, chữ đen, nền trong suốt, dùng trên nền sáng |
| `soibill-logo-horizontal-white.png` | Như trên, chữ trắng, dùng trên nền tối hoặc nền xanh chàm |

Trong giao diện: `frontend/src/components/Logo.tsx` (biểu tượng và chữ), `AppHeader.tsx` (header chung của hai trang), `frontend/index.html` (tiêu đề tab, favicon, biểu tượng iOS, ảnh chia sẻ). Tiêu đề tab: "SoiBill · Soi bill chuyển khoản" (người bán) và "Bảng chuyên viên · SoiBill".

Quy tắc dùng: để khoảng trống quanh biểu tượng ít nhất bằng một phần tư chiều cao; không đổi màu nền sang hồng hoặc tím; không kéo giãn. Các file PNG tạo lại bằng `node scripts/make-logos.mjs` nếu đổi thiết kế (cần Node và Microsoft Edge).
