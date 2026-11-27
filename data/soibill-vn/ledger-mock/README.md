# ledger-mock

Sổ giao dịch giả lập cho lớp đối soát (`ledger.json`, 1.152 bản ghi).

- GLOBAL_SEED: 42
- Ngày sinh dữ liệu: 2026-11-26 (YYYY-MM-DD, lấy từ `generated/manifest.json`, trường `created`)
- Nguồn: notebook 02 trên Kaggle. Mỗi bill Group_Genuine và Group_F4_Raised_Amount ở train, val, test (cộng bill demo thật và demo F4) có một bản ghi.
- F4: số tiền trong sổ là số tiền chưa nâng, khác số tiền hiện trên ảnh.
- Không có `txn_id` của bill Group_F3 nào trong sổ.
- Thương hiệu: chỉ `vi_mau` (Ví Mẫu), `ngan_hang_sen` (Ngân hàng Sen), `ngan_hang_lua` (Ngân hàng Lúa).
- Khóa mỗi bản ghi: seller_id, txn_id, amount_vnd, datetime, sender_name, receiver_account_last4 (đúng 4 chữ số), brand.

Kiểm tra: `.venv\Scripts\python scripts\build-ledger-mock.py --check` (so với `generated/labels.csv`, không ghi). `--write` mới ghi đè `ledger.json`.
