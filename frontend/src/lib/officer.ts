// Officer console helpers: filters, search, labels and CSV export over the rows the API returns.
// Nothing here is sample data; the queue comes from the stored checks (GET /officer/queue).
import type { Decision, QueueRow } from "../api/officerApi";
import { formatVnd, parseAmount } from "./amount";
import { formatDateTime } from "./datetime";
import { shortTime } from "./history";
import { verdictLabel } from "./status";

export type Filter = "all" | "open" | "edited" | "not_found" | "no_ledger";

export const FILTER_LABEL: Record<Filter, string> = {
  all: "Tất cả",
  open: "Chưa xử lý",
  edited: "Dấu hiệu chỉnh sửa",
  not_found: "Chưa thấy tiền",
  no_ledger: "Không có sổ",
};
export const FILTER_ORDER: Filter[] = ["all", "open", "edited", "not_found", "no_ledger"];

export const DECISION_LABEL: Record<Decision, string> = {
  confirmed: "Đã xác nhận có chỉnh sửa",
  rejected: "Đã xác nhận không phải chỉnh sửa",
};

export function ledgerLabel(status: string | null, mismatched: string[] = []): string {
  switch (status) {
    case "match": return "Khớp sổ";
    case "mismatch": return mismatched.includes("amount_vnd") ? "Lệch số tiền" : "Lệch dữ liệu";
    case "not_found": return "Không có trong sổ";
    case "ambiguous": return "Nhiều dòng giống";
    case "no_ledger": return "Không có sổ";
    case "unavailable": return "Sổ chưa trả lời";
    default: return "—";
  }
}

export function forensicsLabel(row: Pick<QueueRow, "forensics_state" | "forensics_above">): string {
  if (row.forensics_state === "DONE") return row.forensics_above ? "Vượt ngưỡng" : "Chưa vượt ngưỡng";
  if (row.forensics_state === "FAILED") return "Chưa kiểm tra được";
  return "Chưa chạy";
}

export function consistencyLabel(row: Pick<QueueRow, "consistency_passed" | "consistency_applicable">): string {
  const { consistency_passed: p, consistency_applicable: n } = row;
  if (p === null || n === null || n === 0) return "—";
  return p >= n ? `Đạt ${p}/${n}` : `Lệch ${n - p}/${n} luật`;
}

export function matchesFilter(row: QueueRow, filter: Filter): boolean {
  switch (filter) {
    case "all": return true;
    case "open": return row.decision === null;
    case "edited": return row.verdict === "TAMPERED_SUSPECTED";
    case "not_found": return row.verdict === "NOT_FOUND";
    case "no_ledger": return row.ledger_status === "no_ledger";
  }
}

export function countByFilter(rows: readonly QueueRow[]): Record<Filter, number> {
  const out = { all: 0, open: 0, edited: 0, not_found: 0, no_ledger: 0 } as Record<Filter, number>;
  for (const f of FILTER_ORDER) out[f] = rows.filter((r) => matchesFilter(r, f)).length;
  return out;
}

function fold(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").toLowerCase();
}

/** Rows that pass the filter and whose check id or seller reference contains the query (accents ignored). */
export function visibleRows(rows: readonly QueueRow[], filter: Filter, query: string): QueueRow[] {
  const q = fold(query.trim());
  return rows.filter(
    (r) => matchesFilter(r, filter) && (q === "" || fold(r.check_id).includes(q) || fold(r.seller_ref ?? "").includes(q)),
  );
}

