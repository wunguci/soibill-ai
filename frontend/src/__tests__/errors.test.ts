import { describe, expect, it } from "vitest";
import { DEFAULT_THROTTLE_RETRY_S, normalizeError, retryText } from "../lib/errors";

describe("normalizeError", () => {
  it("keeps the app's Vietnamese error and Retry-After", () => {
    const e = normalizeError(429, { error_code: "RATE_LIMITED", message: "Bạn đã dùng hết lượt soi bill hôm nay." }, "3600");
    expect(e).toEqual({ code: "RATE_LIMITED", message: "Bạn đã dùng hết lượt soi bill hôm nay.", retryAfterS: 3600 });
  });

  it("turns an API Gateway 429 (no app JSON) into a clear Vietnamese message with a retry time", () => {
    const e = normalizeError(429, { message: "Too Many Requests" }, null);
    expect(e.code).toBe("THROTTLED");
    expect(e.message).toContain("thử lại sau ít giây");
    expect(e.message).not.toMatch(/Too Many Requests/i);
    expect(e.retryAfterS).toBe(DEFAULT_THROTTLE_RETRY_S);
  });

  it("uses the gateway Retry-After when present, in seconds or as an HTTP date", () => {
    expect(normalizeError(429, null, "7").retryAfterS).toBe(7);
    const later = new Date(Date.now() + 30_000).toUTCString();
    const s = normalizeError(429, null, later).retryAfterS ?? 0;
    expect(s).toBeGreaterThan(25);
    expect(s).toBeLessThanOrEqual(31);
  });

  it("never shows the gateway's English text for other statuses", () => {
    for (const [status, code] of [[503, "SERVICE_UNAVAILABLE"], [502, "SERVICE_UNAVAILABLE"], [504, "GATEWAY_TIMEOUT"], [413, "INVALID_REQUEST"], [500, "INTERNAL_ERROR"]] as const) {
      const e = normalizeError(status, { message: "Internal Server Error" }, null);
      expect(e.code).toBe(code);
      expect(e.message).not.toMatch(/[A-Za-z]{4,} [A-Za-z]{4,}/);
    }
  });

  it("ignores an unknown error_code from anywhere else", () => {
    expect(normalizeError(400, { error_code: "SOMETHING", message: "x" }, null).code).toBe("INTERNAL_ERROR");
  });
});

describe("retryText", () => {
  it("formats seconds, minutes and hours", () => {
    expect(retryText(10)).toBe("Có thể thử lại sau khoảng 10 giây.");
    expect(retryText(150)).toBe("Có thể thử lại sau khoảng 3 phút.");
    expect(retryText(3 * 3600 + 300)).toBe("Có thể thử lại sau khoảng 3 giờ 5 phút.");
    expect(retryText(null)).toBe("");
  });
});
