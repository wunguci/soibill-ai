// Officer routes. They use `Authorization: Bearer <token>`, not the seller's X-Client-Token.
import type { CheckResult } from "../types/check";
import { apiBase } from "./soibillApi";

export type Decision = "confirmed" | "rejected";

export interface QueueRow {
  check_id: string;
  created_at: string;
  amount_vnd: number | null;
  verdict: string;
  verdict_vi: string;
  ledger_status: string | null;
  ledger_mismatched: string[];
  consistency_passed: number | null;
  consistency_applicable: number | null;
  forensics_state: string | null;
  forensics_above: boolean | null;
  seller_ref: string | null;
  decision: Decision | null;
  decided_by: string | null;
}

export interface OfficerCheck extends CheckResult {
  officer_decision: Decision | null;
  officer_by: string | null;
  officer_at: string | null;
}

export class OfficerError extends Error {
  constructor(public readonly status: number, public readonly code: string, message: string) {
    super(message);
  }
}

async function call<T>(method: string, path: string, token: string | null, body?: unknown): Promise<T> {
  const base = apiBase();
  if (!base) throw new OfficerError(0, "NO_API", "Chưa cấu hình địa chỉ API.");
  let res: Response;
  try {
    res = await fetch(base + path, {
      method,
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new OfficerError(0, "NETWORK", "Không kết nối được tới máy chủ.");
  }
  let data: { error_code?: string; message?: string } | null = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) throw new OfficerError(res.status, data?.error_code ?? "ERROR", data?.message ?? "Có lỗi xảy ra.");
  return data as T;
}

export async function officerLogin(username: string, password: string): Promise<{ token: string; username: string }> {
  return call<{ token: string; username: string }>("POST", "/officer/login", null, { username, password });
}

export async function officerQueue(token: string): Promise<QueueRow[]> {
  return (await call<{ items: QueueRow[] }>("GET", "/officer/queue", token)).items;
}

export function officerCheck(token: string, id: string): Promise<OfficerCheck> {
  return call<OfficerCheck>("GET", `/officer/checks/${encodeURIComponent(id)}`, token);
}

export function officerDecide(
  token: string, id: string, decision: Decision,
): Promise<{ decision: Decision; officer_by: string; officer_at: string }> {
  return call("POST", `/officer/checks/${encodeURIComponent(id)}/decision`, token, { decision });
}
