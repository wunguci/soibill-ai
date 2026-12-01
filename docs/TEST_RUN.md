# Chạy tập test một lần

Tập test chỉ được chạy **một lần** (`.kiro/steering/evaluation.md`). Tài liệu này là quy trình, kèm danh sách kiểm tra trước khi bấm chạy. Mã nằm ở `src/soibill/bill_reader/evaluation/final_run.py` (có 18 test, chỉ dùng dữ liệu tổng hợp) và `scripts/run-test-once.sh`.

## Vì sao không chạy qua API công khai
Tập test có 668 bill (363 thật, 109 F1, 60 F3 có lỗi mẫu, 52 F3 hoàn hảo, 54 F4, 30 ca chèn lệnh), mà nhóm giám khảo chỉ được 200 lượt soi mỗi ngày (trọn đời 1.500). Vì vậy bộ chạy gọi **thẳng các hàm Lambda đã deploy** (đọc bill, kiểm tra mẫu, đối soát sổ) rồi dựng kết luận cuối ở máy bằng **đúng mã hợp nhất mà Orchestrator dùng** (`build_check_result`, cùng ngưỡng đã khóa). Không dùng hạn mức, không tạo lượt soi trong bảng `checks`.

## Chạy cái gì, đo cái gì
- Hai chế độ cho mỗi bill: **có sổ** (cửa hàng của chính bill đó) và **không có sổ** (bỏ mã cửa hàng).
- Mỗi nhóm (thật, F1, F3 hoàn hảo, F3 có lỗi mẫu, F4, chèn lệnh) và mỗi thương hiệu (Ví Mẫu, Ngân hàng Sen, **Ngân hàng Lúa**, thương hiệu chưa từng thấy ở train và val: bài K1): số bill, số kết luận từng loại, tỉ lệ "chặn" (kết luận khác `RECEIVED`) và tỉ lệ "nghi sửa" (`TAMPERED_SUSPECTED`).
- 30 ca chèn lệnh: ảnh chèn lệnh phải cho đúng chín trường như ảnh gốc, và cùng kết luận cuối.
- Độ chính xác đọc bill trên bill thật (đúng chính xác, và bỏ dấu cho tên ứng dụng, chữ trạng thái), số giá trị bịa, độ trễ.
- Không có ngưỡng nào được chỉnh sau lần chạy: mọi giá trị đã khóa trên val (xem `docs/DECISIONS.md`, 30/11).

Quy ước đọc kết quả: nhóm giả (F1, F3, F4) "bị bắt" khi kết luận khác `RECEIVED`. Nhóm bill thật "báo nhầm" khi kết luận khác `RECEIVED` (hoặc, nặng hơn, là `TAMPERED_SUSPECTED`). Chế độ không có sổ chỉ có một tín hiệu dương là `TAMPERED_SUSPECTED`, nên các nhóm giả ở chế độ đó phần lớn là `NOT_FOUND` ("Chưa đối chiếu được"); đó là kết quả âm đã biết (xem `SCOPE.md`).

## Danh sách kiểm tra trước khi chạy (không hoàn tác được)
1. Mã trên nhánh `dev` đã commit và push; `git status` sạch; CloudShell đã `git pull` đúng commit đó.
2. Ngưỡng đã khóa và đã deploy: `LayoutDistanceLimit=0.1039`, dung sai 300 giây, cửa sổ 1.800 giây; `RULES_ONLY_LOCK_DATE = 2026-11-30` (`src/soibill/config.py`).
3. Diễn tập trên val đã chạy qua và không lỗi (bước 2 bên dưới).
4. Sổ giả lập còn hạn (`aws dynamodb scan ... expires_at`, xem `DEPLOY.md` mục 5), vì bộ chạy gọi hàm sổ thật.
5. Đã làm ấm các hàm (`bash scripts/warm-up.sh` hai lần, từ thư mục gốc).
6. Bạn và trưởng nhóm đã đồng ý chạy. Sau bước 3 bên dưới không có đường quay lại.

## Các bước

