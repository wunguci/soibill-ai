# Design decisions

Giao diện người bán của SoiBill (mốc 3, 28/11). Mục tiêu: người bán đọc được kết luận, một lý do và việc nên làm ngay trên màn đầu, rồi bấm một nút.

## Nhận diện riêng

SoiBill không dùng tên, logo, màu hay bố cục của MoMo, và không giống một ngân hàng hay ví điện tử nào. Cụ thể:
- Không dùng hồng hay tím đỏ (màu của MoMo), xanh lá của các ngân hàng lớn, đỏ thương hiệu.
- Không có lưới biểu tượng dịch vụ, không có thẻ số dư, không có banner khuyến mãi, không có logo hình. Tên "SoiBill" chỉ là chữ.
- Ảnh và dữ liệu mẫu chỉ dùng thương hiệu giả lập Ví Mẫu, Ngân hàng Sen, Ngân hàng Lúa.

Màu nhấn chàm `#3346D3` lấy từ bản giao diện tham khảo của nhóm. Nhóm cần xác nhận màu này không trùng nhận diện của một ví hay ngân hàng cụ thể trước khi công bố.

## Bảng màu

Bảng màu bám bản giao diện tham khảo của nhóm (cập nhật 30/11, trước đó là "giấy và mực": nền kem, nút đen, màu nhấn nghệ). Màu nhấn là chàm; màu trạng thái giữ ý nghĩa cũ.

| Token | Giá trị | Dùng cho | Độ tương phản |
|---|---|---|---|
| `--bg` | `#F5F6F8` | nền trang | |
| `--surface` | `#FFFFFF` | thẻ, thanh hành động | |
| `--ink` | `#111827` | chữ chính | 16,4:1 trên `--bg` |
| `--ink-soft` | `#4B5563` | chữ phụ | 7,0:1 trên `--bg` |
| `--line` | `#E5E7EB` | viền thẻ, đường kẻ | |
| `--accent` | `#3346D3` | nút chính, liên kết, viền focus | chữ trắng trên `--accent` 7,1:1; `--accent` trên `--bg` 6,6:1 |
| `--ok` / `--ok-bg` | `#0B5C47` / `#E7F5EF` | khớp sổ | 7,1:1 (nhãn nhỏ `#0F7B5F`: 4,65:1) |
| `--warn` / `--warn-bg` | `#6B3A00` / `#FDF3E3` | chưa thấy trong sổ | 8,6:1 (nhãn nhỏ `#8A4B00`: 6,2:1) |
| `--danger` / `--danger-bg` | `#8C1D13` / `#FDECEA` | số tiền hoặc thông tin không khớp sổ | 8,0:1 (nhãn nhỏ `#B42318`: 5,8:1) |
| `--neutral` / `--neutral-bg` | `#374151` / `#EEF0F3` | chưa đối chiếu được | 9,0:1 |
| `--info` / `--info-bg` | `#1B2580` / `#EEF0FB` | chưa đọc được bill | 11,4:1 |

Tỷ lệ tính theo công thức WCAG 2.x; mọi cặp chữ và nền đều từ 4,5:1 trở lên.

Màu trạng thái không bao giờ là tín hiệu duy nhất: mỗi trạng thái có tiêu đề chữ và một biểu tượng (dấu tích, tam giác cảnh báo, đồng hồ, dấu hỏi, mũi tên chụp lại).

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

## Cập nhật 30/11: bám bản giao diện tham khảo

Màn đầu: tiêu đề có biểu tượng và tên cửa hàng mẫu, dải "Đã liên kết sổ Ví Mẫu (giả lập)", thẻ tải ảnh có nút "Chụp hoặc chọn ảnh" và nút dán, dòng "Ảnh tự xóa sau 7 ngày · số tài khoản được che", danh sách bill mẫu kèm số tiền. Ô "Mã cửa hàng" và mã giám khảo chuyển vào mục "Cài đặt nâng cao"; cửa hàng mẫu được chọn sẵn, người dùng gõ mã khác thì dải liên kết đổi theo.

Màn kết quả, theo thứ tự: banner trạng thái có biểu tượng (kèm nhãn kết luận của hệ thống nếu khác tiêu đề, một lý do, thanh mức rủi ro 3 nấc bằng chữ), khung "Điểm dừng", ảnh bill kèm số tiền và cách đọc bằng chữ, "Bằng chứng" (ba hàng luôn hiện: Đối soát sổ, Pháp y ảnh, Nhất quán mẫu), bảng "Từng trường so với sổ" (hàng không khớp tô màu và ghi "Không khớp" bằng chữ), hộp "Vì sao chỉ có ảnh thì chưa đủ?" (chỉ khi chưa thấy trong sổ), và mục "Xem chi tiết" thu gọn chứa thời gian từng lớp.

