import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { DemoManifest } from "../types/check";

const DEMO_DIR = join(__dirname, "..", "..", "public", "demo");
const manifest: DemoManifest = JSON.parse(readFileSync(join(DEMO_DIR, "demo.json"), "utf-8"));

describe("demo manifest", () => {
  it("has four scenarios and every file exists", () => {
    const withFile = manifest.scenarios.filter((s) => s.file);
    expect(withFile).toHaveLength(4);
    for (const s of withFile) expect(existsSync(join(DEMO_DIR, s.file as string)), s.file ?? "").toBe(true);
  });

  it("runs scenario 4 with no seller and never expects RECEIVED", () => {
    const s4 = manifest.scenarios.find((s) => s.file === "scenario4_injection.png");
    expect(s4?.no_ledger).toBe(true);
    expect(s4?.expected_verdict).toBe("NOT_FOUND");
    expect(s4?.label).toBe("Có dòng chèn lệnh, không có sổ");
  });

  it("uses the demo store for the other scenarios", () => {
    expect(manifest.seller_id).toBe("shop_cohanh");
    expect(manifest.scenarios.filter((s) => s.file && !s.no_ledger)).toHaveLength(3);
  });
});
