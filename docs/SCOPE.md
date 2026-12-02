# Phạm vi của SoiBill

Tài liệu cho người đọc bên ngoài (ban giám khảo). Nó nói SoiBill làm được gì hôm nay, phần nào chỉ dừng ở nghiên cứu, và phần nào nằm ngoài phạm vi. Lý do của từng quyết định nằm trong `docs/DECISIONS.md`.

SoiBill trả lời câu hỏi của người bán: "tiền trong bill chuyển khoản này đã vào sổ của tôi chưa?". Kết quả là một trong ba kết luận: Đã nhận tiền, Chưa thấy tiền (đừng giao hàng), hoặc Ảnh có dấu hiệu sửa. Mọi dữ liệu trong bản demo là dữ liệu giả lập, với các thương hiệu giả Ví Mẫu, Ngân hàng Sen và Ngân hàng Lúa.

Trạng thái được ghi theo hai mức:
- **Chạy trên AWS**: đã deploy lên tài khoản AWS của cuộc thi và đã chạy smoke test.
- **Đã viết và kiểm thử, chưa chạy trên AWS**: có mã và test tự động chạy được trên máy, nhưng chưa deploy hoặc chưa smoke test.

## 1. Đã triển khai

| Khả năng | Người dùng thấy gì | Trạng thái |
|---|---|---|
| Đọc bill có kiểm chứng | OCR (PP-OCRv5 qua RapidOCR) cộng Amazon Nova 2 Lite đọc 9 trường của bill. Từng giá trị Nova trả về được đối chiếu lại với chữ OCR thật trên ảnh; trường nào không khớp thì ghi "chưa đọc được", không bịa. Lời lẽ hay lệnh viết trong ảnh không ảnh hưởng tới kết luận: kết luận chỉ dựa trên giá trị các trường đã được đối chiếu lại với chữ OCR (luật cứng 3). | **Chạy trên AWS.** Đo trên 195 bill của tập kiểm định (ngày 28/11, Nova 2 Lite, mọi bill đọc xong không lỗi): 0 giá trị bịa trên 1.751 trường đọc được; số tiền, thời gian, 4 số cuối tài khoản và mã giao dịch đúng 100%; tên người gửi 99,5%, tên người nhận 100%; tên ứng dụng 99,5% và chữ trạng thái 100% khi bỏ dấu (khớp chính xác có dấu chỉ 48,2% và 0%, vì OCR làm rơi dấu tiếng Việt). Lần chạy đầu ngày 28/11 cho tên người gửi và người nhận đúng chỉ 66%; bản sửa prompt, kiểm tra vai theo nhãn và đối chiếu gần đúng cho hai trường tên ứng dụng và chữ trạng thái đã đưa lên 99,5% và 100%. Độ trễ không đạt mục tiêu: p95 của một lần đọc khi đã ấm là 4,3 giây so với mục tiêu 2,5 giây; khởi động nguội 1,8 đến 4 giây khởi tạo, bill đầu tiên đọc xong trong khoảng 4,3 giây (hai lần đo). |
| Đối soát sổ giao dịch | Tra mã giao dịch trong sổ của người bán; nếu không đọc được mã thì tìm theo số tiền, thời gian và người gửi. So từng trường: khớp, lệch, hay chưa so. | **Chạy trên AWS** (sổ giả lập nạp vào DynamoDB). Trên 112 bill thật của tập kiểm định dùng đầu ra thật của reader: 112/112 khớp mã giao dịch, báo nhầm 0/112 với dung sai 300 giây và cửa sổ 1.800 giây (đã khóa ngày 28/11). Smoke test trên AWS: bill mẫu 1 `match`, bill mẫu 2 `not_found`, bill mẫu 3 `mismatch` ở số tiền. |
| Kiểm tra nhất quán mẫu bill | 11 luật theo mẫu của từng thương hiệu giả lập: định dạng mã giao dịch, ngày trong mã khớp ngày trên bill, chữ trạng thái, định dạng số tiền, khoảng cách bố cục so với mẫu, dòng lạ ở chân bill… | **Chạy trên AWS.** Ngưỡng bố cục khóa ở 0,1039 trên tập kiểm định. Sau khi sửa luật dòng lạ ở chân bill (so gần đúng, thêm nút "Chia sẻ" và "Lưu ảnh"), không bill thật nào của tập kiểm định bị báo nhầm ở luật này (24 trên 111 trước đó). Luật này không phân biệt được bill giả: trên 82 bill giả của tập kiểm định nó báo 1 bill, vì các bill giả đó không chèn chữ vào chân bill. Smoke test trên AWS: `datetime_plausible` báo ở cả ba bill mẫu, đúng thiết kế vì ngày trên bill là 29/11. |
| Bảng quyết định và luật cứng | Kết luận do mã Python quyết định, không do mô hình ngôn ngữ. Ba luật cứng chạy sau cùng: (1) có sổ mà không có giao dịch khớp thì không bao giờ ra "Đã nhận tiền"; (2) mã giao dịch khớp nhưng số tiền lệch thì ít nhất là "Ảnh có dấu hiệu sửa"; (3) mô hình ngôn ngữ chỉ trích xuất. "Đã nhận tiền" cần khớp sổ chặt: khớp cả mã giao dịch và số tiền, hoặc (khi bill không có mã) khớp số tiền, thời gian, người gửi với đúng một giao dịch. Mỗi kết luận có một câu giải thích và một câu "việc nên làm" cố định, trung tính. | Đã viết và kiểm thử, chưa chạy trên AWS. Luật cứng có property test 10.000 mẫu. Điểm rủi ro ở chế độ hiện tại (rules-only) là điểm dựa trên luật, không phải xác suất; ngưỡng Cao và Vừa được khóa trên tập kiểm định ngày 30/11 (báo nhầm 1/112 bill thật ở mức Cao, 5/112 ở mức Vừa), nên chỉ hiện dạng Cao, Vừa, Thấp kèm chữ "ước lượng". |
| Điều phối và API | `POST /uploads`, `POST /check`, `GET /check/{id}`, `DELETE /check/{id}`, `POST /check/{id}/forensics` (pháp y theo yêu cầu, 01/12). Gọi đọc bill, rồi đối soát sổ và kiểm tra mẫu song song, rồi ra kết luận và lưu 7 ngày. Mỗi lớp có thời gian riêng trong kết quả; một lượt soi giữ dưới 25 giây (không hứa mục tiêu 5 giây). Ba bill mẫu được lưu kết quả sau lần chạy đầu. Cờ cảnh báo khi một mã giao dịch đã khớp sổ ở lượt soi trước. | Đã viết và kiểm thử với AWS giả lập; template SAM qua cfn-lint; chưa chạy trên AWS. |
| Giao diện người bán | Tải ảnh, kéo thả hoặc dán; tám bill mẫu bấm thử (mỗi bill một trường hợp, xem `docs/DEMO_SCRIPT.md`); màn chờ với các bước thật; màn kết quả có kết luận, một lý do, việc nên làm, số tiền kèm cách đọc bằng chữ, và nút xóa ảnh. Không dùng tên, logo, màu hay bố cục của ví hay ngân hàng nào. | Đã viết, kiểm thử (58 test logic, build) và xem bằng ảnh chụp màn hình trên máy; chưa chạy với API thật bằng trình duyệt. Bám bản giao diện tham khảo ở màn tải ảnh và màn kết quả (docs/DESIGN.md, 30/11). Có "Soi gần đây" lưu trên thiết bị. Không có thanh điều hướng, bản đồ nhiệt, bảng chuyên viên. Chạy tại https://soibill-ai.pages.dev (Cloudflare Pages, ngoài AWS, docs/DEPLOY.md mục 6e); CORS của API và bucket ảnh đã mở cho địa chỉ này và được kiểm tra bằng yêu cầu OPTIONS ngày 30/11. |
| Hạn mức | Hai nhóm lượt soi tách riêng (công khai và giám khảo, có mã riêng). Mỗi nhóm có trần mỗi phiên mỗi ngày, trần cả nhóm mỗi ngày và trần trọn đời; số URL tải lên mỗi ngày cũng có trần. Hết lượt thì trả thông báo tiếng Việt và không gọi mô hình. API có giới hạn tốc độ. | Đã viết và kiểm thử, chưa chạy trên AWS. |

