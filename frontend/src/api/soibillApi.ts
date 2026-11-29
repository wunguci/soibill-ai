// Thin fetch wrapper for the seller routes. Requests go only to the API origin and to the
// presigned upload URL it returns.
import type { ApiErrorBody, CheckResult, UploadTicket } from "../types/check";
import { clientToken } from "../state/clientToken";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly retryAfterS: number | null = null,
  ) {
    super(message);
  }
}

/** Raised when the request never got an answer (network, CORS, no API configured). */
export class NetworkError extends Error {
  constructor(public readonly kind: "network" | "no_api" | "upload") {
    super(kind);
  }
}

export function apiBase(): string {
  const url = (import.meta.env.VITE_API_URL as string | undefined) ?? "";
  return url.replace(/\/+$/, "");
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const base = apiBase();
  if (!base) throw new NetworkError("no_api");
  let res: Response;
  try {
    res = await fetch(base + path, {
      method,
      headers: {
        "X-Client-Token": clientToken(),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new NetworkError("network");
  }
  if (res.status === 204) return undefined as T;
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const err = (data ?? {}) as Partial<ApiErrorBody>;
    const retry = Number(res.headers.get("Retry-After"));
    throw new ApiError(
      res.status,
      typeof err.error_code === "string" ? err.error_code : "INTERNAL_ERROR",
      typeof err.message === "string" ? err.message : "",
      Number.isFinite(retry) && retry > 0 ? retry : null,
    );
  }
  return data as T;
}

export function requestUpload(contentType: string): Promise<UploadTicket> {
  return call<UploadTicket>("POST", "/uploads", { content_type: contentType });
}

export async function uploadImage(ticket: UploadTicket, file: Blob): Promise<void> {
  const form = new FormData();
  Object.entries(ticket.upload_fields).forEach(([k, v]) => form.append(k, v));
  form.append("file", file); // must be the last part of a presigned POST
  let res: Response;
  try {
    res = await fetch(ticket.upload_url, { method: "POST", body: form });
  } catch {
    throw new NetworkError("upload");
  }
  if (!res.ok) throw new NetworkError("upload");
}

export interface CheckRequest {
  image_key: string;
  seller_id?: string;
  judge_code?: string;
}

export function postCheck(req: CheckRequest): Promise<CheckResult> {
  return call<CheckResult>("POST", "/check", req);
}

export function getCheck(id: string): Promise<CheckResult> {
  return call<CheckResult>("GET", `/check/${encodeURIComponent(id)}`);
}

export function deleteCheck(id: string): Promise<void> {
  return call<void>("DELETE", `/check/${encodeURIComponent(id)}`);
}
