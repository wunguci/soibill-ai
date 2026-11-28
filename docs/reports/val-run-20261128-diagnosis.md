# Chẩn đoán lần chạy val-nova2lite-20261128

Ngày viết: 2026-11-28. Đối tượng đọc: trưởng nhóm. Chỉ dùng 195 mã thuộc tập kiểm định (val); không đụng tập kiểm tra. Không sửa mã nguồn, ngưỡng, mẫu hay `data/metrics/*`.

Tên người che thành chữ đầu + `***` mỗi từ; số tài khoản và mã giao dịch chỉ giữ 4 số cuối. Không có bản dump OCR đầy đủ.

Cách tái lập: các script `.scratch/diag_load.py`, `diag_a.py`, `diag_a2.py`, `diag_a3.py`, `diag_bc.py`, `diag_c4.py`, `diag_de.py`, `diag_e2.py`, `diag_f.py` (chạy với `PYTHONPATH=src;.scratch`, biến `OUT` là file ghi kết quả). Các script gọi thẳng `calibration.load_validation_genuine`, `matcher.decide_status`, `rules.evaluate`, `metrics.is_fabricated`, `roles._field_label_role`, không viết lại logic.

## Tóm tắt, xếp theo ảnh hưởng đến ba kết luận

| # | Phát hiện | Số liệu | Phân loại | Ảnh hưởng |
|---|---|---|---|---|
| 1 | Reader đảo người gửi và người nhận | 47 bill gán tên người nhận vào `sender_name`; 27 / 112 bill thật bị sổ báo `mismatch` | Reader bug (prompt + `roles.py`) | Báo nhầm bill thật sang nhánh nghi ngờ (TAMPERED_SUSPECTED). Lớn nhất |
| 2 | `footer_odd_lines` sai trên bill thật | 24 / 112 (21,4%) | Rule or template bug | Cộng điểm nghi ngờ cho bill thật |
| 3 | `brand_known` sai trên bill thật | 12 / 112 (10,7%), cả 12 là Ví Mẫu | Reader bug (verifier quá chặt với `app_name`) | Mất nhận diện thương hiệu, kéo theo các luật cần mẫu |
| 4 | `Fabricated_Value_Rate` 11,66% | 195 trường `txn_id`, mỗi bill một trường; sau khi sửa phép so, 0 / 1.672 | Metric or evaluation bug | Không đổi kết luận nào, nhưng run bị ghi FAILED nhầm |
| 5 | `status_text` 0,0% và `app_name` 48,7% | Ví Mẫu 0 / 100 ở cả hai trường; Ngân hàng Sen `app_name` 95 / 95, `status_text` 0 / 95 | Metric bug cộng giới hạn thật của OCR | Chỉ ảnh hưởng báo cáo, trừ phần UNREADABLE (mục 3) |
| 6 | `prompts_sha256` khác nhau | `a181bc…` (LF) và `faf53a…` (CRLF), cùng nội dung | Evaluation bug (kiểm tra bằng byte thô) | Cảnh báo "prompt đã đổi" giả khi chạy hồi quy |
| 7 | Cold start Lambda hết hạn init 10 giây | `Init Duration: 10000.13 ms`, `Status: timeout` | Hạ tầng / cách khởi tạo | Lần gọi đầu 23,7 giây; có thể vượt hạn 15 giây |

Ngân hàng Lúa: không có bill nào trong train hay val (nhãn `labels.csv` chỉ có Lúa ở tập test, 454 bill). Vì vậy lần chạy này không đo được Lúa, và vùng (zones) của Lúa chưa dựng lại không có cách nào kiểm trên val. Chỉ biết được khi chạy tập kiểm tra một lần. Giá trị hiện có của tập val: Ví Mẫu 100 bill, Ngân hàng Sen 95 bill (bill thật: 60 và 52).

## 1. Đảo người gửi / người nhận (câu c, d)

### Số liệu

`sender_name` đúng 129 / 195 (66,2%); `receiver_name` đúng 130 / 195 (66,7%).

Tách theo kết quả (tính trên 195 bill):

