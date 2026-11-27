# Splits

Sinh từ `data/soibill-vn/generated/labels.csv` (cột `split`) và `subsets.json` của notebook 02. Không chỉnh tay.

| File | Nội dung |
|---|---|
| `train.txt`, `val.txt`, `test.txt` | id ảnh SoiBill-VN theo tập (917 / 195 / 668); ảnh demo không thuộc tập nào |
| `regression-set-20.json` | Regression_Set_20 (20 bill val, Ví Mẫu và Ngân hàng Sen), nhãn `gt` theo khóa bill-reader |
| `reader-eval-200.json` | Eval_Set_200 của bill-reader (200 bill test) |

Chia theo nhóm giao dịch; Ngân hàng Lúa chỉ ở test; injection và F2 chỉ ở test. Ngưỡng chỉ khóa trên val; test chạy một lần.

- GLOBAL_SEED: 42
- Download date: 2026-11-26