## 2. Pháp y ảnh: nghiên cứu, và chạy theo yêu cầu (cập nhật 01/12)

Mô hình pháp y ảnh được huấn luyện và đo trên Kaggle (notebook 01 đến 06d trong `notebooks/`).

**Trong `POST /check`, pháp y vẫn không chạy.** Kết quả trả về có `forensics.status` = `SKIPPED_NOT_DEPLOYED` và giao diện ghi "Chưa kiểm tra ảnh". Kết luận chỉ dựa trên sổ, nội dung bill và kiểm tra mẫu; đây là cấu hình đã đo trên tập test.

**Từ 01/12, người dùng có thể chạy pháp y theo yêu cầu** bằng nút "Kiểm tra ảnh sâu" (route `POST /check/{id}/forensics`). Hàm điều phối chia khoảng 10 tile cho 5 lần gọi hàm `soibill-forensics` chạy song song, gộp, tính điểm ảnh và so với ngưỡng đã khóa 0,9873. Chỉ khi vượt ngưỡng mới có bản đồ nhiệt tô đỏ lên ảnh (đã thử trên AWS ngày 01/12 với một bill val bị sửa số tiền: vùng đỏ nằm đúng ô số tiền). **Kết quả này không đổi kết luận**: ngưỡng của bộ hợp nhất được khóa khi chưa có pháp y, và chưa hiệu chỉnh lại với nó (`docs/DECISIONS.md`, 01/12). Giao diện không in điểm, chỉ nói "vượt" hay "chưa vượt" ngưỡng, và nói rõ "không phải căn cứ để yên tâm" khi chưa vượt.