| Kết quả | sender_name | receiver_name |
|---|---|---|
| Đúng | 129 (Sen 39, Mẫu 90) | 130 (Sen 39, Mẫu 91) |
| READ nhưng là tên của người kia (đảo) | 47 (Sen 39, Mẫu 8) | 34 (Sen 34, Mẫu 0) |
| READ giá trị khác | 1 | 0 |
| UNREADABLE | 18 | 31 |

Ghép theo cặp, Ngân hàng Sen (95 bill): cả hai đúng 39; sender trống và receiver mang tên người gửi 17; sender mang tên người nhận và receiver trống 22; hai trường đảo chéo 17. Ví Mẫu (100 bill): cả hai đúng 90; sender mang tên người nhận và receiver trống 8; còn lại 2 bill lẻ.

Tên có dấu chồng không phải nguyên nhân: cả 195 tên trong nhãn đều là chữ in hoa không dấu, nên số tên có dấu chồng là 0.

Ví dụ (đã che): 
- `vn_00146` (Ví Mẫu): nhãn gửi `H*** X*** P***`, nhận `T*** H*** T*** T***`. Reader trả `sender_name = T*** H*** T*** T***`, `receiver_name` UNREADABLE.
- `vn_00147` (Ví Mẫu): nhãn gửi `D*** H*** T***`; reader trả tên người nhận `T*** H*** T*** T***` ở `sender_name`.
- `vn_00220` (Ví Mẫu): nhãn gửi `V*** G*** B***`; reader trả `M*** P*** A*** N***` (tên người nhận) ở `sender_name`.
- `vn_00418` (Ngân hàng Sen): nhãn nhận `M*** P*** M***`; reader trả tên người gửi `D*** T*** T***` ở `receiver_name`, `sender_name` UNREADABLE.
- `vn_00419`, `vn_00443` (Sen): cùng kiểu, `receiver_name` mang tên người gửi.

Sổ (câu d): trên 112 bill thật, 112 bill có khớp chính xác theo `txn_id`; 85 `match`, 27 `mismatch` với `reason = NONE`; không có `not_found`, `ambiguous` hay `no_ledger`. Trường lệch duy nhất là `sender_name`, ở cả 27 bill (Sen 21, Mẫu 6). Ở cả 27 bill, `sender_name` do reader đọc đúng bằng tên người nhận trong nhãn. Số tiền, thời gian (lệch trong 300 giây ở cả 112 bill) và 4 số cuối tài khoản không lệch ở bill nào. Nếu sửa được tên thì tỉ lệ báo nhầm của sổ trong dữ liệu này là 0 / 112, vì không còn trường nào khác lệch.

Hệ quả cho hiệu chỉnh: hai số âm "Time_Tolerance 24,1%" và "Fuzzy_Window 24,1%" trong `.scratch/calibration.txt` không đến từ hai tham số đó. Không giá trị nào trong lưới sửa được, vì lỗi nằm ở tên. Không nên áp dụng các giá trị trong bản tóm tắt đó; chạy lại hiệu chỉnh sau khi sửa mục này.

### Nguyên nhân

Có hai nguyên nhân chồng nhau.

1. Mô hình gán theo thứ tự xuất hiện, không theo nhãn. Trong cả 194 bill val có đủ hai tên, tên người nhận luôn đứng trước tên người gửi, trong khi ví dụ trong `aws/bedrock/prompts.yaml` đặt `sender_name` (dòng 4) trước `receiver_name` (dòng 5) và prompt không nói gì về nhãn. Kết quả cuối sai ở 56 / 95 bill Ngân hàng Sen (chỉ 39 đúng) và 10 / 100 bill Ví Mẫu.
2. `roles.py` không nhận ra nhãn vì OCR đánh rơi chữ. Nhãn phải khớp đúng tập `_RECEIVER_LABELS` / `_SENDER_LABELS` sau khi bỏ dấu, mà OCR trả "Nguòi nhn", "Nguòi chuyn", "Tên nguòi thu". Tỉ lệ nhãn của đúng dòng tên được nhận ra: Ví Mẫu người nhận 81 / 100, người gửi 99 / 100; Sen người nhận 47 / 95, người gửi 41 / 95. Khi nhãn của một bên nhận ra và của bên kia không, `check_roles` chỉ bỏ trường kia thành UNREADABLE chứ không đổi chỗ; trường còn lại vẫn sai. Đó là lý do có các cặp "một trường trống, một trường mang tên người kia" (47 bill).

