# SoiBill

**Tiền vào sổ mới là tiền thật.** SoiBill giúp người bán trả lời một câu hỏi: *"tiền trong bill chuyển khoản này đã vào sổ của tôi chưa?"* Người bán đưa ảnh bill, SoiBill đọc bill, đối chiếu với sổ giao dịch của cửa hàng rồi trả một trong ba kết luận.

| Mã | Hiển thị | Ý nghĩa |
|---|---|---|
| `RECEIVED` | Đã nhận tiền | Có giao dịch khớp trong sổ |
| `NOT_FOUND` | Chưa thấy tiền, đừng giao hàng | Không có giao dịch khớp, hoặc chưa đối chiếu được |
| `TAMPERED_SUSPECTED` | Ảnh có dấu hiệu chỉnh sửa | Mã giao dịch khớp nhưng số tiền (hoặc trường khác) lệch với sổ |

- **Sản phẩm đang chạy:** https://soibill-ai.pages.dev (trang người bán và bảng chuyên viên rủi ro, cùng địa chỉ; bảng chuyên viên ở nút "Bảng chuyên viên" góc trên bên phải).
- **Tài khoản dùng thử:** ghi trong *Tài liệu hướng dẫn sử dụng* (PDF) nộp cùng bài. Trang người bán không cần đăng nhập. Bảng chuyên viên cần tên đăng nhập và mật khẩu; mật khẩu không được lưu trong kho mã.
- **Dữ liệu giả lập:** sổ giao dịch, cửa hàng và ba thương hiệu (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa) đều là dữ liệu giả. Không dùng tên, logo hay màu của ví hoặc ngân hàng thật.

## Cách hoạt động

```mermaid
flowchart LR
    A["Ảnh bill"] --> B["1. Đọc bill<br/>OCR + Nova 2 Lite"]
    B --> C["2. Đối soát sổ<br/>giao dịch"]
    B --> D["3. Kiểm tra mẫu<br/>11 luật"]
    C --> E{"4. Luật kết luận<br/>mã Python"}
    D --> E
    E --> F["Đã nhận tiền"]
    E --> G["Chưa thấy tiền"]
    E --> H["Ảnh có dấu hiệu chỉnh sửa"]
    B -.-> P["5. Pháp y ảnh<br/>theo yêu cầu"]
    P -.->|"chỉ là bằng chứng,<br/>không đổi kết luận"| E
```

Đường nét liền là luồng quyết định. Đường nét đứt là pháp y ảnh: người dùng bấm "Kiểm tra ảnh sâu" mới chạy, kết quả chỉ hiện thêm bản đồ nhiệt.

1. **Đọc bill** ([`src/soibill/bill_reader`](src/soibill/bill_reader/)): OCR PP-OCRv5 qua RapidOCR, cộng Amazon Nova 2 Lite trích chín trường. Mỗi giá trị Nova trả về được đối chiếu lại với chữ OCR thật trên ảnh; trường nào không khớp thì ghi "chưa đọc được", không bịa.
2. **Đối soát sổ** ([`src/soibill/ledger`](src/soibill/ledger/)): tra mã giao dịch trong sổ của người bán; không có mã thì tìm theo số tiền, thời gian và người gửi.
3. **Kiểm tra mẫu** ([`src/soibill/consistency`](src/soibill/consistency/)): 11 luật theo mẫu của từng thương hiệu giả lập (định dạng mã, ngày, chữ trạng thái, bố cục, dòng lạ ở chân bill…).
4. **Hợp nhất và kết luận** ([`src/soibill/fusion`](src/soibill/fusion/)): luật cứng do mã Python quyết định, mô hình ngôn ngữ chỉ trích xuất chữ. Có sổ mà không có giao dịch khớp thì không bao giờ ra "Đã nhận tiền"; mã khớp mà số tiền lệch thì ít nhất là "Ảnh có dấu hiệu sửa".
5. **Pháp y ảnh** ([`src/soibill/forensics`](src/soibill/forensics/)): mô hình SegFormer-B2 cộng nhiễu SRM chạy theo yêu cầu (nút "Kiểm tra ảnh sâu"), vẽ bản đồ nhiệt các vùng nghi bị chỉnh. Đây là bằng chứng bổ sung, **không tham gia kết luận**.
6. **Bảng chuyên viên rủi ro** ([`frontend/src/pages/RiskOfficer.tsx`](frontend/src/pages/RiskOfficer.tsx), [`src/soibill/fusion/officer.py`](src/soibill/fusion/officer.py)): hàng chờ các lượt bị đánh dấu, xem chi tiết, quyết định "có sửa" hoặc "không phải sửa". Mỗi quyết định ghi kèm tên người xử lý và giờ.