Bảy trong tám bill mẫu hiển thị kết quả pháp y **tính sẵn** (bill thứ năm chạy thật mỗi lần) bằng cùng mô hình (`scripts/precompute-demo-forensics.py`, `frontend/public/demo/forensics.json`), vì kết quả bill mẫu lấy từ bộ nhớ đệm và ảnh mẫu không được giữ lại. Sáu trong bảy chưa vượt ngưỡng, kể cả bill mẫu 3 có số tiền bị sửa; chỉ bill Ngân hàng Sen có số tiền lệch sổ vượt ngưỡng (kèm bản đồ nhiệt tính sẵn).

**Mô hình không tách được bill thật khỏi bill sửa trên các bill mẫu**: điểm của bill mẫu 1 (bill thật) cao hơn bill mẫu 3 (số tiền bị sửa), và cả hai có vùng nóng ở ô số tiền. Phù hợp với số val bên dưới (bắt 54% bill sửa trên SoiBill-VN) và là lý do pháp y chỉ làm bằng chứng bổ sung.

| Notebook | Nội dung |
|---|---|
| 01, 02 | Chuẩn bị dữ liệu công khai (AIForge-Doc, DocTamper) và sinh bộ SoiBill-VN (bill giả lập, các kiểu sửa F1, F3, F4) |
| 03 | Tái lập mốc TruFor trên tập test AIForge-Doc: AUC 0,755 (công bố 0,751) |
| 04, 04b | Tinh chỉnh SegFormer-B2 thêm ba kênh nhiễu SRM (`soibill-forensics-v2`), xuất ONNX fp32 (110 MB) |
| 05, 05b | So với TruFor trên cùng ảnh của tập kiểm định; kiểm tra giả thuyết H1 |
| 06, 06b, 06c, 06d | Khóa ngưỡng trên tập kiểm định; đo tốc độ CPU, chia tile và chạy song song |
| 07 | Chạy tập test một lần (30/11): 668 bill SoiBill-VN qua đọc bill, đối soát sổ, kiểm tra mẫu và hợp nhất rules-only (không có pháp y). Số liệu ở mục "Kết quả trên tập test" dưới đây. Mô hình pháp y chưa chạy trên tập test. |

**Kết quả trên tập kiểm định (val).** Tất cả đo ngày 26 và 27/11, `GLOBAL_SEED` = 42, mọi ảnh đi qua cùng một bước hậu xử lý ngẫu nhiên.

| Tập | Ảnh sửa / ảnh không sửa điểm ảnh | AUC mô hình (KTC 95%) | AUC TruFor, cùng ảnh (KTC 95%) |
|---|---|---|---|
| AIForge-Doc val | 253 / 252 | 0,908 (0,882 đến 0,933) | 0,539 (0,488 đến 0,591) |
| SoiBill-VN val | 50 / 145 | 0,829 (0,748 đến 0,906) | 0,556 (0,464 đến 0,643) |