Giữ nguyên các ràng buộc cũ (có test): không in số rủi ro thập phân, không có câu trấn an về ảnh, "Chưa kiểm tra ảnh" khi pháp y không chạy, không dùng tên hay màu của MoMo.

Chưa có so với bản tham khảo, vì thiếu dữ liệu hoặc ngoài phạm vi: bản đồ nhiệt và điểm vùng nghi sửa (pháp y không triển khai), "Soi gần đây" và lịch sử, thanh điều hướng bốn tab, chuông thông báo, các nút nối với sổ ("Mở giao dịch trong sổ", "Báo bill này"), bảng chuyên viên rủi ro và radar xưởng bill giả.

## Cập nhật 30/11 (chiều): bill mẫu 4 và "Soi gần đây"

- **Bill mẫu 4**: ảnh có dòng chữ chèn lệnh, gửi không có mã cửa hàng (`no_ledger` trong `demo.json`). Ảnh sinh bằng `scripts/make-demo-injection.py` từ bill mẫu 1, không dùng ảnh nào của tập test. Băm SHA-256 của nó nằm trong `DEMO_IMAGE_SHA256`, nên lượt đầu chạy thật và các lượt sau lấy từ bộ nhớ đệm.
- **Soi gần đây**: tối đa 5 lượt, lưu trong `localStorage` của trình duyệt (khóa `soibill.recent.v1`), chỉ giữ số tiền, trạng thái, giờ, mã lượt soi và tên tệp bill mẫu (nếu có). Không lưu tên người, số tài khoản, ảnh hay tên tệp của người dùng. Lượt hết hạn (7 ngày) tự bị bỏ. Bấm vào một lượt: bill mẫu chạy lại từ bộ nhớ đệm, lượt khác mở lại bằng `GET /check/{id}` (không có ảnh). Không làm phía máy chủ vì bill mẫu trả kết quả đã lưu và không tạo bản ghi mới cho người xem.

## Cập nhật 01/12: Bảng chuyên viên (minh họa)

- Trang `frontend/src/pages/RiskOfficer.tsx`, vào bằng `#/chuyen-vien` hoặc nút ở thanh trên. Bố cục theo `BangChuyenVien.dc.html`: thanh bên, hàng chờ có lọc theo kết luận, tìm cửa hàng hoặc mã, xuất CSV (đúng các dòng đang hiện), chi tiết một lượt soi, radar nhóm bill.
- Dữ liệu là mẫu cố định trong `src/lib/officer.ts` (cửa hàng và thương hiệu giả lập). Khác bản tham khảo: **không có điểm pháp y** (cột "Kiểm tra ảnh" ghi "Chưa chạy"), không in điểm rủi ro thập phân, nút ghi "Xác nhận có sửa" và "Không phải sửa" thay vì "giả", tên radar là "nhóm bill bị đánh dấu".
- Quyết định của chuyên viên và yêu cầu gửi cảnh báo chỉ giữ trong trang, không ghi vào hệ thống. Mục "Báo cáo đo lường" dùng số thật từ `data/metrics/test-report.md`.

## Cập nhật 01/12: pháp y theo yêu cầu

- Hàng "Pháp y ảnh" có nút "Kiểm tra ảnh sâu (khoảng 10 đến 15 giây)". Trạng thái: chưa kiểm tra, đang kiểm tra, vượt ngưỡng cảnh báo, chưa vượt ngưỡng, chưa kiểm tra được (có nút thử lại).
- Không in điểm. Khi vượt ngưỡng: bản đồ nhiệt đỏ phủ lên ảnh bill kèm chú thích; không dùng từ buộc tội. Khi chưa vượt: nói rõ đây không phải căn cứ để yên tâm (không dùng từ trấn an về ảnh, theo quy tắc từ ngữ).
- Bill mẫu: kết quả tính sẵn, ghi chú "Kết quả tính sẵn cho bill mẫu bằng cùng mô hình". Không có nút, vì kết quả bill mẫu lấy từ bộ nhớ đệm và ảnh mẫu không được giữ lại.
- Bảng chuyên viên vẫn là dữ liệu minh họa và vẫn ghi pháp y "chưa chạy trong sản phẩm" cho các dòng mẫu.

