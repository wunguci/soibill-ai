import { describe, expect, it } from "vitest";
import { formatDateTime } from "../lib/datetime";

describe("formatDateTime", () => {
  it("reads the ISO string as written", () => {
    expect(formatDateTime("2026-11-29T14:02:11+07:00")).toBe("14:02:11 · 29/11/2026");
    expect(formatDateTime("2026-11-29T14:02+07:00")).toBe("14:02 · 29/11/2026");
  });
  it("leaves other text alone", () => {
    expect(formatDateTime("không rõ")).toBe("không rõ");
  });
});