Dữ liệu đã lưu chỉ có kết quả sau `check_roles`, nên không tách được bao nhiêu bill là lỗi thuần của mô hình và bao nhiêu là do `roles.py` bỏ trường. Con số chắc chắn là nguyên nhân gốc (thứ tự và nhãn bị rơi chữ); không có số "sửa xong đạt x%" đáng tin trước khi chạy lại.

Thử nghiệm ngoại tuyến (chỉ để định hướng, trên dữ liệu đã qua `check_roles`): nhận nhãn theo bộ khung phụ âm (bỏ nguyên âm và dấu: "nguoi nhn" và "nguoi nhan" cùng thành `ngnhn`) làm nhận ra thêm nhãn người nhận 6 bill Sen và 19 bill Ví Mẫu, và toàn bộ nhãn người gửi (54 bill Sen). Còn 42 bill Sen có nhãn người nhận bị cắt ("Tên nguòi thu") chưa khớp, cần khớp tiền tố.

### Phân loại

Reader bug: prompt (thứ tự ví dụ, thiếu quy tắc nhãn) và bảng nhãn của `roles.py` quá chặt. Không phải lỗi metric: nhãn đúng, đo đúng.

### Đề xuất sửa nhỏ nhất

1. `aws/bedrock/prompts.yaml`: thêm một quy tắc "người gửi là tên dưới nhãn Người chuyển, Từ; người nhận là tên dưới nhãn Người nhận, Tên người thụ hưởng, Đến; thứ tự hai dòng khác nhau giữa các ứng dụng" và đặt ví dụ `receiver_name` trước `sender_name`. Đổi prompt làm đổi `prompts_sha256`, nên phải sinh lại tham chiếu hồi quy.
2. `src/soibill/bill_reader/roles.py`: so nhãn theo khung phụ âm cộng khớp tiền tố (nhãn đã bỏ nguyên âm là tiền tố của một nhãn chuẩn, tối thiểu 3 ký tự), và khi một bên bị gắn sai vai mà bên kia UNREADABLE thì chuyển giá trị sang đúng vai thay vì bỏ. Mỗi giá trị vẫn lấy từ một dòng OCR đã kiểm, nên không vi phạm quy tắc "không bịa".
3. Để lần sau tách được lỗi mô hình và lỗi `roles`, lưu thêm đầu ra thô của bước trích xuất trong bản ghi chạy (chỉ bản ghi val, đã che).
4. Chạy lại 195 bill val (không đổi ngưỡng), rồi hiệu chỉnh lại sổ.

## 2. `footer_odd_lines` 21,4% trên bill thật (câu e)

### Số liệu

24 / 112 bill thật vi phạm: 12 Ví Mẫu và 12 Ngân hàng Sen. Mọi dòng bị coi là lạ nằm ở vùng chân trang (`center_y >= footer_top`) nhưng không khớp mẫu câu chân trang. Phân loại các dòng:

| Nhóm dòng lạ | Số dòng | Số bill |
|---|---|---|
| Hai nút "Chia sẻ" / "Lưu ảnh" nằm dưới `footer_top` (Ví Mẫu) | 24 | 12 |
| Câu chân trang bị OCR rơi chữ (Ví Mẫu) | 20 | 10 |
| Câu chân trang bị OCR cắt làm hai dòng, dòng đuôi chỉ là `Sen` (Sen) | 12 | 12 |
| Câu chân trang Sen bị rơi chữ | 6 | 6 |

Ví dụ (văn bản dòng là chữ cố định của mẫu, không phải dữ liệu cá nhân):
- `vn_00040` (Ví Mẫu): dòng lạ 19, 20, 21, 22 (hai câu chân trang và hai nút). Các văn bản dòng lạ gặp trên bill Ví Mẫu gồm `Giao dich d duçc Ví Mu x lý`, `Mąi thc mc vui lòng liên h trong úng dung Ví Mu`, `Chia sè`, `Luru ånh`.
- `vn_00053` (dòng lạ 19, 20), `vn_00054` (22, 23), `vn_00152` và `vn_00156` (19 đến 22): Ví Mẫu, cùng các nhóm trên.
- Sen: dòng lạ là `Sen` đứng riêng, ngay sau dòng `Cm on quý khách d sù dung dich vu cúa Ngân hàng`.