function cell(v: string): string {
  return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

/** CSV of the rows given, header first. No name, account number or image is in a row, and none is added. */
export function toCsv(rows: readonly QueueRow[]): string {
  const head = ["Mã lượt soi", "Thời gian", "Cửa hàng (mã rút gọn)", "Số tiền", "Đối soát", "Nhất quán mẫu", "Pháp y", "Kết luận", "Xử lý", "Người xử lý"];
  const body = rows.map((r) => [
    r.check_id, shortTime(r.created_at), r.seller_ref ?? "", r.amount_vnd === null ? "" : formatVnd(r.amount_vnd),
    ledgerLabel(r.ledger_status, r.ledger_mismatched), consistencyLabel(r), forensicsLabel(r), verdictLabel(r),
    r.decision ? DECISION_LABEL[r.decision] : "Chưa xử lý", r.decided_by ?? "",
  ]);
  return [head, ...body].map((line) => line.map(cell).join(",")).join("\n") + "\n";
}

export const PAGE_SIZE = 10;

/** One page of rows. The page number is clamped, so a filter that shrinks the list never leaves an empty page. */
export function pageOf<T>(rows: readonly T[], page: number, size: number = PAGE_SIZE): { items: T[]; page: number; pages: number } {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const at = Math.min(Math.max(1, Math.floor(page) || 1), pages);
  return { items: rows.slice((at - 1) * size, at * size), page: at, pages };
}

export type SortKey = "time" | "amount";
export interface Sort {
  key: SortKey;
  dir: "asc" | "desc";
}
export const DEFAULT_SORT: Sort = { key: "time", dir: "desc" };

/** A sorted copy. A row with no amount goes last either way; ties keep the newest first. */
export function sortRows(rows: readonly QueueRow[], sort: Sort): QueueRow[] {
  const sign = sort.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (sort.key === "amount") {
      if (a.amount_vnd === null && b.amount_vnd === null) return b.created_at.localeCompare(a.created_at);
      if (a.amount_vnd === null) return 1;
      if (b.amount_vnd === null) return -1;
      const by = (a.amount_vnd - b.amount_vnd) * sign;
      return by !== 0 ? by : b.created_at.localeCompare(a.created_at);
    }
    return a.created_at.localeCompare(b.created_at) * sign;
  });
}

export interface Progress {
  total: number;
  done: number;
  open: number;
  percent: number;
}

/** How much of the queue has a decision. An empty queue is 0 percent, not a division by zero. */
export function progress(rows: readonly QueueRow[]): Progress {
  const done = rows.filter((r) => r.decision !== null).length;
  return { total: rows.length, done, open: rows.length - done, percent: rows.length === 0 ? 0 : Math.round((done / rows.length) * 100) };
}

/** The next row without a decision after `id` in the list as shown; if none follows, the first one before it. */
export function nextOpenId(shown: readonly QueueRow[], id: string): string | null {
  const at = shown.findIndex((r) => r.check_id === id);
  const after = shown.slice(at + 1).find((r) => r.decision === null && r.check_id !== id);
  if (after) return after.check_id;
  const before = shown.slice(0, Math.max(at, 0)).find((r) => r.decision === null && r.check_id !== id);
  return before ? before.check_id : null;
}

/** Kind of forensics label for the badge: only the three states the screen tells apart. */
export function forensicsKind(row: Pick<QueueRow, "forensics_state" | "forensics_above">): "above" | "below" | "none" {
  if (row.forensics_state === "DONE") return row.forensics_above ? "above" : "below";
  return "none";
}

/** Short id for the table: chk_20261201_0013 becomes 1201-0013. The full id stays in the tooltip and the detail. */
export function shortId(id: string): string {
  const m = /^chk_\d{4}(\d{2})(\d{2})_(\d+)$/.exec(id);
  return m ? `${m[1]}${m[2]}-${m[3]}` : id;
}

const VERDICT_SHORT: Record<string, string> = {
  RECEIVED: "Đã nhận tiền",
  NOT_FOUND: "Chưa thấy tiền",
  TAMPERED_SUSPECTED: "Nghi chỉnh sửa",
};

/** The verdict in few words for a narrow column. The full sentence stays in the tooltip and the detail. */
export function verdictShort(row: Pick<QueueRow, "verdict" | "verdict_vi">): string {
  return VERDICT_SHORT[row.verdict] ?? verdictLabel(row);
}

/** A field value for the detail panel: an amount with dots, a time as "22:44:00 · 28/11/2026", anything else as is. */
export function fieldValue(name: string, value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  if (name === "amount_vnd") {
    const n = parseAmount(value);
    return n === null ? value : formatVnd(n);
  }
  if (name === "datetime") return formatDateTime(value);
  return value;
}
