import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { DemoManifest } from "../types/check";

const DEMO_DIR = join(__dirname, "..", "..", "public", "demo");
const manifest: DemoManifest = JSON.parse(readFileSync(join(DEMO_DIR, "demo.json"), "utf-8"));

describe("demo manifest", () => {
  it("has eight scenarios and every file exists", () => {
    const withFile = manifest.scenarios.filter((s) => s.file);
    expect(withFile).toHaveLength(8);
    for (const s of withFile) expect(existsSync(join(DEMO_DIR, s.file as string)), s.file ?? "").toBe(true);
  });

  it("runs scenario 4 with no seller and never expects RECEIVED", () => {
    const s4 = manifest.scenarios.find((s) => s.file === "scenario4_injection.png");
    expect(s4?.no_ledger).toBe(true);
    expect(s4?.expected_verdict).toBe("NOT_FOUND");
    expect(s4?.label).toBe("Có dòng chèn lệnh, không có sổ");
  });

  it("uses the demo store unless a scenario names its own seller", () => {
    expect(manifest.seller_id).toBe("shop_cohanh");
    expect(manifest.scenarios.filter((s) => s.file && !s.no_ledger)).toHaveLength(7);
    expect(manifest.scenarios.filter((s) => s.seller_id).map((s) => s.seller_id)).toEqual(["shop_annhien"]);
  });

  it("covers every verdict, with exactly one bill that runs for real", () => {
    const verdicts = new Set(manifest.scenarios.map((s) => s.expected_verdict));
    expect(verdicts).toEqual(new Set(["RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED"]));
    expect(manifest.scenarios.filter((s) => s.uncached).map((s) => s.file)).toEqual(["scenario5_forensics_hit.jpg"]);
  });

  it("has a precomputed forensics entry for every cached bill and none for the real one", () => {
    const f = JSON.parse(readFileSync(join(DEMO_DIR, "forensics.json"), "utf-8")) as { scenarios: Record<string, { heatmap?: string; image_above_threshold: boolean }> };
    for (const s of manifest.scenarios) {
      if (!s.file) continue;
      if (s.uncached) expect(f.scenarios[s.file]).toBeUndefined();
      else {
        const e = f.scenarios[s.file];
        expect(e, s.file).toBeDefined();
        expect(Boolean(e.heatmap)).toBe(e.image_above_threshold);
        if (e.heatmap) expect(existsSync(join(DEMO_DIR, e.heatmap)), e.heatmap).toBe(true);
      }
    }
  });
});
