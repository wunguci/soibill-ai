// Static checks over the app source: wording rules, no decimal risk, no brand copying.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { vi } from "../i18n/vi";

const SRC = join(__dirname, "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (name === "__tests__") return [];
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx|css)$/.test(name) ? [p] : [];
  });
}

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (typeof value === "function") return [String((value as (...a: number[]) => string)(1, 2))];
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

const FORBIDDEN = ["bill giả", "hóa đơn giả", "lừa đảo", "gian lận", "giả mạo", "lừa", "fake", "scam", "fraud"];
const REASSURING = [
  "không thấy vùng sửa", "ảnh thật", "ảnh gốc", "chưa bị sửa", "không bị sửa", "đã xác minh",
  "ảnh hợp lệ", "bill hợp lệ", "bill thật", "an toàn",
];

describe("wording", () => {
  const all = strings(vi).map((s) => s.normalize("NFC").toLowerCase());

  it("uses no accusing term", () => {
    for (const s of all) for (const term of FORBIDDEN) expect(s, s).not.toContain(term);
  });

  it("never reassures about the image", () => {
    for (const s of all) for (const term of REASSURING) expect(s, s).not.toContain(term);
    expect(vi.forensics.notChecked).toBe("Chưa kiểm tra ảnh");
  });

  it("has every state title", () => {
    expect(Object.values(vi.status)).toEqual(expect.arrayContaining([
      "Khớp sổ", "Số tiền trên bill không khớp sổ", "Không thấy giao dịch này trong sổ", "Chưa đối chiếu được", "Chưa đọc được bill",
      "Có nhiều giao dịch giống nhau trong sổ", "Sổ có dòng gần giống nhưng chưa đủ để xác nhận",
    ]));
  });

  it("labels a cached demo result", () => {
    expect(vi.result.cached).toBe("Kết quả lưu từ lần soi trước");
  });

  it("has a clear message for every cap error", () => {
    for (const code of ["RATE_LIMITED", "DAILY_CAPACITY", "LIFETIME_CAPACITY", "UPLOAD_CAPACITY"]) {
      expect(vi.errors.titles[code]).toBeTruthy();
    }
  });
});

describe("source rules", () => {
  const sources = files(SRC).map((p) => [p, readFileSync(p, "utf-8")] as const);

  it("never compares risk or forensic scores with a number, and never prints the risk decimal", () => {
    for (const [p, text] of sources) {
      expect(text, p).not.toMatch(/\b(risk|risk_raw|image_score|forensic_score)\s*[<>]=?\s*\d/);
      expect(text, p).not.toMatch(/\d\s*[<>]=?\s*\.?\s*(risk|risk_raw|image_score|forensic_score)\b/);
      // The API type must declare the fields; no other file may read them.
      if (/[\\/]types[\\/]check\.ts$/.test(p)) continue;
      expect(text, p).not.toMatch(/\.risk\b(?!_)/);
      expect(text, p).not.toMatch(/risk_raw/);
    }
  });

  it("does not use the name or colours of MoMo", () => {
    for (const [p, text] of sources) {
      expect(text.toLowerCase(), p).not.toContain("momo");
      expect(text.toLowerCase(), p).not.toMatch(/#a50064|#ae2070|#d82d8b/);
    }
  });
});
