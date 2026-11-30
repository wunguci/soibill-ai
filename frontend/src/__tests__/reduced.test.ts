import { describe, expect, it } from "vitest";
import { reducedConfidenceNote } from "../lib/status";
import { vi } from "../i18n/vi";
import { makeResult } from "./fixtures";

const notFound = { verdict: "NOT_FOUND" as const, verdict_vi: "Chưa thấy tiền, đừng giao hàng" };

describe("reduced-confidence line (review 29/11)", () => {
  it("is hidden for RECEIVED under a Confirmed_Match, even when reduced_confidence is true", () => {
    const r = makeResult({ reduced_confidence: true });
    expect(r.verdict).toBe("RECEIVED");
    expect(reducedConfidenceNote(r)).toBeNull();
  });

  it("says the image was not checked when forensics is not deployed", () => {
    const r = makeResult({ ...notFound, reduced_confidence: true });
    expect(r.forensics.status).toBe("SKIPPED_NOT_DEPLOYED");
    expect(reducedConfidenceNote(r)).toBe("Chưa kiểm tra ảnh, nên kết luận chỉ dựa trên sổ và nội dung bill.");
  });

  it("keeps the general line in other cases", () => {
    const base = makeResult({ ...notFound, reduced_confidence: true });
    const r = { ...base, forensics: { ...base.forensics, status: "MODEL_UNAVAILABLE" } };
    expect(reducedConfidenceNote(r)).toBe(vi.result.reduced);
    expect(reducedConfidenceNote(r)).toBe("Kết luận này dựa trên ít bằng chứng hơn bình thường.");
  });

  it("shows nothing when reduced_confidence is false", () => {
    const base = makeResult({ ...notFound, reduced_confidence: false });
    expect(reducedConfidenceNote(base)).toBeNull();
  });

  it("the new line is neutral about the image", () => {
    const text = vi.result.reducedNoImageCheck.toLowerCase();
    for (const term of ["sạch", "xác thực", "đã xác minh", "không bị sửa", "giả", "lừa"]) {
      expect(text).not.toContain(term);
    }
  });
});
