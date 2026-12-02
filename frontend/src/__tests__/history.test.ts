import { describe, expect, it } from "vitest";
import {
  HISTORY_KEY,
  HISTORY_MAX,
  addHistory,
  entryFromResult,
  loadHistory,
  removeHistory,
  shortTime,
  type HistoryEntry,
  type KeyValueStore,
} from "../lib/history";
import { makeResult } from "./fixtures";

function memory(initial?: string): KeyValueStore & { raw(): string | null } {
  let v: string | null = initial ?? null;
  return {
    getItem: () => v,
    setItem: (_k, val) => {
      v = val;
    },
    raw: () => v,
  };
}

const NOW = Date.parse("2026-11-30T12:00:00+07:00");

function entry(n: number, over: Partial<HistoryEntry> = {}): HistoryEntry {
  return {
    checkId: `chk_20261130_${String(n).padStart(4, "0")}`,
    at: `2026-11-30T1${n % 10}:05:00+07:00`,
    expiresAt: "2026-12-07T12:00:00+07:00",
    amount: 1250000,
    title: "Khớp sổ",
    tone: "ok",
    demoFile: null,
    ...over,
  };
}

describe("history", () => {
  it("starts empty and tolerates a missing store", () => {
    expect(loadHistory(memory(), NOW)).toEqual([]);
    expect(loadHistory(null, NOW)).toEqual([]);
  });

  it("keeps newest first, at most five, and moves a repeated check to the top", () => {
    const s = memory();
    for (let i = 1; i <= 7; i++) addHistory(entry(i), s, NOW);
    const list = loadHistory(s, NOW);
    expect(list).toHaveLength(HISTORY_MAX);
    expect(list[0].checkId).toBe("chk_20261130_0007");
    addHistory(entry(4), s, NOW);
    const again = loadHistory(s, NOW);
    expect(again[0].checkId).toBe("chk_20261130_0004");
    expect(again.filter((e) => e.checkId === "chk_20261130_0004")).toHaveLength(1);
  });

  it("drops expired entries", () => {
    const s = memory();
    addHistory(entry(1, { expiresAt: "2026-11-29T12:00:00+07:00" }), s, NOW);
    addHistory(entry(2), s, NOW);
    expect(loadHistory(s, NOW).map((e) => e.checkId)).toEqual(["chk_20261130_0002"]);
  });

  it("ignores corrupt storage and malformed entries", () => {
    expect(loadHistory(memory("{not json"), NOW)).toEqual([]);
    expect(loadHistory(memory('{"a":1}'), NOW)).toEqual([]);
    const good = entry(3);
    const raw = JSON.stringify([{ checkId: "../../x", at: "", expiresAt: "", amount: 1, title: "", tone: "ok", demoFile: null }, good]);
    expect(loadHistory(memory(raw), NOW)).toEqual([good]);
  });

  it("does not throw when storage refuses to write", () => {
    const s: KeyValueStore = { getItem: () => null, setItem: () => { throw new Error("quota"); } };
    expect(addHistory(entry(1), s, NOW)).toHaveLength(1);
  });

  it("removes one entry", () => {
    const s = memory();
    addHistory(entry(1), s, NOW);
    addHistory(entry(2), s, NOW);
    expect(removeHistory("chk_20261130_0001", s, NOW).map((e) => e.checkId)).toEqual(["chk_20261130_0002"]);
  });

  it("stores a summary only: no name, no account number, no image", () => {
    const r = makeResult({});
    r.fields = r.fields.map((f) => (f.name === "sender_name" ? { ...f, value: "NGUYEN THI LAN" } : f));
    const e = entryFromResult(r, "scenario1_received.png");
    const s = memory();
    addHistory(e, s, NOW);
    const raw = s.raw() ?? "";
    expect(raw).not.toContain("NGUYEN");
    expect(Object.keys(JSON.parse(raw)[0]).sort()).toEqual(
      ["amount", "at", "checkId", "demoFile", "expiresAt", "title", "tone"],
    );
    expect(e.amount).toBe(1250000);
    expect(e.title).toBe("Khớp sổ");
    expect(e.demoFile).toBe("scenario1_received.png");
    expect(HISTORY_KEY).toBe("soibill.recent.v1");
  });

  it("uses the state title and tone of the result", () => {
    const r = makeResult({ verdict: "NOT_FOUND", verdict_vi: "Chưa thấy tiền" });
    r.ledger = { ...r.ledger, status: "not_found", reason: "TXN_ID_ABSENT_FROM_LEDGER", matched_on: [], matched_count: 0, compared_count: 0 };
    const e = entryFromResult(r, null);
    expect(e.title).toBe("Không thấy giao dịch này trong sổ");
    expect(e.tone).toBe("warn");
  });

  it("formats the time as written in the ISO string", () => {
    expect(shortTime("2026-11-30T16:45:12+07:00")).toBe("16:45 · 30/11");
    expect(shortTime("garbage")).toBe("");
  });
});
