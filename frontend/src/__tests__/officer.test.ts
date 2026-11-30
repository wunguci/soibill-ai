import { describe, expect, it } from "vitest";
import { SAMPLE_CLUSTERS, SAMPLE_QUEUE, countByFilter, toCsv, visibleItems } from "../lib/officer";

describe("officer sample queue", () => {
  it("counts per filter", () => {
    expect(countByFilter(SAMPLE_QUEUE)).toEqual({ all: 6, edited: 2, not_found: 4, no_ledger: 1 });
  });

  it("filters by verdict and by missing ledger", () => {
    expect(visibleItems(SAMPLE_QUEUE, "edited", "")).toHaveLength(2);
    expect(visibleItems(SAMPLE_QUEUE, "no_ledger", "").map((i) => i.shop)).toEqual(["Bánh mì Ba Lan"]);
  });

  it("searches shop or check id, ignoring accents and case", () => {
    expect(visibleItems(SAMPLE_QUEUE, "all", "vai co hanh")).toHaveLength(2);
    expect(visibleItems(SAMPLE_QUEUE, "all", "0004").map((i) => i.shop)).toEqual(["Bánh mì Ba Lan"]);
    expect(visibleItems(SAMPLE_QUEUE, "edited", "minh phat")).toEqual([]);
  });

  it("exports the visible rows only, header first, with quoting", () => {
    const csv = toCsv(visibleItems(SAMPLE_QUEUE, "edited", ""));
    const lines = csv.trim().split("\n");
    expect(lines[0]).toBe("Mã kiểm tra,Thời gian,Cửa hàng,Số tiền,Đối soát,Nhất quán mẫu,Kết luận");
    expect(lines).toHaveLength(3);
    expect(lines[1]).toContain("500.000 đ");
  });

  it("says the forensics layer did not run in every row, and shows no score", () => {
    for (const it of SAMPLE_QUEUE) {
      expect(it.layers.some((l) => l.text === "Chưa chạy trong sản phẩm")).toBe(true);
      expect(JSON.stringify(it)).not.toMatch(/\b0[,.]\d\d\b/);
    }
  });

  it("has three sample clusters", () => {
    expect(SAMPLE_CLUSTERS).toHaveLength(3);
  });
});
