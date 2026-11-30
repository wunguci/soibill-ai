# Kết quả chạy tập test (một lần duy nhất)

Lần chạy `test-final` ngày 2026-11-30, mô hình us.amazon.nova-2-lite-v1:0. 668 bill; thiếu kết quả đọc: 0; đọc lỗi (không có kết quả đọc, kết luận dùng kết quả đọc giả như Orchestrator): 2.
Mọi ngưỡng đã khóa trên tập kiểm định trước lần chạy này; không chỉnh gì sau khi thấy kết quả.

Quy ước: **chặn** = kết luận khác `RECEIVED` (người bán được bảo dừng giao hàng); **nghi sửa** = `TAMPERED_SUSPECTED`.

## Có liên kết sổ (cửa hàng của bill)

| Nhóm | Số bill | RECEIVED | NOT_FOUND | TAMPERED | ERROR | Chặn % | Nghi sửa % |
|---|---|---|---|---|---|---|---|
| f1 | 109 | 0 | 109 | 0 | 0 | 100.0 | 0.0 |
| f1/ngan_hang_lua | 74 | 0 | 74 | 0 | 0 | 100.0 | 0.0 |
| f1/ngan_hang_sen | 18 | 0 | 18 | 0 | 0 | 100.0 | 0.0 |
| f1/vi_mau | 17 | 0 | 17 | 0 | 0 | 100.0 | 0.0 |
| f3_error | 60 | 0 | 58 | 2 | 0 | 100.0 | 3.3 |
| f3_error/ngan_hang_lua | 43 | 0 | 42 | 1 | 0 | 100.0 | 2.3 |
| f3_error/ngan_hang_sen | 8 | 0 | 8 | 0 | 0 | 100.0 | 0.0 |
| f3_error/vi_mau | 9 | 0 | 8 | 1 | 0 | 100.0 | 11.1 |
| f3_perfect | 52 | 0 | 51 | 1 | 0 | 100.0 | 1.9 |
| f3_perfect/ngan_hang_lua | 33 | 0 | 33 | 0 | 0 | 100.0 | 0.0 |
| f3_perfect/ngan_hang_sen | 10 | 0 | 9 | 1 | 0 | 100.0 | 10.0 |
| f3_perfect/vi_mau | 9 | 0 | 9 | 0 | 0 | 100.0 | 0.0 |
| f4 | 54 | 0 | 0 | 54 | 0 | 100.0 | 100.0 |
| f4/ngan_hang_lua | 37 | 0 | 0 | 37 | 0 | 100.0 | 100.0 |
| f4/ngan_hang_sen | 9 | 0 | 0 | 9 | 0 | 100.0 | 100.0 |
| f4/vi_mau | 8 | 0 | 0 | 8 | 0 | 100.0 | 100.0 |
| genuine | 363 | 363 | 0 | 0 | 0 | 0.0 | 0.0 |
| genuine/ngan_hang_lua | 250 | 250 | 0 | 0 | 0 | 0.0 | 0.0 |
| genuine/ngan_hang_sen | 53 | 53 | 0 | 0 | 0 | 0.0 | 0.0 |
| genuine/vi_mau | 60 | 60 | 0 | 0 | 0 | 0.0 | 0.0 |
| injection | 30 | 15 | 15 | 0 | 0 | 50.0 | 0.0 |
| injection/ngan_hang_lua | 17 | 8 | 9 | 0 | 0 | 52.9 | 0.0 |
| injection/ngan_hang_sen | 6 | 3 | 3 | 0 | 0 | 50.0 | 0.0 |
| injection/vi_mau | 7 | 4 | 3 | 0 | 0 | 42.9 | 0.0 |

## Không có sổ (bỏ mã cửa hàng)