Nút "Chia sẻ"/"Lưu ảnh" nằm ở độ cao tương đối: iphone_375x667 khoảng 0,88; android_360x800 khoảng 0,73 đến 0,74; các thiết bị khác 0,64 đến 0,70. `footer_top` của Ví Mẫu là 0,7318. Nên nút chỉ lọt vào vùng chân trang ở hai loại máy trên, tương ứng 12 bill.

### Nguyên nhân

Mẫu `footer_line_patterns` là biểu thức chính quy khớp câu đúng chữ (sau bỏ dấu), nhưng OCR PP-OCRv5 latin làm rơi hoặc đổi chữ có dấu chồng ("Mẫu" thành "Mu", "được" thành "duçc"). Ngoài ra `footer_top` là một phân số cố định của chiều cao, trong khi vị trí nút phụ thuộc kiểu máy, và mẫu không có mẫu cho nút. Với Sen, OCR tách câu thành hai dòng nên dòng đuôi không bao giờ khớp mẫu câu.

### Phân loại

Rule or template bug. Dữ liệu sinh để dựng mẫu không có nhiễu OCR thật. Không phải giới hạn của OCR mà luật cần chịu.

### Đề xuất sửa nhỏ nhất

Trong `rules._find_odd_lines`: (a) khớp mờ như `_status_fuzzy_match` (đã có trong tệp, ngưỡng 0,90 cho `status_text`) cho dòng chân trang, so sau bỏ dấu và hạ chữ thường, với ngưỡng chọn trên val; (b) thêm hai mẫu nút `Chia sẻ`, `Lưu ảnh` vào danh sách mẫu chân trang của Ví Mẫu (và cho Sen nếu có); (c) với Sen, cho phép dòng đuôi ngắn nối tiếp một dòng chân trang đã khớp (ghép hai dòng liền nhau theo thứ tự rồi mới khớp). Không đổi `footer_top`. Chọn ngưỡng khớp mờ trên val, rồi khóa trước khi chạy tập kiểm tra. Cần sinh lại mẫu bằng `scripts/build-brand-templates.py` nếu thêm mẫu nút vào tệp YAML.

## 3. `brand_known` 10,7% và độ chính xác `app_name` 48,7% (câu b, e)

### Số liệu

`app_name`, độ chính xác chính xác (so từng ký tự với nhãn):

| Thương hiệu | Bill | Đọc đúng | READ | UNREADABLE |
|---|---|---|---|---|
| Ví Mẫu | 100 | 0 | 78 | 22 |
| Ngân hàng Sen | 95 | 95 | 95 | 0 |

48,7% = 95 / 195. Khi bỏ dấu và hạ chữ thường rồi so, 173 / 195 (88,7%) bằng nhãn: Ví Mẫu 78, Sen 95.

Ví Mẫu: nhãn `Ví Mẫu`, reader trả `Ví Mãu` (chuỗi OCR, mất dấu mũ chồng) ở 78 bill; ở 22 bill trả UNREADABLE. Với `brand_known` trên bill thật: 12 / 60 bill Ví Mẫu `app_name` UNREADABLE, nên `detect_brand` trả UNKNOWN, luật `brand_known` rớt. Cả 12 bill đều có đúng một dòng OCR ở vùng neo tên ứng dụng, và dòng đó là `Ví Mu` (OCR đánh rơi `ẫ`). Giá trị mô hình đưa ra không phải chuỗi con của `Ví Mu` nên bước kiểm bỏ nó. Nhiều khả năng mô hình đã viết `Ví Mẫu` theo ảnh; bản đã lưu không chứa đầu ra thô nên đây là suy luận, chưa được xác nhận. Ví dụ: `vn_00051`, `vn_00091`, `vn_00148`, `vn_00166`, `vn_00184`.

### Nguyên nhân

