// Officer console ("Bảng chuyên viên"): sample queue, filters, search and CSV export.
//
// Everything here is ILLUSTRATIVE. The system has no route that lists flagged checks, and the image
// forensics model is not deployed, so the queue is a fixed sample (fictional shops, fictional brand) and
// the forensics column says it did not run. No score is invented.
import { formatVnd } from "./amount";

export type QueueVerdict = "edited" | "not_found";
export type LedgerKind = "mismatch" | "absent" | "no_ledger";
export type Tone = "ok" | "bad" | "warn" | "none";

export interface LayerLine {
  title: string;
  text: string;
  tone: Tone;
}

export interface QueueItem {
  checkId: string;
  time: string;
  shop: string;
  amount: number;
  ledger: LedgerKind;
  /** Result of the template-consistency layer, e.g. "Đạt 11/11". */
  template: string;
  verdict: QueueVerdict;
  txn: string;
  date: string;
  summary: string;
  layers: LayerLine[];
}

export type Filter = "all" | "edited" | "not_found" | "no_ledger";

export const LEDGER_LABEL: Record<LedgerKind, string> = {
  mismatch: "Lệch số tiền",
  absent: "Không có trong sổ",
  no_ledger: "Không có sổ",
};

export const VERDICT_LABEL: Record<QueueVerdict, string> = {
  edited: "Dấu hiệu sửa",
  not_found: "Chưa thấy tiền",
};

const NOT_RUN: LayerLine = { title: "Kiểm tra ảnh theo vùng", text: "Chưa chạy trong sản phẩm", tone: "none" };

export const SAMPLE_QUEUE: readonly QueueItem[] = [
  {
    checkId: "chk_20261129_0001", time: "14:02", shop: "Vải Cô Hạnh", amount: 500000, ledger: "mismatch",
    template: "Đạt 11/11", verdict: "edited", txn: "VM26112900417", date: "29/11/2026",
    summary: "Mã giao dịch có trong sổ nhưng sổ ghi 50.000 đ, ảnh ghi 500.000 đ. Số trong sổ mới là số tiền nhận.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Sổ 50.000 · ảnh 500.000", tone: "bad" },
      { title: "Nhất quán mẫu", text: "Đạt 11/11 luật", tone: "ok" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Luật cứng: lệch số tiền với sổ", tone: "none" },
    ],
  },
  {
    checkId: "chk_20261129_0002", time: "13:41", shop: "Vải Cô Hạnh", amount: 1800000, ledger: "absent",
    template: "Đạt 11/11", verdict: "not_found", txn: "VM26112900398", date: "29/11/2026",
    summary: "Ảnh đầy đủ nhưng sổ không có giao dịch này. Người bán chưa nên giao hàng.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Không có mã giao dịch trong sổ", tone: "warn" },
      { title: "Nhất quán mẫu", text: "Đạt 11/11 luật", tone: "ok" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Chưa thấy tiền trong sổ", tone: "none" },
    ],
  },
  {
    checkId: "chk_20261129_0003", time: "13:20", shop: "Điện thoại Minh Phát", amount: 7490000, ledger: "absent",
    template: "Đạt 11/11", verdict: "not_found", txn: "VM26112900371", date: "29/11/2026",
    summary: "Sổ không có giao dịch này. Cần chờ tiền về sổ hoặc hỏi lại khách.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Không có mã giao dịch trong sổ", tone: "warn" },
      { title: "Nhất quán mẫu", text: "Đạt 11/11 luật", tone: "ok" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Chưa thấy tiền trong sổ", tone: "none" },
    ],
  },
  {
    checkId: "chk_20261129_0004", time: "12:58", shop: "Bánh mì Ba Lan", amount: 350000, ledger: "no_ledger",
    template: "Lệch 2 luật", verdict: "edited", txn: "VM26112900342", date: "29/11/2026",
    summary: "Cửa hàng chưa liên kết sổ, nên chỉ có kiểm tra mẫu: dòng chân bill khác mẫu. Chưa đủ để kết luận, cần chuyên viên xem.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Chưa liên kết sổ, không đối soát được", tone: "none" },
      { title: "Nhất quán mẫu", text: "Lệch 2 luật: dòng chân bill lạ", tone: "bad" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Dấu hiệu từ kiểm tra mẫu", tone: "none" },
    ],
  },
  {
    checkId: "chk_20261129_0005", time: "12:31", shop: "Mỹ phẩm An Nhiên", amount: 2150000, ledger: "absent",
    template: "Đạt 11/11", verdict: "not_found", txn: "VM26112900310", date: "29/11/2026",
    summary: "Sổ không có giao dịch này.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Không có mã giao dịch trong sổ", tone: "warn" },
      { title: "Nhất quán mẫu", text: "Đạt 11/11 luật", tone: "ok" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Chưa thấy tiền trong sổ", tone: "none" },
    ],
  },
  {
    checkId: "chk_20261129_0006", time: "11:47", shop: "Điện thoại Minh Phát", amount: 12990000, ledger: "absent",
    template: "Đạt 11/11", verdict: "not_found", txn: "VM26112900288", date: "29/11/2026",
    summary: "Sổ không có giao dịch này.",
    layers: [
      { title: "Đọc bill", text: "9/9 trường, không giá trị bịa", tone: "ok" },
      { title: "Đối soát sổ", text: "Không có mã giao dịch trong sổ", tone: "warn" },
      { title: "Nhất quán mẫu", text: "Đạt 11/11 luật", tone: "ok" },
      NOT_RUN,
      { title: "Trộn bằng chứng", text: "Chưa thấy tiền trong sổ", tone: "none" },
    ],
  },
];

