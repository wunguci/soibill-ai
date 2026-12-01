import { describe, expect, it } from "vitest";
import { applyPrecomputed, canRunForensics } from "../lib/demoForensics";
import { evidenceRows } from "../lib/evidence";
import { deriveStatus } from "../lib/status";
import { vi } from "../i18n/vi";
import { makeResult } from "./fixtures";

const row = (over: Parameters<typeof makeResult>[0], opts = {}) => {
  const r = makeResult(over);
  return evidenceRows(r, deriveStatus(r), opts)[1];
};

describe("forensics row", () => {
  it("is not checked until it ran", () => {
    expect(row({}).state).toBe("Chưa kiểm tra ảnh");
  });

  it("says it is running while busy", () => {
    const f = row({}, { busy: true });
    expect(f.state).toBe(vi.evidence.forensics.running);
    expect(f.body).toContain("không đổi");
  });

  it("above the locked threshold is a warning in words, with no number", () => {
    const base = makeResult({});
    const f = row({ forensics_state: "DONE", forensics: { ...base.forensics, status: "OK", image_above_threshold: true } });
    expect(f.tone).toBe("warn");
    expect(f.state).toBe(vi.evidence.forensics.above);
    expect(f.body).not.toMatch(/\d/);
  });

  it("below the threshold never reassures about the image", () => {
    const base = makeResult({});
    const f = row({ forensics_state: "DONE", forensics: { ...base.forensics, status: "OK", image_above_threshold: false } });
    expect(f.tone).toBe("none");
    expect(f.state).toBe(vi.evidence.forensics.below);
    expect(f.body).toContain("không phải căn cứ để yên tâm");
    expect(f.body.toLowerCase()).not.toContain("an toàn");
  });

  it("a failed run says so", () => {
    expect(row({ forensics_state: "FAILED" }).state).toBe(vi.evidence.forensics.failed);
  });
});

describe("precomputed demo forensics", () => {
  it("fills in a cached answer and leaves the verdict alone", () => {
    const r = makeResult({ cached: true });
    const out = applyPrecomputed(r, { image_above_threshold: false });
    expect(out.forensics_state).toBe("DONE");
    expect(out.forensics.image_above_threshold).toBe(false);
    expect(out.verdict).toBe(r.verdict);
    expect(r.forensics_state).toBe("SKIPPED");
  });

  it("shows the precomputed heat map only when the entry has one", () => {
    const r = makeResult({ cached: true });
    expect(applyPrecomputed(r, { image_above_threshold: true, heatmap: "heat_x.png" }).forensics.heatmap_url).toBe("/demo/heat_x.png");
    expect(applyPrecomputed(r, { image_above_threshold: false }).forensics.heatmap_url).toBeNull();
  });

  it("does nothing for a result that is not cached, has no entry, or is done", () => {
    const r = makeResult({ cached: false });
    expect(applyPrecomputed(r, { image_above_threshold: true })).toBe(r);
    const c = makeResult({ cached: true });
    expect(applyPrecomputed(c, undefined)).toBe(c);
    const d = makeResult({ cached: true, forensics_state: "DONE" });
    expect(applyPrecomputed(d, { image_above_threshold: true })).toBe(d);
  });

  it("offers the button only for an own bill that has not run", () => {
    expect(canRunForensics(makeResult({ cached: false }))).toBe(true);
    expect(canRunForensics(makeResult({ cached: true }))).toBe(false);
    expect(canRunForensics(makeResult({ forensics_state: "FAILED" }))).toBe(true);
    expect(canRunForensics(makeResult({ forensics_state: "DONE" }))).toBe(false);
  });
});
