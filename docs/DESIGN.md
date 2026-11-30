# Design decisions

Giao diện người bán của SoiBill (mốc 3, 28/11). Mục tiêu: người bán đọc được kết luận, một lý do và việc nên làm ngay trên màn đầu, rồi bấm một nút.

## Nhận diện riêng

SoiBill không dùng tên, logo, màu hay bố cục của MoMo, và không giống một ngân hàng hay ví điện tử nào. Cụ thể:
- Không dùng hồng hay tím đỏ (màu của MoMo), xanh lá của các ngân hàng lớn, đỏ thương hiệu hay xanh dương thương hiệu của ví.
- Không có lưới biểu tượng dịch vụ, không có thẻ số dư, không có banner khuyến mãi, không có logo hình. Tên "SoiBill" chỉ là chữ.
- Ảnh và dữ liệu mẫu chỉ dùng thương hiệu giả lập Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa.

Gốc của bảng màu là "giấy và mực": nền giấy ấm, chữ màu mực than, một màu nhấn nghệ (saffron) chỉ dùng cho viền focus và điểm nhấn nhỏ.

## Bảng màu

| Token | Giá trị | Dùng cho | Độ tương phản |
|---|---|---|---|
| `--paper` | `#F7F5F0` | nền trang | |
| `--surface` | `#FFFFFF` | thẻ, thanh hành động | |
| `--ink` | `#1C1E21` | chữ chính, nút chính | 15,3:1 trên `--paper` |
| `--ink-soft` | `#4A4F57` | chữ phụ | 7,6:1 trên `--paper` |
| `--line` | `#D9D5CC` | viền thẻ, đường kẻ | |
| `--saffron` | `#E3A008` | viền focus (vòng ngoài), điểm nhấn nhỏ | 2,1:1 trên `--paper`, nên luôn đi kèm vòng trong màu `--ink` (15,3:1) |
| `--ok` / `--ok-bg` | `#2F6B47` / `#E7F0EA` | khớp sổ | 5,4:1 trên `--ok-bg` |
| `--warn` / `--warn-bg` | `#8A5300` / `#F7EEDD` | chưa thấy trong sổ | 5,5:1 trên `--warn-bg` |
| `--danger` / `--danger-bg` | `#A3271F` / `#F6E6E4` | số tiền hoặc thông tin không khớp sổ | 6,1:1 trên `--danger-bg` |
| `--neutral` / `--neutral-bg` | `#4F5864` / `#ECEDEF` | chưa đối chiếu được | 6,2:1 trên `--neutral-bg` |
| `--info` / `--info-bg` | `#38506E` / `#E6EBF1` | chưa đọc được bill | 6,9:1 trên `--info-bg` |

Tỷ lệ tính theo công thức WCAG 2.x; mọi cặp chữ và nền đều từ 4,5:1 trở lên. Nút chính: chữ trắng trên `--ink`, 16,7:1.

Màu trạng thái không bao giờ là tín hiệu duy nhất: mỗi trạng thái có tiêu đề chữ và một ký hiệu (✓, ≠, …, ?, ↻).

## Phông chữ

- **Be Vietnam Pro** (SIL Open Font License), tự host qua gói `@fontsource/be-vietnam-pro`, chỉ nạp subset `vietnamese` và `latin`, độ đậm 400, 600, 700. Không gọi Google Fonts lúc chạy.
- Dự phòng: `system-ui, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`.
- Số tiền dùng `font-variant-numeric: tabular-nums`.

| Cấp | Cỡ | Dùng cho |
|---|---|---|
| Tiêu đề trạng thái | 26px / 700 | trạng thái suy ra (ví dụ "Khớp sổ") |
| Số tiền | 22px / 700 | số tiền trên bill |
| Chữ chính | 16px / 400 | lý do, việc nên làm |
| Chữ phụ | 14px / 400 (không nhỏ hơn) | nhãn, cách đọc số tiền, mã lượt soi |

## Bố cục

- Một cột, rộng tối đa 480px, căn giữa; dùng được từ màn 320px.
- Màn kết quả: trạng thái, nhãn kết luận của hệ thống (`verdict_vi`, nguyên văn), một lý do (`explanation_vi`), việc nên làm (`stop_point`), số tiền kèm cách đọc bằng chữ. Phần này nằm trong màn đầu. Chi tiết (so với sổ, các bước đã chạy, thời gian từng lớp) nằm trong phần "Xem chi tiết" thu gọn.
- Thanh hành động dính ở đáy màn hình: một nút chính (nền `--ink`, chữ trắng, cao 48px) và tối đa một nút phụ (viền). Nội dung trang có khoảng đệm dưới bằng chiều cao thanh này.
- Mức rủi ro chỉ hiện chữ Cao / Vừa / Thấp kèm "(ước lượng)". Không hiện số rủi ro thập phân.
- Kiểm tra ảnh: khi không có kết quả pháp y thì ghi "Chưa kiểm tra ảnh". Không có câu trấn an nào kiểu "Không thấy vùng sửa".

## Năm trạng thái hiển thị

Suy ra từ `verdict`, `ledger.status` và `flags`; không đổi Decision_Table hay nhãn trong CheckResult. Thứ tự xét:

| Thứ tự | Điều kiện | Trạng thái |
|---|---|---|
| 1 | cờ `RETAKE_PHOTO` hoặc `reader_status` khác `OK` | Chưa đọc được bill |
| 2 | `ledger.status` = `mismatch` | Số tiền trên bill không khớp sổ (khi `amount_vnd` lệch), hoặc Thông tin trên bill không khớp sổ |
| 3 | `verdict` = `RECEIVED` | Khớp sổ |
| 4 | `ledger.status` = `no_ledger` hoặc `unavailable` | Chưa đối chiếu được |
| 5 | còn lại | Chưa thấy trong sổ |

Màu đi theo `verdict` (RECEIVED xanh `--ok`, TAMPERED_SUSPECTED đỏ gạch `--danger`), nên một tiêu đề nhẹ hơn không bao giờ trông an toàn hơn kết luận. Khi tiêu đề khác `verdict_vi`, `verdict_vi` hiện thành một nhãn nhỏ bên dưới tiêu đề.

## Trợ năng

- Mọi phần tử bấm được có viền focus 3px `--saffron` cộng vòng trong 2px `--ink` (`:focus-visible`).
- Kết quả và lỗi được thông báo qua vùng `aria-live="polite"`; khi kết quả hiện, focus chuyển tới tiêu đề trạng thái.
- Vùng chọn ảnh dùng được bằng bàn phím, kéo thả, hoặc dán ảnh (Ctrl+V).
- Ảnh có chữ thay thế; trạng thái có chữ, không chỉ dựa vào màu.
