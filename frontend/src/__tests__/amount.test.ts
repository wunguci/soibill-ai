import { describe, expect, it } from "vitest";
import { amountInWords, formatVnd, parseAmount } from "../lib/amount";

describe("amounts", () => {
  it("parses bill and ledger values", () => {
    expect(parseAmount("1.250.000 đ")).toBe(1250000);
    expect(parseAmount("500,000 VND")).toBe(500000);
    expect(parseAmount("1250000")).toBe(1250000);
    expect(parseAmount(null)).toBeNull();
    expect(parseAmount("đ")).toBeNull();
  });

  it("formats with dots", () => {
    expect(formatVnd(1250000)).toBe("1.250.000 đ");
    expect(formatVnd(50000)).toBe("50.000 đ");
    expect(formatVnd(0)).toBe("0 đ");
  });

  it.each([
    [0, "Không đồng"],
    [5, "Năm đồng"],
    [15, "Mười lăm đồng"],
    [21, "Hai mươi mốt đồng"],
    [105, "Một trăm linh năm đồng"],
    [50000, "Năm mươi nghìn đồng"],
    [500000, "Năm trăm nghìn đồng"],
    [1250000, "Một triệu hai trăm năm mươi nghìn đồng"],
    [1800000, "Một triệu tám trăm nghìn đồng"],
    [1005000, "Một triệu không trăm linh năm nghìn đồng"],
    [2000001, "Hai triệu không trăm linh một đồng"],
    [1000000000, "Một tỷ đồng"],
  ])("reads %i as %s", (n, words) => {
    expect(amountInWords(n)).toBe(words);
  });
});
