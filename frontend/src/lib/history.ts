// "Soi gần đây": the last few checks, kept in this browser only (localStorage).
//
// Why not the server: a demo bill is answered from the server cache and creates no new check item
// for the viewer, so a server-side list would never show it. Only a summary is stored (amount,
// state, time, ids). No name, no account number, no image and no file name leaves the result.
import type { CheckResult } from "../types/check";
import { parseAmount } from "./amount";
import { deriveStatus, type Tone } from "./status";

export interface HistoryEntry {
  checkId: string;
  /** created_at of the check, ISO with offset, as the server wrote it. */
  at: string;
  expiresAt: string;
  amount: number | null;
  title: string;
  tone: Tone;
  /** File name of the demo bill when the check came from one, so it can be run again from the cache. */
  demoFile: string | null;
}

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export const HISTORY_KEY = "soibill.recent.v1";
export const HISTORY_MAX = 5;
const TONES: readonly Tone[] = ["ok", "warn", "danger", "neutral", "info"];

export function browserStore(): KeyValueStore | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

function isEntry(v: unknown): v is HistoryEntry {
  if (!v || typeof v !== "object") return false;
  const e = v as Record<string, unknown>;
  return (
    typeof e.checkId === "string" && /^chk_\d{8}_\d{4}$/.test(e.checkId) &&
    typeof e.at === "string" && typeof e.expiresAt === "string" &&
    (e.amount === null || (typeof e.amount === "number" && Number.isFinite(e.amount))) &&
    typeof e.title === "string" && TONES.includes(e.tone as Tone) &&
    (e.demoFile === null || typeof e.demoFile === "string")
  );
}

function save(store: KeyValueStore | null, list: HistoryEntry[]): void {
  try {
    store?.setItem(HISTORY_KEY, JSON.stringify(list));
  } catch {
    /* storage full or blocked: the list just is not kept */
  }
}

/** Entries that are well formed and not expired, newest first. Anything else in storage is ignored. */
export function loadHistory(store: KeyValueStore | null = browserStore(), now: number = Date.now()): HistoryEntry[] {
  try {
    const raw = store?.getItem(HISTORY_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(isEntry)
      .filter((e) => {
        const t = Date.parse(e.expiresAt);
        return Number.isNaN(t) || t > now;
      })
      .slice(0, HISTORY_MAX);
  } catch {
    return [];
  }
}

export function addHistory(
  entry: HistoryEntry,
  store: KeyValueStore | null = browserStore(),
  now: number = Date.now(),
): HistoryEntry[] {
  const rest = loadHistory(store, now).filter((e) => e.checkId !== entry.checkId);
  const list = [entry, ...rest].slice(0, HISTORY_MAX);
  save(store, list);
  return list;
}

export function removeHistory(
  checkId: string,
  store: KeyValueStore | null = browserStore(),
  now: number = Date.now(),
): HistoryEntry[] {
  const list = loadHistory(store, now).filter((e) => e.checkId !== checkId);
  save(store, list);
  return list;
}

export function entryFromResult(result: CheckResult, demoFile: string | null): HistoryEntry {
  const status = deriveStatus(result);
  const amount = parseAmount(result.fields.find((f) => f.name === "amount_vnd")?.value);
  return {
    checkId: result.check_id,
    at: result.created_at,
    expiresAt: result.expires_at,
    amount,
    title: status.title,
    tone: status.tone,
    demoFile,
  };
}

/** "16:45 · 30/11" from an ISO time with an offset, read as written (no time zone conversion). */
export function shortTime(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  return m ? `${m[4]}:${m[5]} · ${m[3]}/${m[2]}` : "";
}