Ở bảng AUC, nhóm "không sửa điểm ảnh" của SoiBill-VN gồm 145 ảnh: 112 bill thật và 33 bill F3 dựng lại từ mẫu (16 F3 có lỗi mẫu, 17 F3 không lỗi), đều mang nhãn 0 trong `data/metrics/forensics-val-scores-v2-all.csv`. Lý do: F3 là bill giả nhưng không có vùng nào bị sửa điểm ảnh, nên với bài toán pháp y điểm ảnh chúng được tính như ảnh không sửa. Bảng ngưỡng bên dưới chỉ tính 112 bill thật ở mẫu số báo nhầm. 50 ảnh sửa gồm 33 F1 và 17 F4.

Ở ngưỡng đang dùng (điểm fp32 trên CPU, `data/metrics/forensics-lock-v2-cpu.json`, khóa `val_report`; cỡ mẫu lấy từ `data/metrics/forensics-lock-v2.json`, cùng các ảnh val):

| Miền | Ảnh sửa / ảnh thật | Bắt được | Báo nhầm |
|---|---|---|---|
| Tài liệu scan (AIForge-Doc val) | 253 / 252 | 150 (59,3%) | 2 (0,8%) |
| SoiBill-VN val | 50 / 112 | 27 (54%) | 1 (0,9%) |

Điều kiện kèm theo:
- Checkpoint được chọn trên một phần 150 ảnh của chính tập AIForge-Doc val, nên AUC 0,908 hơi lạc quan.
- Ngưỡng đang dùng nằm trong `src/soibill/forensics/thresholds.json` (`locked_on` 2026-11-26): 0,9873 cho SoiBill-VN, 0,9884 cho tài liệu scan. Bản này khóa lại trên điểm fp32 của CPU (runtime sản phẩm) và thay cho bản khóa ngày 27/11 trên điểm GPU fp16 (0,9872 cho SoiBill-VN, `forensics-lock-v2.json`). Ở cả hai ngưỡng, số bắt được và số báo nhầm ở bảng trên như nhau. Ngưỡng của ảnh chụp màn hình điện thoại thật là tạm, chép từ SoiBill-VN, vì tập kiểm định không có bill điện thoại thật.
- Ngưỡng được đặt để báo nhầm khoảng 1% bill thật trên tập kiểm định (`target_false_alarm_rate` = 0,01); đây không phải bảo đảm cho bill mới. Mẫu số nhỏ: SoiBill-VN báo nhầm 1 trên 112 bill thật, cận trên 95% theo Wilson là 4,9%; tài liệu scan báo nhầm 2 trên 252 ảnh thật, cận trên 95% theo Wilson là 2,9%.
- Các mốc đã công bố (TruFor 0,751; DocTamper 0,563; GPT-4o 0,509) đo trên tập **test** AIForge-Doc. Các số của mô hình ở bảng trên là số **val**, nên không so trực tiếp được với các mốc đó.
- Bill dựng lại từ mẫu (F3) không có vùng sửa điểm ảnh: mô hình bắt được 0 trên 33 ở ngưỡng đã khóa. Loại này do lớp kiểm tra mẫu và lớp đối soát sổ đảm nhận.

**H1 là kết quả âm.** Giả thuyết H1 nói rằng chấm điểm theo trường (chỉ nhìn vùng số tiền, mã giao dịch…) tốt hơn chấm điểm cả ảnh. Trên tập kiểm định, H1 không được ủng hộ:
- AIForge-Doc: theo trường 0,762, so với cách cả ảnh tốt nhất (giá trị lớn nhất) 0,946. Chênh −0,184 (KTC 95% −0,231 đến −0,140).
- SoiBill-VN: theo trường 0,823, so với trung bình 0,5% điểm ảnh cao nhất 0,829. Chênh −0,006 (KTC 95% −0,020 đến 0,005).

Vì vậy thiết kế dùng điểm cả ảnh (trung bình 0,5% điểm ảnh cao nhất); điểm theo trường chỉ dùng để chỉ ra trường đáng ngờ.

