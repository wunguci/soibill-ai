import { describe, expect, it } from "vitest";
import { evidenceRows, meterSegments } from "../lib/evidence";
import { deriveStatus } from "../lib/status";
import { vi } from "../i18n/vi";
import { makeResult } from "./fixtures";

function rows(over: Parameters<typeof makeResult>[0]) {
  const r = makeResult(over);
  return evidenceRows(r, deriveStatus(r));
}

describe("evidence rows", () => {
  it("always returns the three layers in order", () => {
    expect(rows({}).map((x) => x.key)).toEqual(["ledger", "forensics", "consistency"]);
  });

  it("says the image was not checked when forensics did not run, never that it looks fine", () => {
    const f = rows({})[1];
    expect(f.state).toBe("Chưa kiểm tra ảnh");
    expect(f.tone).toBe("none");
    expect(f.body.toLowerCase()).not.toContain("không thấy vùng sửa");
  });

  it("shows a match with its field count", () => {
    const l = rows({})[0];
    expect(l.tone).toBe("ok");
    expect(l.state).toBe(vi.evidence.ledger.matched);
    expect(l.body).toContain("2 trên 5");
  });

  it("names the mismatched fields in words", () => {
    const base = makeResult({});
    const l = rows({
      verdict: "TAMPERED_SUSPECTED",
      verdict_vi: "Ảnh có dấu hiệu sửa",
      ledger: { ...base.ledger, status: "mismatch", mismatched_fields: ["amount_vnd"], matched_on: ["txn_id"] },
    })[0];
    expect(l.tone).toBe("bad");
    expect(l.body).toContain("Số tiền");
  });

  it("is neutral, not alarming, when the ledger was not consulted", () => {
    const base = makeResult({});
    const l = rows({
      verdict: "NOT_FOUND",
      verdict_vi: "Chưa đối chiếu được",
      ledger: { ...base.ledger, status: "no_ledger", matched_on: [], matched_count: 0, compared_count: 0 },
    })[0];
    expect(l.tone).toBe("none");
    expect(l.state).toBe(vi.evidence.ledger.notReconciled);
  });

  it("warns, not accuses, when the ledger has no matching row", () => {
    const base = makeResult({});
    const l = rows({
      verdict: "NOT_FOUND",
      verdict_vi: "Chưa thấy tiền",
      ledger: { ...base.ledger, status: "not_found", reason: "TXN_ID_ABSENT_FROM_LEDGER", matched_on: [], matched_count: 0, compared_count: 0 },
    })[0];
    expect(l.tone).toBe("warn");
    expect(l.state).toBe(vi.evidence.ledger.notInLedger);
  });

  it("reports consistency as ok, with issues, or not checked", () => {
    const base = makeResult({});
    const withC = (passed: number, total: number) =>
      rows({ pipeline: { ...base.pipeline, consistency: { passed_count: passed, applicable_count: total, brand: "vi_mau" } } })[2];
    expect(withC(11, 11).tone).toBe("ok");
    const bad = withC(9, 11);
    expect(bad.tone).toBe("warn");
    expect(bad.body).toContain("2 trên 11");
    expect(withC(0, 0).state).toBe(vi.evidence.consistency.none);
  });

  it("maps risk levels to meter segments, without a number", () => {
    expect([null, "low", "medium", "high"].map((l) => meterSegments(l as never))).toEqual([0, 1, 2, 3]);
  });
});