**Trên máy bạn (PowerShell, thư mục gốc repo):**
```powershell
$env:PYTHONPATH='src'
.venv\Scripts\python -m soibill.bill_reader.evaluation.final_run pack
```
Tạo `..\soibill-test-images.zip` (668 ảnh, khoảng 70 MB) kèm `TEST_IMAGES.sha256`. Lệnh này chỉ nén ảnh, không đọc nhãn kết quả.

**1. CloudShell: đưa ảnh vào.** Actions → Upload file → `soibill-test-images.zip`, rồi:
```bash
cd ~/soibill-ai && git checkout dev && git pull
unzip -oq ~/soibill-test-images.zip
bash scripts/run-test-once.sh verify
```
Phải ra `OK: every file matches TEST_IMAGES.sha256`. (Cần có sẵn image `readerfunction:soibill`: nếu `docker images | grep readerfunction` trống, làm `cd aws && sam build` như các lần trước.)

**2. Diễn tập trên val (không đụng tập test).** Chạy hai hàm lớp 2 và 3 trên 195 bill val đã đọc sẵn (`data/reader-runs/val-nova2lite-20261128b` phải còn trên CloudShell), rồi dựng báo cáo:
```bash
bash scripts/run-test-once.sh layers --run-name val-nova2lite-20261128b
docker run --rm -v "$PWD":/w -e PYTHONPATH=/w/src:/var/task -w /w --entrypoint python readerfunction:soibill \
  -m soibill.bill_reader.evaluation.final_run report --run-name val-nova2lite-20261128b --split val | tail -40
```
Đọc bảng val: bill thật phải gần như toàn `RECEIVED` ở chế độ có sổ, và đúng 1 bill `TAMPERED_SUSPECTED` ở chế độ không sổ. Nếu khác nhiều, **dừng lại** và gửi cho tôi.

**3. CHẠY TẬP TEST (một lần).**
```bash
bash scripts/run-test-once.sh run --run-name test-final --confirm-once
```
Mất khoảng 40 đến 60 phút (668 lượt đọc bill khoảng 3 giây, rồi 668 lượt hai hàm lớp 2 và 3). Script tự lấy lại thông tin đăng nhập khi hết hạn (mã 75) và tiếp tục. Nếu bị ngắt giữa chừng, **chạy lại đúng lệnh trên** để tiếp tục; tên lần chạy khác sẽ bị từ chối. Cuối cùng phải thấy `run.json: ok=668 error=0` (nếu có `error` khác 0, gửi tôi trước khi làm tiếp).

**4. Đưa kết quả về máy bạn.**
```bash
cd ~/soibill-ai && zip -qr test-run.zip data/reader-runs/test-final data/metrics/bill-reader-test-run.json && ls -lh test-run.zip
```
Tải `test-run.zip` về, giải nén vào thư mục gốc repo trên máy bạn.

**5. Máy bạn: dựng báo cáo và ghi nhận.**
```powershell
$env:PYTHONPATH='src'; $env:GLOBAL_SEED='42'
.venv\Scripts\python -m soibill.bill_reader.evaluation.final_run report --run-name test-final
```
Xem bảng. Nếu ổn, ghi lại và đánh dấu đã dùng:
```powershell
.venv\Scripts\python -m soibill.bill_reader.evaluation.final_run report --run-name test-final --record
```
Việc này ghi `bill_reader.test_run`, `fusion.test_run` và `ledger_reconcile.test_run` vào `data/metrics/evaluation-results.json`, tạo `data/metrics/test-report.md`, và từ lúc đó mọi lần chạy tập test khác đều bị từ chối. Commit hai file đó cùng `data/metrics/bill-reader-test-run.json`.

## Kết quả âm đã biết trước (ghi trung thực, không giấu)
- Chế độ không sổ gần như không bắt được bill giả (xem `docs/SCOPE.md`).
- Ngân hàng Lúa chưa từng thấy ở train và val: tỉ lệ báo nhầm trên Lúa có thể cao hơn hẳn Ví Mẫu và Sen. Nếu vậy, đó là kết quả bài K1, báo cáo nguyên văn; **không chỉnh ngưỡng** rồi chạy lại.
- Độ trễ đọc bill (p95 khoảng 4,3 giây trên val) vượt mục tiêu 2,5 giây.
