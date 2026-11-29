import { describe, expect, it } from "vitest";
import { deriveStatus, forensicsText, riskText, secondsText } from "../lib/status";
import { makeResult } from "./fixtures";

const ledger = (status: string, mismatched: string[] = []) => ({
  ...makeResult().ledger, status: status as never, mismatched_fields: mismatched,
});

describe("deriveStatus: five states from verdict, ledger.status and flags", () => {
  it("matched", () => {
    const s = deriveStatus(makeResult());
    expect(s.key).toBe("matched");
    expect(s.title).toBe("Khớp sổ");
    expect(s.tone).toBe("ok");
  });

  it("amount on the bill does not match the ledger", () => {
    const r = makeResult({ verdict: "TAMPERED_SUSPECTED", verdict_vi: "Ảnh có dấu hiệu sửa", ledger: ledger("mismatch", ["amount_vnd"]) });
    const s = deriveStatus(r);
    expect(s.key).toBe("ledger_mismatch");
    expect(s.title).toBe("Số tiền trên bill không khớp sổ");
    expect(s.tone).toBe("danger");
    expect(s.showVerdictChip).toBe(true);
  });

  it("other field mismatch keeps the mismatch state with a neutral title", () => {
    const r = makeResult({ verdict: "TAMPERED_SUSPECTED", verdict_vi: "Ảnh có dấu hiệu sửa", ledger: ledger("mismatch", ["txn_id"]) });
    expect(deriveStatus(r).title).toBe("Thông tin trên bill không khớp sổ");
  });

  it("not in the ledger", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền, đừng giao hàng", ledger: ledger("not_found") });
    const s = deriveStatus(r);
    expect(s.key).toBe("not_in_ledger");
    expect(s.title).toBe("Chưa thấy trong sổ");
    expect(s.tone).toBe("warn");
  });

  it("not reconciled (no ledger): title equals the label, no extra chip", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa đối chiếu được", ledger: ledger("no_ledger") });
    const s = deriveStatus(r);
    expect(s.key).toBe("not_reconciled");
    expect(s.title).toBe("Chưa đối chiếu được");
    expect(s.showVerdictChip).toBe(false);
  });

  it("ledger unavailable is also not reconciled", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền, đừng giao hàng", ledger: ledger("unavailable") });
    expect(deriveStatus(r).key).toBe("not_reconciled");
  });

  it("unreadable bill wins over every ledger status", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền, đừng giao hàng", flags: ["RETAKE_PHOTO"], ledger: ledger("mismatch", ["amount_vnd"]) });
    expect(deriveStatus(r).key).toBe("unreadable");
    expect(deriveStatus(r).title).toBe("Chưa đọc được bill");
  });

  it("a high-risk no-ledger result keeps the danger colour of its verdict", () => {
    const r = makeResult({ verdict: "TAMPERED_SUSPECTED", verdict_vi: "Ảnh có dấu hiệu sửa", ledger: ledger("no_ledger") });
    const s = deriveStatus(r);
    expect(s.key).toBe("not_reconciled");
    expect(s.tone).toBe("danger");
    expect(s.showVerdictChip).toBe(true);
  });

  it("never changes the verdict or its label", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền, đừng giao hàng", ledger: ledger("not_found") });
    const before = JSON.stringify(r);
    deriveStatus(r);
    expect(JSON.stringify(r)).toBe(before);
  });
});

describe("risk and image wording", () => {
  it("shows only Cao / Vừa / Thấp with 'ước lượng', never the decimal", () => {
    expect(riskText("high")).toBe("Cao (ước lượng)");
    expect(riskText("medium")).toBe("Vừa (ước lượng)");
    expect(riskText("low")).toBe("Thấp (ước lượng)");
    expect(riskText(null)).toBe("Chưa có");
    for (const level of ["high", "medium", "low"] as const) expect(riskText(level)).not.toMatch(/\d/);
  });

  it("says 'Chưa kiểm tra ảnh' when there is no forensic result", () => {
    expect(forensicsText(makeResult())).toBe("Chưa kiểm tra ảnh");
  });

  it("formats seconds with a comma", () => {
    expect(secondsText(4234)).toBe("4,2 giây");
  });
});