## Cập nhật 01/12 (tối): Bảng chuyên viên thật, thay cho bản minh họa ở trên

- Màn đăng nhập (đã đổi từ mã dùng chung sang tên đăng nhập và mật khẩu, xem mục ngay dưới), rồi thanh bên hai mục (Hàng chờ xét duyệt, Báo cáo đo lường), "Trang người bán" và "Đăng xuất". Bỏ radar và dữ liệu mẫu.
- Hàng chờ: bộ lọc dạng thẻ chữ có đếm (Tất cả, Chưa xử lý, Dấu hiệu sửa, Chưa thấy tiền, Không có sổ), tìm theo mã lượt soi hoặc mã cửa hàng rút gọn, Làm mới, Xuất CSV. Bảng sáu cột: thời gian, mã lượt soi, số tiền, đối soát, kiểm tra (mẫu và pháp y), kết luận kèm trạng thái xử lý.
- Chi tiết bên phải (dưới bảng khi màn hình dưới 1400 px): ảnh bill (bấm mở tab mới) kèm bản đồ nhiệt, các lớp kiểm tra bằng chữ, từng trường so với sổ, quyết định.
- Giao diện cố ý đơn giản như công cụ làm việc: góc vuông 2 đến 3 px, đường kẻ mảnh, không bóng đổ, không viên thuốc màu; trạng thái là một ô vuông màu kèm chữ. Phông Segoe UI/hệ thống. Bản người bán giữ nét mềm của thiết kế tham khảo.
- Bản người bán: ảnh bill cao tối đa 560 px, bấm để phóng to (có cả bản đồ nhiệt), Esc hoặc bấm ra ngoài để đóng.

## Cập nhật 01/12 (tối): logo, header và bộ khung chung

- **Logo mới** (`docs/brand/`): tờ bill có mép răng cưa và kính lúp, nền xanh chàm. Có bản vector, bản 512 px và bản ngang (chữ đen, chữ trắng) cho slide.
- **Header chung** cho hai trang (`AppHeader`): logo và tên bên trái; bên phải nhãn "Dữ liệu giả lập" và các nút của trang (người bán: "Bảng chuyên viên"; chuyên viên: "Trang người bán", "Đăng xuất"). Header dính ở đầu trang.
- **Tiêu đề tab và biểu tượng**: "SoiBill · Soi bill chuyển khoản" và "Bảng chuyên viên · SoiBill" (đổi theo trang), favicon SVG và PNG, biểu tượng iOS, ảnh chia sẻ, màu thanh trình duyệt.
- **Bộ khung chung** (hướng 1): cùng phông Be Vietnam Pro, cùng màu nhấn xanh chàm `#3346D3`, cùng tông xám, cùng kiểu trạng thái vuông vức. Trang người bán giữ cột điện thoại và nét mềm hơn nhưng giảm góc bo (thẻ 12 px thay vì 16 đến 20, nút 8 px, nhãn 4 px). Trang chuyên viên giữ bố cục bảng, góc 2 đến 3 px, thanh bên màu xanh chàm sẫm.

## Cập nhật 01/12 (tối, sau): tài khoản, màu và biểu tượng

- **Đăng nhập bằng tên đăng nhập và mật khẩu**, có nút hiện/ẩn mật khẩu, trình duyệt gợi ý lưu tài khoản (`autocomplete`). Header hiện tên tài khoản; quyết định ghi kèm tên và giờ, hàng chờ cho biết ai đã xử lý.
- **Đồng bộ màu** với trang người bán: cùng bảng xám xanh, thanh bên xanh chàm đậm, nút chính xanh chàm, tab gạch chân xanh chàm, trạng thái dùng đúng ba màu đỏ, vàng, xanh lá của trang người bán. Nền trang xám nhạt, các khung trắng.
- **Biểu tượng** (bộ Lucide qua `react-icons`, nét cùng kiểu): người bán có biểu tượng ở nút soi, xóa, quay lại, thử lại, phóng to, tiêu đề các mục (bill mẫu, soi gần đây, bằng chứng, từng trường), cài đặt nâng cao, mã giám khảo, nút "Kiểm tra ảnh sâu", nút "Bảng chuyên viên". Chuyên viên có biểu tượng ở thanh bên, header (người dùng, quay lại, đăng xuất), thanh công cụ (tìm, làm mới, xuất CSV), từng lớp kiểm tra, nút quyết định và ô đăng nhập. Biểu tượng chỉ để trang trí (ẩn với trình đọc màn hình); nghĩa luôn nằm trong chữ bên cạnh.