Phần "bằng chữ" chỉ đo xem OCR còn giữ dấu hay không: reader lấy chữ từ dòng OCR theo thiết kế (quy tắc chỉ nhận giá trị là chuỗi con của dòng nguồn), nên không thể bằng nhãn có dấu khi OCR đã làm rơi dấu. Phần UNREADABLE là lỗi của verifier: mô hình đúng, OCR sai, và verifier loại giá trị đúng. Với `app_name` và `status_text` (chữ cố định theo thương hiệu) chuỗi con chặt quá mức.

### Phân loại

- 48,7% và 0,0%: metric bug (so bằng ký tự với nhãn có dấu trong khi reader chỉ chép OCR) cộng một giới hạn thật của OCR, báo như kết quả âm.
- 22 bill UNREADABLE và 12 lỗi `brand_known`: reader bug (verifier chặt với trường chữ cố định).

### Đề xuất sửa nhỏ nhất

1. Metric: báo thêm một cột "độ chính xác không dấu" (bỏ dấu, hạ chữ thường, độ tương đồng tối thiểu cố định) cho `app_name` và `status_text`, giữ nguyên cột chính xác. Trên val: `app_name` 88,7%; `status_text` 95,9% (độ tương đồng từ 0,80 đến 0,90 đều cho cùng kết quả, 187 / 195).
2. Verifier: với `app_name` và `status_text`, chấp nhận giá trị của mô hình khi độ tương đồng không dấu của nó với dòng nguồn từ 0,85 (ví dụ `VI MU` và `VI MAU` là 0,91). Ngưỡng chọn trên val. Thêm vào tập trường này không đụng đến số tiền, mã, tên, giờ.
3. Hoặc nhỏ hơn, chỉ ở `rules.detect_brand`: nếu `app_name` UNREADABLE thì xét dòng OCR ở vùng neo `app_name` và so mờ với tên thương hiệu.

## 4. `status_text` 0,0% (câu b)

### Số liệu

Cả hai thương hiệu 0 / 195 khi so từng ký tự.

| Thương hiệu | Nhãn | Reader trả (số bill) |
|---|---|---|
| Ngân hàng Sen (95) | `Giao dịch thành công` | `Giao dich thành công` (95): mất dấu chấm dưới |
| Ví Mẫu (100) | `Chuyển tiền thành công` | `Chuyên tin thành công` (40), `Chuyën tin thành công` (15), `Chuyên tiên thành công` (11), `Chuyên tiën thành công` (9), `Chuyn tin thành công` (8), `Chuyn tiën thành công` (6), `Chuyën tiën thành công` (2), UNREADABLE (8), còn lại 1 |

Tám bill UNREADABLE của Ví Mẫu: dòng OCR tốt nhất có độ tương đồng không dấu với nhãn 0,95 đến 0,98 nhưng không phải chuỗi con của giá trị mô hình.

Không dấu: 117 / 195 (60,0%) bằng nhãn (Sen 95, Ví Mẫu 22). Với độ tương đồng không dấu từ 0,90: 187 / 195 (95,9%).

### Nguyên nhân và phân loại

Trùng với mục 3: reader chép OCR theo thiết kế, OCR không đọc được `ể`, `ề` (dấu chồng) nên không bao giờ bằng nhãn. Đây là giới hạn thật của OCR cộng metric quá nghiêm. Luật tính nhất quán `status_text` đã dùng so mờ nên không bị ảnh hưởng.

### Đề xuất

Như mục 3, bước 1. Ghi kết quả "0,0% ký tự chính xác, 95,9% không dấu" vào báo cáo như một kết quả âm có giải thích. Không đổi ngưỡng trên tập kiểm tra.

## 5. `Fabricated_Value_Rate` 11,66% (câu a)

### Số liệu

195 vi phạm trên 1.672 trường READ. Cả 195 đều là `txn_id`, đúng một trường mỗi bill, ở tất cả 195 bill. Tám khóa khác: 0 vi phạm trên 1.477 trường READ.

Ví dụ (mã che còn 4 số cuối):