export interface Cluster {
  name: string;
  since: string;
  text: string;
  images: number;
  shops: number;
}

export const SAMPLE_CLUSTERS: readonly Cluster[] = [
  { name: "Cụm A", since: "27/11", text: "Mẫu Ngân hàng Lúa bản bố cục lạ, phông thay thế ở dòng số tiền", images: 14, shops: 5 },
  { name: "Cụm B", since: "28/11", text: "Dòng chân trang chứa tên miền lạ, mã giao dịch sai định dạng", images: 9, shops: 3 },
  { name: "Cụm C", since: "29/11", text: "Số tiền sửa bằng công cụ AI trên bill Ví Mẫu, cùng kiểu vân nhiễu", images: 4, shops: 4 },
];

export function matchesFilter(item: QueueItem, filter: Filter): boolean {
  if (filter === "all") return true;
  if (filter === "no_ledger") return item.ledger === "no_ledger";
  return item.verdict === filter;
}

export function countByFilter(items: readonly QueueItem[]): Record<Filter, number> {
  const out: Record<Filter, number> = { all: items.length, edited: 0, not_found: 0, no_ledger: 0 };
  for (const it of items) {
    if (it.verdict === "edited") out.edited += 1;
    if (it.verdict === "not_found") out.not_found += 1;
    if (it.ledger === "no_ledger") out.no_ledger += 1;
  }
  return out;
}

function fold(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").toLowerCase();
}

/** Items that pass the filter and whose shop or check id contains the query (accents ignored). */
export function visibleItems(items: readonly QueueItem[], filter: Filter, query: string): QueueItem[] {
  const q = fold(query.trim());
  return items.filter(
    (it) => matchesFilter(it, filter) && (q === "" || fold(it.shop).includes(q) || fold(it.checkId).includes(q)),
  );
}

function csvCell(v: string): string {
  return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

/** CSV of the rows given, header first. No name or account number is in the sample, and none is added. */
export function toCsv(items: readonly QueueItem[]): string {
  const head = ["Mã kiểm tra", "Thời gian", "Cửa hàng", "Số tiền", "Đối soát", "Nhất quán mẫu", "Kết luận"];
  const rows = items.map((it) => [
    it.checkId, `${it.time} ${it.date}`, it.shop, formatVnd(it.amount), LEDGER_LABEL[it.ledger], it.template,
    VERDICT_LABEL[it.verdict],
  ]);
  return [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\n") + "\n";
}

export type Decision = "confirmed" | "rejected";
export const DECISION_LABEL: Record<Decision, string> = {
  confirmed: "Đã xác nhận có sửa",
  rejected: "Đã xác nhận không phải sửa",
};