Phạm vi, số liệu đo và những gì chưa làm được: xem [`docs/SCOPE.md`](docs/SCOPE.md).

## Cách chạy

### A. Dùng bản đang chạy (không cần cài gì)

Mở https://soibill-ai.pages.dev, bấm một trong tám bill mẫu ở mục "Bill mẫu để bấm thử", hoặc tải ảnh của bạn lên. Hướng dẫn từng bước ở tài liệu hướng dẫn sử dụng.

### B. Chạy giao diện trên máy

Cần Node.js 20 trở lên.

```bash
cd frontend
npm install
npm run dev          # mở http://localhost:5173
```

Giao diện gọi API qua biến `VITE_API_URL`. Muốn dùng API đang chạy của đội, tạo [`frontend/.env.local`](frontend/.env.local) với nội dung:

```
VITE_API_URL=https://rlmiplg4p3.execute-api.us-east-1.amazonaws.com
VITE_DEMO_MODE=true
```

Không đặt `VITE_API_URL` thì tám bill mẫu vẫn xem được nhưng tải ảnh lên sẽ báo chưa cấu hình máy chủ. API chỉ cho phép các địa chỉ `http://localhost:5173` và `https://soibill-ai.pages.dev` (CORS), nên cần chạy đúng cổng 5173.

Build bản tĩnh: `npm run build` (kết quả ở [`frontend/dist/`](frontend/dist/)).

### C. Chạy kiểm thử

Python 3.11 trở lên (đã chạy với 3.12 và 3.14):

```bash
python -m venv .venv
.venv\Scripts\activate                      # Windows; macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]" -r aws/lambda/requirements-reader.txt
pytest                                      # test Python: đọc bill, sổ, mẫu, hợp nhất, pháp y, điều phối, bảng chuyên viên
cd frontend && npm install && npm test      # test giao diện (Vitest)
```

Test không gọi AWS thật (dịch vụ AWS được giả lập). Bộ test Python gồm cả property test (Hypothesis) cho luật cứng.

### D. Dựng lại backend trên AWS

Tài khoản AWS của cuộc thi không cấp access key, nên toàn bộ thao tác làm trong AWS CloudShell, vùng `us-east-1`. Hạ tầng dựng bằng AWS SAM ([`aws/template.yaml`](aws/template.yaml)) trong một lệnh:

```bash
cd aws
sam build --use-container
sam deploy --stack-name soibill --region us-east-1 --resolve-s3 --resolve-image-repos --guided
```

Từng bước (lấy mã nguồn, đưa mô hình pháp y vào, tạo tài khoản chuyên viên, nạp sổ giả lập, thử bằng [`scripts/smoke-test-check.sh`](scripts/smoke-test-check.sh)): [`docs/DEPLOY.md`](docs/DEPLOY.md). Các tham số đã khóa trên tập kiểm định (ngưỡng bố cục, dung sai thời gian…) ghi ở đó và trong [`aws/template.yaml`](aws/template.yaml).

Hai tệp không nằm trong kho mã vì dung lượng hoặc bí mật:

- `models/forensics/model.onnx` (khoảng 105 MB, SHA-256 `7880e102aa00ff707ea748c39457393c57cdcc5eb7b260e0b713ca832c0c17ac`): mô hình pháp y. **Tệp này không nằm trong gói mã nguồn vì giới hạn 100 MB của cuộc thi.** Tải về từ [thư mục Google Drive](https://drive.google.com/drive/folders/1xIjggz-aGFh7z4qwOJppm7smf4GEd6ze?usp=drive_link) rồi đặt vào `models/forensics/model.onnx` trước khi build hàm pháp y (`aws/lambda/Dockerfile` đọc tệp này). Hoặc dựng lại bằng notebook [`notebooks/04b-forensics-training-v2.ipynb`](notebooks/04b-forensics-training-v2.ipynb) (chạy trên Kaggle). Phần còn lại của hệ thống không phụ thuộc vào tệp này, và bản đã triển khai tại soibill-ai.pages.dev đã có sẵn mô hình.
- [`.env`](.env) và mật khẩu tài khoản: tạo từ [`.env.example`](.env.example) và [`scripts/make-officer-account.py`](scripts/make-officer-account.py).

### E. Tạo dữ liệu và đo lại

Dữ liệu SoiBill-VN (bill giả lập, sổ giả lập) sinh bằng [`notebooks/02-generate-soibill-vn.ipynb`](notebooks/02-generate-soibill-vn.ipynb) và các tập lệnh trong `scripts/`; quy trình chạy tập test đúng một lần ở [`docs/TEST_RUN.md`](docs/TEST_RUN.md).

## Công nghệ sử dụng

| Lớp | Công nghệ |
|---|---|
| Giao diện | React 18, TypeScript, Vite, Vitest, react-icons (bộ Lucide), phông Be Vietnam Pro; host trên Cloudflare Pages |
| Backend | Python 3.12 trên AWS Lambda (container image), API Gateway HTTP API |
| Mô hình ngôn ngữ | Amazon Bedrock: Amazon Nova 2 Lite (đọc bill). Câu giải thích dùng mẫu câu cố định, không gọi mô hình |
| OCR | PP-OCRv5 chạy bằng RapidOCR trên ONNX Runtime |
| Pháp y ảnh | SegFormer-B2 tinh chỉnh, thêm ba kênh nhiễu SRM, xuất ONNX và chạy bằng ONNX Runtime trên CPU (5 lần gọi Lambda song song) |
| Lưu trữ | DynamoDB (sổ giao dịch giả lập, kết quả lượt soi, giữ 7 ngày), S3 (ảnh tải lên, tự xóa) |
| Hạ tầng | AWS SAM (CloudFormation), kiểm tra bằng cfn-lint; thao tác từ AWS CloudShell |
| Đăng nhập chuyên viên | Tài khoản có tên đăng nhập và mật khẩu, băm PBKDF2-HMAC-SHA256 (120.000 vòng, muối riêng), phiên ký HMAC-SHA256 hết hạn sau 8 giờ |
| Kiểm thử | pytest, Hypothesis, Vitest |
| Huấn luyện | Notebook Python trên Kaggle (PyTorch, Hugging Face Transformers) |

Cấu trúc thư mục:

| Thư mục | Nội dung |
|---|---|
| [`src/soibill/`](src/soibill/) | Mã ứng dụng, mỗi lớp một package |
| `aws/` | Template SAM, Dockerfile, hàm Lambda ([`aws/lambda/`](aws/lambda/)), prompt Bedrock ([`aws/bedrock/`](aws/bedrock/)) |
| `frontend/` | Trang người bán và bảng chuyên viên rủi ro |
| `tests/` | Unit và property test (Hypothesis) |
| `notebooks/` | Chuẩn bị dữ liệu, huấn luyện và đo mô hình pháp y (Kaggle) |
| `scripts/` | Tập lệnh triển khai, kiểm tra nhanh, dựng dữ liệu, tạo tài khoản |
| `data/` | Dữ liệu (nội dung không nằm trong kho mã, xem [`.gitignore`](.gitignore)); README của từng bộ |
| `docs/` | Phạm vi, API, thiết kế, triển khai, kịch bản demo, quyết định thiết kế |
| [`.kiro/`](.kiro/) | Steering và spec dùng khi làm việc với Kiro |

## Tài sản có sẵn

Những thứ đội **không tự viết** mà dùng sẵn:

**Bộ dữ liệu công khai (chỉ dùng cho nghiên cứu, phi thương mại)**

| Bộ dữ liệu | Dùng để | Giấy phép |
|---|---|---|
| AIForge-Doc (Scam.AI) | Huấn luyện và đo mô hình pháp y; mốc so sánh TruFor | CC BY-NC-SA 4.0 |
| DocTamper (IntSig) | Huấn luyện mô hình pháp y | Chỉ nghiên cứu, phi thương mại |
| Find it again! (L3i), MC-OCR 2021 | Chuẩn bị sẵn trong [`data/raw/`](data/raw/) để tham khảo biên lai tiếng Việt; **không dùng** trong các số liệu nộp | Theo điều khoản của nơi phát hành |

**Mô hình đã huấn luyện sẵn**

| Mô hình | Dùng để |
|---|---|
| `nvidia/mit-b2` (SegFormer, Hugging Face) | Trọng số khởi đầu của mô hình pháp y, được đội tinh chỉnh thêm trên dữ liệu ở trên và thêm ba kênh nhiễu SRM |
| PP-OCRv5 (PaddleOCR; mô hình phát hiện chữ và nhận dạng chữ Latinh, bản mobile, chuyển sang ONNX) | OCR |
| Amazon Nova 2 Lite (Bedrock) | Đọc bill (trích chín trường) |
| Amazon Nova Canvas (Bedrock) | Sinh ảnh bill sửa kiểu F2 cho bộ dữ liệu, chạy một lần khi dựng dữ liệu, không dùng lúc chạy thật |
| TruFor | Chỉ dùng làm mốc so sánh (tái lập AUC 0,755, công bố 0,751); không nằm trong sản phẩm |

**Tài sản đội tự tạo ra:** bộ SoiBill-VN (bill giả lập, nhãn, sổ giả lập), ba thương hiệu giả, tám ảnh bill mẫu trong [`frontend/public/demo/`](frontend/public/demo/), logo và biểu tượng trong [`frontend/public/`](frontend/public/) và [`docs/brand/`](docs/brand/), mô hình pháp y đã tinh chỉnh `models/forensics/model.onnx` (tải riêng, xem mục chạy thử).

## Thư viện mã nguồn mở

| Thư viện | Dùng để | Giấy phép |
|---|---|---|
| RapidOCR, ONNX Runtime | OCR và chạy mô hình pháp y | Apache-2.0, MIT |
| NumPy, Pillow, PyYAML | Xử lý ảnh, dữ liệu, cấu hình | BSD / HPND / MIT |
| boto3 | Gọi dịch vụ AWS | Apache-2.0 |
| PyTorch, Transformers (Hugging Face) | Huấn luyện mô hình pháp y trên Kaggle | BSD, Apache-2.0 |
| pytest, Hypothesis, Ruff | Kiểm thử và lint | MIT, MPL-2.0 |
| AWS SAM CLI, cfn-lint | Dựng và kiểm tra hạ tầng | Apache-2.0, MIT-0 |
| React, React DOM, Vite, TypeScript, Vitest | Giao diện | MIT, Apache-2.0 |
| react-icons (bộ Lucide), `@fontsource/be-vietnam-pro` | Biểu tượng, phông chữ | MIT / ISC, SIL OFL 1.1 |

Danh sách phiên bản đầy đủ: [`pyproject.toml`](pyproject.toml), [`aws/lambda/requirements-reader.txt`](aws/lambda/requirements-reader.txt), [`frontend/package.json`](frontend/package.json).

## Công cụ AI đã dùng

**Trong sản phẩm (lúc chạy):** Amazon Nova 2 Lite đọc bill qua Amazon Bedrock. Mô hình chỉ trích xuất chữ; câu giải thích là mẫu câu cố định và mọi quyết định kết luận nằm trong mã Python.

**Khi phát triển:**

- **Kiro** (AWS): viết đặc tả ([`.kiro/specs/`](.kiro/specs/)) và quy tắc làm việc ([`.kiro/steering/`](.kiro/steering/)) cho bốn mô-đun.
- **Claude Code** (Anthropic): hỗ trợ viết và sửa mã, kiểm thử, giao diện và tài liệu; mọi thay đổi được người trong đội xem lại, chạy kiểm thử và đưa vào kho mã.
- **Amazon Nova Canvas** (Bedrock): sinh ảnh bill sửa cho bộ dữ liệu (xem trên).

## Hướng phát triển

Chưa có trong sản phẩm; nằm ở phần "Hướng phát triển" của slide trình bày, kèm giao diện minh họa.

- **Quán có nhân viên.** Nhiều quán nhỏ vẫn nhờ khách chụp màn hình "chuyển khoản thành công". Quán thuê nhân viên bán thời gian thì ảnh nằm trong máy từng người: chủ không thấy, cuối ca lệch tiền thì người làm thêm chịu thiệt (quan sát của nhóm, chưa có số liệu).
- **Cách làm đề xuất:** chủ quán tạo quán và thêm nhân viên bằng mã mời; nhân viên quét ảnh bill ngay tại quầy trong mini-app và nhận kết quả tại chỗ; chủ quán chia ca và xem tổng tiền theo ca. Tổng chỉ cộng các bill ra "Đã nhận tiền" (khớp sổ); bill "chưa thấy tiền" hoặc "nghi sửa" nằm ở danh sách riêng, để biết vì sao ca bị hụt. Nhân viên chỉ thấy kết quả của ca mình và không thấy số tài khoản của chủ.
- **Điều kiện:** cần được cấp quyền truy cập sổ giao dịch của người bán (qua ví hoặc ngân hàng), cùng tài khoản và phân quyền người dùng.

## Giới hạn đã biết

Đầy đủ ở [`docs/SCOPE.md`](docs/SCOPE.md). Những điểm quan trọng nhất:

- `seller_id` do client gửi lên và chưa gắn với tài khoản người bán nào, nên bản demo chỉ dùng dữ liệu giả lập. Gắn tài khoản người bán là hướng phát triển tiếp, chưa làm.
- Không có sổ giao dịch thì SoiBill gần như không nhận ra bill sửa (0/54 ca bill sửa số tiền được nhận ra); kết luận mạnh nhất cần sổ.
- Trên tập test 668 bill, chạy một lần: bill thật có sổ ra "Đã nhận tiền" 363/363, bill sửa số tiền có sổ bị đánh dấu 54/54, bill giả không có trong sổ ra "Đã nhận tiền" 0 ca. Các chỉ số **chưa đạt mục tiêu** được ghi thẳng: độ trễ p95 đọc bill 3,7 giây (mục tiêu 2,5 giây); đọc đúng tên người gửi và người nhận 85,1% và 83,7% (Ngân hàng Lúa 78,4% và 76,4%); với 30 ca chèn lệnh vào ảnh, kết luận không đổi 30/30 nhưng giữ nguyên cả chín trường chỉ 18/30.
- Pháp y ảnh là bằng chứng bổ sung, không đổi kết luận: trên các bill mẫu mô hình không tách được bill thật khỏi bill sửa.
- Đăng nhập chuyên viên ở mức demo: không có khóa tài khoản sau nhiều lần sai, không phân quyền, không đặt lại mật khẩu trên giao diện.

## Giấy phép dữ liệu

AIForge-Doc, DocTamper và TruFor chỉ dùng cho nghiên cứu, phi thương mại. SoiBill-VN chỉ dùng thương hiệu giả lập (Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa), không dùng logo hay tên ngân hàng thật.