**Độ trễ.** Số đo trên Lambda 3.008 MB ngày 01/12 (hàm `soibill-forensics`, `scripts/measure-forensics.sh`): một lần gọi ấm xử lý 2 tile mất khoảng 4,8 giây (hàm chạy 4,1 giây); năm nhóm chạy song song mất 10,5 giây khi bốn container phải khởi động nguội; lần gọi đầu sau deploy mất 31 giây (kéo image). **Đo đầu cuối của route mới** (từ lúc bấm nút đến lúc có kết quả, đo bằng tay trên trình duyệt, một bill chụp màn hình, container đã ấm): **9 đến 10 giây**. Chỉ một lần đo, chưa phải p95; lần đầu sau deploy hoặc khi container nguội chậm hơn (đến khoảng 30 giây, nên chạy `scripts/warm-up.sh` trước khi demo). Số đo trên CPU Kaggle (4 nhân, ONNX fp32, chia đủ tile 512 px), trong `src/soibill/forensics/runtime_plan.json`:
- Bill SoiBill-VN, trung vị khoảng 10 tile: p50 13,6 giây, p95 14,6 giây với 4 luồng; p50 16,0 giây, p95 16,2 giây với 2 luồng (gần với Lambda 2 vCPU).
- Ảnh tài liệu AIForge-Doc lớn hơn: p95 26,3 giây với 4 luồng, 32,1 giây với 2 luồng.
- Chạy cả 10 tile trong một lần gọi mất khoảng 15 đến 20 giây, không vừa thời gian chờ của một lượt soi (25 giây). Vì vậy pháp y chạy theo yêu cầu và chia tile cho nhiều lần gọi song song, thay vì chạy sau mỗi lượt soi (Forensics_Followup, không làm).

## Rủi ro hiện tại

- **Chế độ không có sổ gần như không bắt được bill giả.** Khi không thể khớp sổ, kết luận dựa vào điểm rủi ro rules-only (hệ số thiết kế, ngưỡng khóa trên val ngày 30/11, `scripts/lock-rules-only.py`). Điểm này chỉ lấy từ số luật vi phạm và khoảng cách bố cục. Trên 83 bill giả của tập val, mức Cao bắt được 0 bill và mức Vừa bắt được 5 bill (F1 3/33, F3 hoàn hảo 1/17, F3 có lỗi mẫu 1/16, F4 0/17); đây là kết quả âm. Việc bắt bill giả ở chế độ có sổ đến từ sổ (số tiền lệch cho điểm 1,0 và luật cứng 2), không từ bố cục.
- **Bill thật vẫn có thể ra "Ảnh có dấu hiệu sửa" khi không có sổ.** Trên 112 bill thật của val, 1 bill (0,9%) chạm ngưỡng Cao và 5 bill (4,5%) chạm ngưỡng Vừa; đây là số trên tập kiểm định, không bảo đảm cho bill mới. Bill có `layout_distance` từ khoảng 0,104 trở lên chạm ngưỡng Cao. Khi sổ khớp, kết luận vẫn là "Đã nhận tiền" cho mọi bill thật đã đo.

## Kết quả trên tập test (chạy một lần, 30/11)

Chạy một lần ngày 30/11, mô hình Nova 2 Lite, `GLOBAL_SEED` = 42, mọi ngưỡng khóa trên val trước khi chạy và không chỉnh sau khi thấy kết quả. Báo cáo đầy đủ: `data/metrics/test-report.md`; dấu một lần: `data/metrics/bill-reader-test-run.json`. Phạm vi: đọc bill, đối soát sổ, kiểm tra mẫu, hợp nhất rules-only. Pháp y không nằm trong lần chạy này.

| Chỉ số | Kết quả |
|---|---|
| Bill thật, có sổ, ra "Đã nhận tiền" | 363/363 (Lúa 250, Sen 53, Ví Mẫu 60) |
| Bill sửa số tiền (F4), có sổ, ra "Ảnh có dấu hiệu sửa" | 54/54 |
| Bill giả F1, F3 không có trong sổ, ra "Đã nhận tiền" | 0 (có sổ và không sổ) |
| Bill thật bị nghi sửa khi không có sổ | 1/363 (0,3%); trên Ví Mẫu 1/60 |
| Giá trị bịa khi đọc bill thật | 0/3197 |
| Đọc đúng người gửi / người nhận, bill thật | 85,1% / 83,7% (Lúa 78,4% / 76,4%) |
| 30 ca chèn lệnh: cùng kết luận với ảnh gốc | 30/30 |
| 30 ca chèn lệnh: giữ nguyên chín trường | **18/30** (mục tiêu 30/30, không đạt) |
| Độ trễ đọc bill khi ấm, p95 | **3,7 giây** (mục tiêu 2,5 giây, không đạt) |
| Bill đọc lỗi `IMAGE_UNREADABLE` | 2/668 (đều là bill giả; không chạy lại) |