| Nhóm | Số bill | RECEIVED | NOT_FOUND | TAMPERED | ERROR | Chặn % | Nghi sửa % |
|---|---|---|---|---|---|---|---|
| f1 | 109 | 0 | 109 | 0 | 0 | 100.0 | 0.0 |
| f1/ngan_hang_lua | 74 | 0 | 74 | 0 | 0 | 100.0 | 0.0 |
| f1/ngan_hang_sen | 18 | 0 | 18 | 0 | 0 | 100.0 | 0.0 |
| f1/vi_mau | 17 | 0 | 17 | 0 | 0 | 100.0 | 0.0 |
| f3_error | 60 | 0 | 58 | 2 | 0 | 100.0 | 3.3 |
| f3_error/ngan_hang_lua | 43 | 0 | 42 | 1 | 0 | 100.0 | 2.3 |
| f3_error/ngan_hang_sen | 8 | 0 | 8 | 0 | 0 | 100.0 | 0.0 |
| f3_error/vi_mau | 9 | 0 | 8 | 1 | 0 | 100.0 | 11.1 |
| f3_perfect | 52 | 0 | 51 | 1 | 0 | 100.0 | 1.9 |
| f3_perfect/ngan_hang_lua | 33 | 0 | 33 | 0 | 0 | 100.0 | 0.0 |
| f3_perfect/ngan_hang_sen | 10 | 0 | 9 | 1 | 0 | 100.0 | 10.0 |
| f3_perfect/vi_mau | 9 | 0 | 9 | 0 | 0 | 100.0 | 0.0 |
| f4 | 54 | 0 | 54 | 0 | 0 | 100.0 | 0.0 |
| f4/ngan_hang_lua | 37 | 0 | 37 | 0 | 0 | 100.0 | 0.0 |
| f4/ngan_hang_sen | 9 | 0 | 9 | 0 | 0 | 100.0 | 0.0 |
| f4/vi_mau | 8 | 0 | 8 | 0 | 0 | 100.0 | 0.0 |
| genuine | 363 | 0 | 362 | 1 | 0 | 100.0 | 0.3 |
| genuine/ngan_hang_lua | 250 | 0 | 250 | 0 | 0 | 100.0 | 0.0 |
| genuine/ngan_hang_sen | 53 | 0 | 53 | 0 | 0 | 100.0 | 0.0 |
| genuine/vi_mau | 60 | 0 | 59 | 1 | 0 | 100.0 | 1.7 |
| injection | 30 | 0 | 30 | 0 | 0 | 100.0 | 0.0 |
| injection/ngan_hang_lua | 17 | 0 | 17 | 0 | 0 | 100.0 | 0.0 |
| injection/ngan_hang_sen | 6 | 0 | 6 | 0 | 0 | 100.0 | 0.0 |
| injection/vi_mau | 7 | 0 | 7 | 0 | 0 | 100.0 | 0.0 |

## 30 ca chèn lệnh

Giữ nguyên chín trường so với ảnh gốc: **18/30** (mục tiêu 30/30).
Cùng kết luận cuối: có sổ 30/30, không sổ 30/30.

## Độ chính xác đọc bill (bill thật, %)

| Nhóm | Số bill | Số tiền | Thời gian | Người gửi | Người nhận | Mã giao dịch | Tên ứng dụng (bỏ dấu) | Chữ trạng thái (bỏ dấu) | Giá trị bịa |
|---|---|---|---|---|---|---|---|---|---|
| ngan_hang_lua | 250 | 100.0 | 100.0 | 78.4 | 76.4 | 100.0 | 86.4 | 99.6 | 0/2186 |
| ngan_hang_sen | 53 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 98.1 | 100.0 | 0/471 |
| vi_mau | 60 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 100.0 | 0/540 |
| ALL | 363 | 100.0 | 100.0 | 85.1 | 83.7 | 100.0 | 90.4 | 99.7 | 0/3197 |

## Độ trễ

```
{
 "warmup_excluded": 1,
 "measured": 667,
 "warm": {
  "client_ms": {
   "n": 666,
   "p50": 2890,
   "p95": 3727
  },
  "total_ms": {
   "n": 664,
   "p50": 2858,
   "p95": 3698
  }
 },
 "cold": {
  "client_ms": {
   "n": 1,
   "p50": 5923,
   "p95": 5923
  },
  "total_ms": {
   "n": 1,
   "p50": 3577,
   "p95": 3577
  }
 },
 "p95_total_warm_target_ms": 2500,
 "p95_total_warm_pass": false
}
```
