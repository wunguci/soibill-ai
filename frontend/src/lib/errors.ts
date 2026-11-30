// Turn any failed HTTP answer into a Vietnamese error the seller can act on. Errors from the app
// carry {error_code, message} in Vietnamese. Errors from API Gateway itself (throttling 429,
// 503, 504) carry only {"message": "Too Many Requests"} or no body: their English text is never
// shown; a fixed Vietnamese message by status is used instead.
import { vi } from "../i18n/vi";

export const APP_ERROR_CODES = new Set([
  "UNAUTHORIZED", "INVALID_REQUEST", "UNSUPPORTED_FORMAT", "IMAGE_TOO_LARGE", "IMAGE_UNREADABLE",
  "RATE_LIMITED", "DAILY_CAPACITY", "LIFETIME_CAPACITY", "UPLOAD_CAPACITY", "CHECK_NOT_FOUND", "SERVICE_UNAVAILABLE",
  "INTERNAL_ERROR",
]);

/** Seconds to wait when API Gateway throttles without a Retry-After header. */
export const DEFAULT_THROTTLE_RETRY_S = 10;

export interface NormalizedError {
  code: string;
  message: string;
  retryAfterS: number | null;
}

function parseRetryAfter(header: string | null): number | null {
  if (!header) return null;
  const n = Number(header);
  if (Number.isFinite(n) && n > 0) return Math.ceil(n);
  const when = Date.parse(header); // HTTP-date form
  if (Number.isFinite(when)) {
    const s = Math.ceil((when - Date.now()) / 1000);
    return s > 0 ? s : null;
  }
  return null;
}

export function normalizeError(status: number, body: unknown, retryAfterHeader: string | null): NormalizedError {
  const retryAfterS = parseRetryAfter(retryAfterHeader);
  const data = (body && typeof body === "object" ? body : {}) as { error_code?: unknown; message?: unknown };
  const code = typeof data.error_code === "string" ? data.error_code : "";
  if (APP_ERROR_CODES.has(code)) {
    const message = typeof data.message === "string" && data.message ? data.message : vi.errors.unknown;
    return { code, message, retryAfterS };
  }
  if (status === 429) {
    return { code: "THROTTLED", message: vi.errors.throttled, retryAfterS: retryAfterS ?? DEFAULT_THROTTLE_RETRY_S };
  }
  if (status === 503 || status === 502) {
    return { code: "SERVICE_UNAVAILABLE", message: vi.errors.gatewayUnavailable, retryAfterS };
  }
  if (status === 504) {
    return { code: "GATEWAY_TIMEOUT", message: vi.errors.gatewayTimeout, retryAfterS };
  }
  if (status === 413) {
    return { code: "INVALID_REQUEST", message: vi.errors.tooLargeRequest, retryAfterS };
  }
  return { code: "INTERNAL_ERROR", message: vi.errors.unknown, retryAfterS };
}

/** "Có thể thử lại sau khoảng 10 giây." / "... 3 phút." / "... 2 giờ 5 phút." */
export function retryText(seconds: number | null): string {
  if (seconds === null || seconds <= 0) return "";
  if (seconds < 60) return vi.errors.retryInSeconds(Math.ceil(seconds));
  const minutes = Math.ceil(seconds / 60);
  return vi.errors.retryIn(Math.floor(minutes / 60), minutes % 60);
}
