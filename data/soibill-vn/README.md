# soibill-vn

<!-- txn-id-patterns:begin -->
## Mẫu mã giao dịch (txn_id)

Ba thương hiệu giả lập, định dạng khớp `generated/brand_templates.json`:

| Thương hiệu | Mẫu | Ví dụ |
|---|---|---|
| Ví Mẫu (`vi_mau`) | `VM` + yyMMdd + 5 chữ số | `VM26113054476` |
| Ngân hàng Sen (`ngan_hang_sen`) | `FT` + yy + ngày trong năm (3 chữ số) + 6 chữ số | `FT26333123456` |
| Ngân hàng Lúa (`ngan_hang_lua`) | `NL` + yyMMdd + 2 chữ in hoa (không có I, O) + 4 chữ số | `NL261129KQ0417` |

Regex Ngân hàng Lúa: `^NL\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])[A-HJ-NP-Z]{2}\d{4}$`.

Sổ giả lập: `ledger-mock/ledger.json` (xem `ledger-mock/README.md`).
<!-- txn-id-patterns:end -->
