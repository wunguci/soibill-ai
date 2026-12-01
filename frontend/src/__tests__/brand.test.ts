import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { DESCRIPTION, TITLE_OFFICER, TITLE_SELLER } from "../lib/brand";

const ROOT = join(__dirname, "..", "..");
const html = readFileSync(join(ROOT, "index.html"), "utf-8");

describe("brand", () => {
  it("index.html carries the seller title and the description of the page", () => {
    expect(html).toContain(`<title>${TITLE_SELLER}</title>`);
    expect(html).toContain(DESCRIPTION);
    expect(TITLE_OFFICER).toContain("SoiBill");
  });

  it("links the icons and every icon file exists", () => {
    for (const f of ["favicon.svg", "favicon-32.png", "apple-touch-icon.png", "logo-512.png", "logo-mark.svg"]) {
      expect(existsSync(join(ROOT, "public", f)), f).toBe(true);
    }
    for (const href of ["/favicon.svg", "/favicon-32.png", "/apple-touch-icon.png", "/logo-512.png"]) {
      expect(html).toContain(href);
    }
  });

  it("keeps the mark away from the colours and name of a payment brand", () => {
    const svg = readFileSync(join(ROOT, "public", "logo-mark.svg"), "utf-8").toLowerCase();
    expect(svg).not.toMatch(/#a50064|#ae2070|#d82d8b|#ff0090/);
    expect(svg).toContain("#3346d3");
    expect(svg.includes("momo")).toBe(false);
  });
});
