// The three evidence rows of the result screen, derived from the API result and the display
// status. Wording only; nothing here changes the verdict, and no score is printed.
import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { forensicsText, type DisplayStatus } from "./status";

export type EvidenceTone = "ok" | "bad" | "warn" | "none";
export type EvidenceKey = "ledger" | "forensics" | "consistency";

export interface EvidenceRow {
  key: EvidenceKey;
  title: string;
  state: string;
  body: string;
  tone: EvidenceTone;
}

function names(fields: string[]): string {
  return fields.map((f) => vi.fieldNames[f] ?? f).join(", ");
}

export function ledgerRow(r: CheckResult, s: DisplayStatus): EvidenceRow {
  const L = vi.evidence.ledger;
  const base = { key: "ledger" as const, title: L.title };
  switch (s.key) {
    case "matched":
      return {
        ...base,
        state: L.matched,
        tone: "ok",
        body: r.ledger.compared_count > 0 ? L.matchedBody(r.ledger.matched_count, r.ledger.compared_count) : "",
      };
    case "ledger_mismatch":
      return { ...base, state: L.mismatch, tone: "bad", body: L.mismatchBody(names(r.ledger.mismatched_fields)) };
    case "not_in_ledger":
      return { ...base, state: L.notInLedger, tone: "warn", body: L.notInLedgerBody };
    case "ambiguous":
      return { ...base, state: L.ambiguous, tone: "warn", body: L.ambiguousBody };
    case "match_incomplete":
      return { ...base, state: L.incomplete, tone: "warn", body: L.incompleteBody };
    case "unreadable":
      return { ...base, state: L.unreadable, tone: "none", body: L.unreadableBody };
    default:
      return { ...base, state: L.notReconciled, tone: "none", body: L.notReconciledBody };
  }
}

export interface ForensicsOptions {
  /** The on-demand check is running. */
  busy?: boolean;
}

export function forensicsRow(r: CheckResult, opts: ForensicsOptions = {}): EvidenceRow {
  const F = vi.evidence.forensics;
  const base = { key: "forensics" as const, title: F.title };
  if (opts.busy) return { ...base, state: F.running, tone: "none", body: F.runningBody };
  if (r.forensics_state === "DONE" && r.forensics.image_above_threshold === true) {
    return { ...base, state: F.above, tone: "warn", body: F.aboveBody };
  }
  if (r.forensics_state === "DONE" && r.forensics.image_above_threshold === false) {
    return { ...base, state: F.below, tone: "none", body: F.belowBody };
  }
  if (r.forensics_state === "FAILED") return { ...base, state: F.failed, tone: "none", body: F.failedBody };
  const notChecked = forensicsText(r) === vi.forensics.notChecked;
  return notChecked
    ? { key: "forensics", title: F.title, state: F.notChecked, tone: "none", body: F.notCheckedBody }
    : { key: "forensics", title: F.title, state: F.checked, tone: "none", body: F.checkedBody };
}

export function consistencyRow(r: CheckResult): EvidenceRow {
  const C = vi.evidence.consistency;
  const { passed_count: passed, applicable_count: total } = r.pipeline.consistency;
  if (!(total > 0)) return { key: "consistency", title: C.title, state: C.none, tone: "none", body: C.noneBody };
  if (passed >= total) {
    return { key: "consistency", title: C.title, state: C.ok, tone: "ok", body: C.okBody(passed, total) };
  }
  return { key: "consistency", title: C.title, state: C.issues, tone: "warn", body: C.issuesBody(total - passed, total) };
}

export function evidenceRows(r: CheckResult, s: DisplayStatus, opts: ForensicsOptions = {}): EvidenceRow[] {
  return [ledgerRow(r, s), forensicsRow(r, opts), consistencyRow(r)];
}

/** 1 to 3 filled segments for the risk meter; 0 when there is no level. Words, not a number. */
export function meterSegments(level: CheckResult["risk_level"]): number {
  return level === "low" ? 1 : level === "medium" ? 2 : level === "high" ? 3 : 0;
}
