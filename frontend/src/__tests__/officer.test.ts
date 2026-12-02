import { describe, expect, it } from "vitest";
import type { QueueRow } from "../api/officerApi";
import {
  consistencyLabel, countByFilter, forensicsLabel, ledgerLabel, toCsv, visibleRows,
} from "../lib/officer";

function row(over: Partial<QueueRow> = {}): QueueRow {
  return {
    check_id: "chk_20261201_0001", created_at: "2026-12-01T14:02:11+07:00", amount_vnd: 500000,
    verdict: "TAMPERED_SUSPECTED", verdict_vi: "Ảnh có dấu hiệu sửa", ledger_status: "mismatch",
    ledger_mismatched: ["amount_vnd"], consistency_passed: 11, consistency_applicable: 11,
    forensics_state: "SKIPPED", forensics_above: null, seller_ref: "a1b2c3", decision: null, decided_by: null, ...over,
  };
}

const ROWS: QueueRow[] = [
  row(),
  row({ check_id: "chk_20261201_0002", verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền", ledger_status: "not_found", ledger_mismatched: [], decision: "rejected", seller_ref: "ffeedd", decided_by: "lethu" }),
  row({ check_id: "chk_20261201_0003", verdict: "NOT_FOUND", verdict_vi: "Chưa đối chiếu được", ledger_status: "no_ledger", ledger_mismatched: [], seller_ref: null, consistency_passed: 9, consistency_applicable: 11 }),
];

describe("officer rows", () => {
  it("counts per filter, including the ones still open", () => {
    expect(countByFilter(ROWS)).toEqual({ all: 3, open: 2, edited: 1, not_found: 2, no_ledger: 1 });
  });

  it("filters and searches by check id or seller reference, ignoring case", () => {
    expect(visibleRows(ROWS, "open", "")).toHaveLength(2);
    expect(visibleRows(ROWS, "all", "0002").map((r) => r.check_id)).toEqual(["chk_20261201_0002"]);
    expect(visibleRows(ROWS, "all", "FFEE").map((r) => r.check_id)).toEqual(["chk_20261201_0002"]);
    expect(visibleRows(ROWS, "edited", "0002")).toEqual([]);
    expect(visibleRows([], "all", "")).toEqual([]);
  });

  it("names the ledger state in words", () => {
    expect(ledgerLabel("mismatch", ["amount_vnd"])).toBe("Lệch số tiền");
    expect(ledgerLabel("not_found")).toBe("Không có trong sổ");
    expect(ledgerLabel("no_ledger")).toBe("Không có sổ");
    expect(ledgerLabel(null)).toBe("—");
  });

  it("says what the image check did, without a number", () => {
    expect(forensicsLabel(row())).toBe("Chưa chạy");
    expect(forensicsLabel(row({ forensics_state: "DONE", forensics_above: true }))).toBe("Vượt ngưỡng");
    expect(forensicsLabel(row({ forensics_state: "DONE", forensics_above: false }))).toBe("Chưa vượt ngưỡng");
    expect(forensicsLabel(row({ forensics_state: "FAILED" }))).toBe("Chưa kiểm tra được");
  });

  it("shows the template rules that did not pass", () => {
    expect(consistencyLabel(ROWS[0])).toBe("Đạt 11/11");
    expect(consistencyLabel(ROWS[2])).toBe("Lệch 2/11 luật");
    expect(consistencyLabel(row({ consistency_applicable: 0 }))).toBe("—");
  });

  it("exports the rows given, header first, with no personal data", () => {
    const csv = toCsv(visibleRows(ROWS, "open", ""));
    const lines = csv.trim().split("\n");
    expect(lines[0]).toBe("Mã lượt soi,Thời gian,Cửa hàng (mã rút gọn),Số tiền,Đối soát,Nhất quán mẫu,Pháp y,Kết luận,Xử lý,Người xử lý");
    expect(lines).toHaveLength(3);
    expect(lines[1]).toContain("500.000 đ");
    expect(lines[1]).toContain("14:02 · 01/12");
    expect(toCsv([ROWS[1]]).trim().split("\n")[1].endsWith(",lethu")).toBe(true);
  });
});

import { pageOf } from "../lib/officer";

describe("pageOf", () => {
  const rows = Array.from({ length: 23 }, (_, i) => i);
  it("cuts pages of ten and clamps the page number", () => {
    expect(pageOf(rows, 1).items).toHaveLength(10);
    expect(pageOf(rows, 3)).toMatchObject({ page: 3, pages: 3, items: [20, 21, 22] });
    expect(pageOf(rows, 99).page).toBe(3);
    expect(pageOf(rows, 0).page).toBe(1);
    expect(pageOf([], 5)).toEqual({ items: [], page: 1, pages: 1 });
  });
});

import { sortRows } from "../lib/officer";

describe("sortRows", () => {
  const mk = (id: string, at: string, amount: number | null) => ({ ...ROWS[0], check_id: id, created_at: at, amount_vnd: amount });
  const rows = [mk("a", "2026-12-01T10:00:00Z", 50000), mk("b", "2026-12-01T12:00:00Z", null), mk("c", "2026-12-01T11:00:00Z", 90000)];
  it("sorts by time, newest first by default direction", () => {
    expect(sortRows(rows, { key: "time", dir: "desc" }).map((r) => r.check_id)).toEqual(["b", "c", "a"]);
    expect(sortRows(rows, { key: "time", dir: "asc" }).map((r) => r.check_id)).toEqual(["a", "c", "b"]);
  });
  it("sorts by amount and puts a missing amount last in both directions", () => {
    expect(sortRows(rows, { key: "amount", dir: "desc" }).map((r) => r.check_id)).toEqual(["c", "a", "b"]);
    expect(sortRows(rows, { key: "amount", dir: "asc" }).map((r) => r.check_id)).toEqual(["a", "c", "b"]);
  });
  it("does not change the list it is given", () => {
    const before = rows.map((r) => r.check_id);
    sortRows(rows, { key: "amount", dir: "asc" });
    expect(rows.map((r) => r.check_id)).toEqual(before);
  });
});

import { forensicsKind, nextOpenId, progress } from "../lib/officer";

describe("progress, next open row, forensics kind", () => {
  const mk = (id: string, decision: "confirmed" | "rejected" | null) => ({ ...ROWS[0], check_id: id, decision });
  const rows = [mk("a", "confirmed"), mk("b", null), mk("c", null), mk("d", "rejected")];
  it("counts the rows with a decision", () => {
    expect(progress(rows)).toEqual({ total: 4, done: 2, open: 2, percent: 50 });
    expect(progress([])).toEqual({ total: 0, done: 0, open: 0, percent: 0 });
  });
  it("finds the next open row after this one, then wraps to the one before", () => {
    expect(nextOpenId(rows, "a")).toBe("b");
    expect(nextOpenId(rows, "b")).toBe("c");
    expect(nextOpenId(rows, "d")).toBe("b");
    expect(nextOpenId([mk("a", "confirmed")], "a")).toBeNull();
    expect(nextOpenId(rows, "missing")).toBe("b");
  });
  it("tells forensics apart as above, below or none", () => {
    expect(forensicsKind({ forensics_state: "DONE", forensics_above: true })).toBe("above");
    expect(forensicsKind({ forensics_state: "DONE", forensics_above: false })).toBe("below");
    expect(forensicsKind({ forensics_state: "SKIPPED", forensics_above: null })).toBe("none");
  });
});

import { shortId, verdictShort } from "../lib/officer";

describe("short labels for the table", () => {
  it("cuts the check id to month, day and number, and leaves other ids alone", () => {
    expect(shortId("chk_20261201_0013")).toBe("1201-0013");
    expect(shortId("khac")).toBe("khac");
  });
  it("uses a few words for the known verdicts and the full text for the rest", () => {
    expect(verdictShort({ verdict: "NOT_FOUND", verdict_vi: "x" })).toBe("Chưa thấy tiền");
    expect(verdictShort({ verdict: "TAMPERED_SUSPECTED", verdict_vi: "x" })).toBe("Nghi chỉnh sửa");
    expect(verdictShort({ verdict: "SOMETHING", verdict_vi: "Câu đầy đủ" })).toBe("Câu đầy đủ");
  });
});

import { fieldValue } from "../lib/officer";

describe("fieldValue", () => {
  it("shows an amount with dots and a time in the reading order, and a dash when empty", () => {
    expect(fieldValue("amount_vnd", "132000")).toBe("132.000 đ");
    expect(fieldValue("amount_vnd", "1.250.000 đ")).toBe("1.250.000 đ");
    expect(fieldValue("amount_vnd", "khong co")).toBe("khong co");
    expect(fieldValue("datetime", "2026-11-28T22:44:00+07:00")).toBe("22:44:00 · 28/11/2026");
    expect(fieldValue("txn_id", "VM26112851136")).toBe("VM26112851136");
    expect(fieldValue("txn_id", null)).toBe("—");
    expect(fieldValue("txn_id", "")).toBe("—");
  });
});