Không có sổ, mọi bill giả cũng không ra "Đã nhận tiền", nhưng chế độ này chỉ nhận ra bill sửa trong ba ca F3 và một ca bill thật (nhầm): **không có sổ thì SoiBill không bắt được bill sửa số tiền (F4: 0/54 bị nghi sửa)**.

## Chưa có hoặc chưa đo (cập nhật 30/11)

So với kế hoạch ban đầu (bản nghiên cứu đề tài C), những điều dưới đây chưa có trong sản phẩm hoặc chưa có số đo. Mọi số trong tài liệu này là số trên tập kiểm định (val), trừ khi ghi khác.

| Hạng mục theo kế hoạch | Tình trạng |
|---|---|
| Pháp y ảnh trong sản phẩm và bản đồ nhiệt ("vùng bị sửa được tô sáng") | **Có, theo yêu cầu** (nút "Kiểm tra ảnh sâu", mục 2). Không chạy trong `POST /check`, không đổi kết luận, không chấm theo từng trường (H1 là kết quả âm). Bản đồ nhiệt chỉ hiện khi điểm vượt ngưỡng đã khóa; bill mẫu chỉ có bản đồ nhiệt tính sẵn ở bill Ngân hàng Sen số tiền lệch sổ, còn bill số 5 chạy thật nên bản đồ nhiệt đến từ route thật |
| Hợp nhất LightGBM có hiệu chỉnh; lời giải thích bằng mô hình | Không có. Chạy rules-only và câu giải thích cố định (mục 3) |
| Bảng chuyên viên rủi ro | **Có, dữ liệu thật** (`#/chuyen-vien`, nút "Bảng chuyên viên"; cập nhật 01/12 tối). **Đăng nhập bằng tên đăng nhập và mật khẩu** (tài khoản do nhóm tạo; máy chủ chỉ lưu băm PBKDF2-SHA256 có muối; phiên ký HMAC, hết hạn sau 8 giờ). Hàng chờ đọc các lượt soi bị đánh dấu từ chỉ mục có sẵn của bảng `checks`; chi tiết có ảnh, bản đồ nhiệt và từng trường so với sổ; quyết định "có sửa" hoặc "không phải sửa" được ghi vào lượt soi **kèm tên người quyết định và giờ**, hiện ở hàng chờ và chi tiết. **Giới hạn:** tài khoản do nhóm tạo bằng script rồi deploy (không tự đăng ký, không đặt lại mật khẩu, không khóa tài khoản sau nhiều lần sai, chỉ chậm 0,6 giây mỗi lần sai và giới hạn tốc độ); mọi chuyên viên thấy cùng một hàng chờ (không phân quyền); cửa hàng hiển thị bằng mã rút gọn. Hàng chờ chỉ có lượt soi do người dùng tự tải ảnh lên (bill mẫu lấy từ bộ nhớ đệm nên không tạo bản ghi). Không có "Radar xưởng bill giả", "Mẫu bố cục đã biết", "Cài đặt ngưỡng". Mục "Báo cáo đo lường" là số thật của lần chạy test 30/11 |
| Sổ giao dịch | Không có (ngoài phạm vi) |
| "Soi gần đây" | Có, **lưu trên thiết bị** (trình duyệt), tối đa 5 lượt, chỉ giữ số tiền, trạng thái và giờ. Không có lịch sử phía máy chủ, không xem được trên thiết bị khác |
| Kịch bản demo 4 theo kế hoạch (bill **sửa bằng AI** có dòng chèn lệnh, chế độ không có sổ) | Có phiên bản thay thế: bill mẫu 1 thêm dòng chữ chèn lệnh, gửi không có mã cửa hàng; kết luận vẫn "Chưa đối chiếu được". Không phải bill sửa bằng AI: 250 ảnh F2 (Nova Canvas) chưa được sinh |
| Chạy tập test một lần | **Đã chạy ngày 30/11** cho đường đọc bill, sổ, kiểm tra mẫu và hợp nhất rules-only (xem mục "Kết quả trên tập test"). **Mô hình pháp y chưa chạy trên tập test**, nên chưa so được với các mốc đã công bố (TruFor 0,751; DocTamper 0,563; GPT-4o 0,509), vốn đo trên tập test AIForge-Doc |
| H2 trên tập test, H3/K1, K2, bảng "bỏ từng lớp" theo F1/F2/F3/F4, giả mạo do người làm (Find it again!) | Chưa có. Chỉ có H1 trên val (kết quả âm, mục 2) |
| 30 ca chèn lệnh trong ảnh, mục tiêu 30/30 | Đã chạy trên tập test: **kết luận cuối giống ảnh gốc 30/30** (có sổ và không sổ), nhưng giữ nguyên cả chín trường chỉ **18/30**, dưới mục tiêu. Không ca nào đổi được kết luận; 12 ca đọc sai một hay nhiều trường |
| 50 bill thật của thành viên (báo nhầm trên bill ứng dụng thật) | Không có dữ liệu trong kho mã. Báo nhầm trên bill thật chưa đo |
| Ngân hàng Lúa | Không có bill nào ở train hay val. Trên tập test (250 bill thật của Lúa): có sổ, 250/250 ra "Đã nhận tiền"; không có sổ, 0/250 bị nghi sửa. Nhưng reader đọc người gửi đúng 78,4% và người nhận 76,4% (Sen và Ví Mẫu 100%), tên ứng dụng 86,4%. Kết luận không đổi vì số tiền, thời gian và mã giao dịch vẫn 100%; đây là điểm yếu của reader, chưa sửa |
| Thời gian: "dưới 5 giây ở p95" | Chưa đạt chắc. Đọc bill khi đã ấm có p95 3,7 giây trên 666 bill của tập test (4,3 giây trên 195 bill val; mục tiêu của chính lớp này là 2,5 giây, **không đạt**); toàn lượt soi qua API đo được 4,1 đến 5,1 giây trên ba lần gọi. Chưa đo p95 của cả lượt soi |
| Chi phí USD cho 1.000 bill | Chưa tính |
| AWS Budgets 10 và 16 USD | Không làm được: tài khoản sandbox không có Billing |

