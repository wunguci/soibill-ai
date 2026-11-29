import { describe, expect, it } from "vitest";
import { MAX_IMAGE_BYTES, checkImage, sniffImage } from "../lib/image";

const PNG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const JPG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0]);
const GIF = new TextEncoder().encode("GIF89a..");

describe("client image check", () => {
  it("sniffs the format from the leading bytes", () => {
    expect(sniffImage(PNG)).toBe("image/png");
    expect(sniffImage(JPG)).toBe("image/jpeg");
    expect(sniffImage(GIF)).toBeNull();
  });

  it("checks the size from 1 to 10,485,760 bytes", () => {
    expect(checkImage(1, PNG)).toEqual({ ok: true, kind: "image/png" });
    expect(checkImage(MAX_IMAGE_BYTES, JPG)).toEqual({ ok: true, kind: "image/jpeg" });
    expect(checkImage(0, PNG)).toEqual({ ok: false, reason: "size" });
    expect(checkImage(MAX_IMAGE_BYTES + 1, PNG)).toEqual({ ok: false, reason: "size" });
    expect(checkImage(100, GIF)).toEqual({ ok: false, reason: "format" });
  });
});