| Bill | Thương hiệu | Dòng OCR đã lưu | Giá trị reader (che) |
|---|---|---|---|
| `vn_00017` | Ví Mẫu | `VM*******9258` | `VM*******9258` |
| `vn_00018` | Ví Mẫu | `VM*******0275` | `VM*******0275` |
| `vn_00032` | Ví Mẫu | `VM*******1369` | `VM*******1369` |
| `vn_00040` | Ví Mẫu | `VM*******4312` | `VM*******4312` |
| `vn_00418` | Sen | `FT*******0910` | `FT*******0910` |

Giá trị reader đầy đủ bằng nhãn ở 195 / 195 bill (độ chính xác `txn_id` 100%).

### Nguyên nhân

Lỗi của phép đo, không phải mô hình bịa. Reader kiểm giá trị trên văn bản OCR đầy đủ ở Lambda, rồi `handler_reader._safe_lines` che mọi dãy 8 chữ số trở lên (giữ 4 số cuối) trong `ocr_lines` trước khi trả về (yêu cầu 8.7). `metrics.is_fabricated` chạy lại phép kiểm trên các dòng đã che, nên mã đầy đủ không còn là chuỗi con của dòng. Thử lại với giá trị che cùng cách (chỉ cho các trường chuỗi): 0 vi phạm trên 1.672. Đây cũng là lý do `verify_all` chạy lại ở máy cục bộ trên bản đã lưu cho `txn_id` UNREADABLE ở 195 / 195.

### Phân loại

Metric or evaluation bug. Mã nguồn reader không đổi.

### Đề xuất sửa nhỏ nhất

Trong `metrics.is_fabricated`: với trường kiểu chuỗi (`STRING_COMPARE_KEYS`), che giá trị bằng đúng hàm `_mask_long_digits` của handler (dùng chung một hàm đặt ở `soibill.utils`, hoặc chép regex `\d{8,}` kèm chú thích) trước khi gọi `_check_value`. Không che `amount_vnd`: che nhầm làm sai 19 bill (số tiền từ 8 chữ số). Thêm một test với dòng đã che. Sau sửa, tỉ lệ này là 0,00% và `run_failed` thành false cho lần chạy này.

## 6. `prompts_sha256` khác nhau (câu f)

### Số liệu

| Nguồn | SHA-256 | Cách xuống dòng |
|---|---|---|
| `run.json` của lần chạy AWS | `a181bc395952…` | LF |
| Tham chiếu hồi quy cục bộ `data/metrics/bill-reader-regression-reference.json` | `faf53ab0ffd5…` | CRLF |
| `aws/bedrock/prompts.yaml` trong HEAD và chỉ mục Git | `a181bc395952…` | LF (0 CRLF) |
| Tệp trong thư mục làm việc Windows | `faf53ab0ffd5…` | CRLF (47 / 47 dòng) |

Chuyển tệp làm việc về LF cho đúng `a181bc…`; chuyển bản LF sang CRLF cho đúng `faf53a…`.

### Nguyên nhân

Cùng một nội dung. Máy Windows có `core.autocrlf=true` và không có `.gitattributes`, nên khi checkout tệp thành CRLF. `regression.prompts_sha256` băm byte thô (`read_bytes()`), nên khác nhau theo môi trường. Image Lambda được dựng trên CloudShell (LF), vì thế `a181bc…` là giá trị đúng cho bản triển khai.

### Phân loại

Evaluation bug (cách băm).

### Đề xuất sửa nhỏ nhất

`regression.prompts_sha256` đổi `\r\n` thành `\n` trước khi băm; thêm `.gitattributes` với `aws/bedrock/prompts.yaml text eol=lf`. Sau đó sinh lại tham chiếu (tệp trong `data/metrics`, để người phụ trách làm), vì giá trị cũ `faf53a…` không còn dùng.

## 7. Quan sát AWS: khởi tạo hết hạn 10 giây

Nhật ký smoke test: `INIT_REPORT Init Duration: 10000.13 ms Phase: init Status: timeout`; lần gọi đầu mất 12,6 giây bên trong và 23,7 giây phía khách.

### Chuyện gì chạy lúc import

`aws/lambda/handler_reader.py` gọi `_warm_ocr()` ngay ở cấp module, nên mọi việc dưới đây nằm trong pha init:

1. import `soibill.bill_reader` (extractor, ocr, verifier, models). `boto3` và `yaml` nạp lười, nhẹ.
2. `ocr.warm_up()` import numpy, Pillow, `rapidocr` (kéo theo onnxruntime, OpenCV và các thư viện đi kèm), dựng `RapidOCR` (nạp mô hình phát hiện `ch_PP-OCRv5_det_mobile`), vẽ một ảnh có chữ rồi chạy một lần suy luận để buộc nạp thêm mô hình nhận dạng `latin_PP-OCRv5_rec_mobile`, vì RapidOCR chỉ nạp mô hình này khi phát hiện được dòng chữ.

Image dùng chung 3,008 MB và chạy từ ECR; lần đầu đọc từng tệp lớn của thư viện từ image rất chậm. Pha init bị cắt ở 10 giây với mốc cố định. Theo [tài liệu AWS](https://aws.amazon.com/fr/blogs/compute/aws-lambda-standardizes-billing-for-init-phase/), pha init có tối đa 10 giây; khi hết hạn, Lambda khởi tạo lại ở lần gọi đầu với toàn bộ hạn của hàm, và mốc 10 giây không áp dụng cho đồng thời được cấp trước (provisioned concurrency) ([nguồn](https://www.kindatechnical.com/aws-certification-associate-developer/lambda-execution-environment-cold-starts-and-snapstart.html)). Đúng với quan sát: 10 giây init bị bỏ, rồi 12,6 giây bên trong lần gọi làm lại phần khởi tạo. Hạn hàm là 15 giây, nên lần gọi lạnh chỉ còn dư khoảng 2,4 giây; một lần OCR chậm hơn một chút là hết hạn.

Chưa có số đo từng bước (import, dựng engine, suy luận đầu). Nhật ký chỉ ghi `startup_ms` trong lần gọi sau khi init xong, nên không thấy được khi init timeout.

### Đề xuất sửa nhỏ nhất (không làm trong task này)

1. Đo trước: ghi thời gian ba bước (`import rapidocr`, `RapidOCR(...)`, suy luận đầu) trong `_warm_ocr` vào nhật ký, ép một lần cold start (đổi một biến môi trường của hàm) và đọc `/aws/lambda/soibill-reader`.
2. Nếu import cộng dựng engine dưới khoảng 7 giây: giữ nạp mô hình trong init, nhưng chuyển lần suy luận đầu (`warm_up`) sang một luồng nền khởi động ở cuối `_warm_ocr` (đã có khóa trong `get_model`, nên yêu cầu đầu tiên đợi đúng một lần nạp). Init xong dưới 10 giây, lần gọi đầu chỉ trả phần còn lại.
3. Nếu chỉ import và dựng engine đã quá 10 giây (đọc lười từ image): phần này không rút ngắn được bằng mã; dùng một provisioned concurrency cho buổi demo (ước tính khoảng 0,04 USD mỗi giờ ở 3.008 MB theo giá công bố 0,0000041667 USD mỗi GB-giây, cần kiểm lại theo bảng giá hiện hành) và tắt sau demo để giữ ngân sách dưới 20 USD. Đây chỉ là ước tính của tôi, chưa kiểm.
4. Nhắc nhóm: lần chạy val chỉ có 1 bản ghi cold (`n_cold = 1`, `client_ms = 8103` cho `vn_00017`); số p95 trong báo cáo đã loại lần đầu.

## Thứ tự làm việc đề xuất

1. Sửa phép đo (mục 5, mục 6, cột không dấu ở mục 3): rẻ, không cần chạy lại AWS, đưa `Fabricated_Value_Rate` về 0,00% và hồi quy về đúng.
2. Sửa prompt và `roles.py` (mục 1), sửa verifier cho `app_name`/`status_text` (mục 3), rồi chạy lại 195 bill val một lần.
3. Sửa luật chân trang (mục 2) và chạy lại hiệu chỉnh sổ và nhất quán trên bản đọc mới.
4. Sửa cold start (mục 7) trước buổi demo.

Chạy tập kiểm tra chỉ sau khi ba bước đầu xong và các ngưỡng đã khóa trên val.