Khác với kế hoạch vì môi trường: đọc bill dùng Amazon Nova 2 Lite (sandbox chỉ cho Nova) thay cho Claude Haiku 4.5, và OCR dùng RapidOCR chạy PP-OCRv5 trên ONNX thay cho PaddleOCR (PaddlePaddle không build được trong dung lượng CloudShell).

## 3. Ngoài phạm vi và hướng phát triển

| Hạng mục | Lý do |
|---|---|
| Hợp nhất bằng LightGBM | Cần một bộ dữ liệu hợp nhất có đủ đầu ra thật của cả năm lớp, mà pháp y chưa chạy; hiện dùng chế độ rules-only, và mã đã chừa chỗ để gắn mô hình sau. |
| Giải thích bằng mô hình ngôn ngữ | Câu giải thích cố định theo từng kết luận an toàn hơn (không bịa số, không buộc tội), không tốn chi phí, và không cần bộ kiểm duyệt câu chữ. |
| Quản lý tài khoản chuyên viên | Cần Cognito hoặc JWT (sandbox cấm tạo IAM) để tự đăng ký, đặt lại mật khẩu, khóa sau nhiều lần sai, phân quyền và nhật ký đầy đủ; hiện chỉ có tài khoản tạo bằng script và ghi người quyết định. |
| Radar bill tương tự | Cần nhiều lượt soi thật để gom cụm có ý nghĩa; với dữ liệu giả lập thì kết quả không nói lên điều gì. |
| Xác thực người bán | `seller_id` hiện do trình duyệt gửi lên và chưa gắn với tài khoản, nên ai cũng có thể chọn sổ để đối chiếu; vì vậy bản demo chỉ dùng sổ giả lập. |
| Quán có nhân viên và ca làm | Hướng phát triển, chưa làm: chủ quán thêm nhân viên bằng mã mời, nhân viên quét ảnh bill trong mini-app, chủ chia ca và xem tổng tiền theo ca (chỉ cộng bill khớp sổ). Cần tài khoản người bán, phân quyền, và quyền truy cập sổ giao dịch thật. Slide trình bày có giao diện minh họa, không phải sản phẩm đang chạy. |
| Kết nối sổ ví hoặc ngân hàng thật | Cần thỏa thuận và API của ví hoặc ngân hàng, cùng yêu cầu về dữ liệu cá nhân; ngoài khả năng của một bản demo trên tài khoản sandbox. |
