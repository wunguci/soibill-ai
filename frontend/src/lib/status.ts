// The five states shown to the seller, derived only from verdict, ledger.status and flags.
// This never changes the verdict or its label: `verdict_vi` is still shown as returned.
import type { CheckResult, RiskLevel } from "../types/check";
import { vi } from "../i18n/vi";

export type StatusKey =
  | "matched"
  | "ledger_mismatch"
  | "not_in_ledger"
  | "not_reconciled"
  | "ambiguous"
  | "match_incomplete"
  | "unreadable";
export type Tone = "ok" | "warn" | "danger" | "neutral" | "info";

export interface DisplayStatus {
  key: StatusKey;
  title: string;
  tone: Tone;
  /** Show the verdict label as a chip only when it differs from the title. */
  showVerdictChip: boolean;
}

/** Order: unreadable bill, ledger mismatch, ledger match, not reconciled (no ledger, ledger
 * unavailable or not consulted), several similar rows, a near match that is not enough, not in
 * ledger. */
export function deriveStatus(r: CheckResult): DisplayStatus {
  let key: StatusKey;
  const s = r.ledger.status;
  if (r.flags.includes("RETAKE_PHOTO") || r.pipeline.reader.reader_status !== "OK") key = "unreadable";
  else if (s === "mismatch") key = "ledger_mismatch";
  else if (r.verdict === "RECEIVED") key = "matched";
  else if (s === "no_ledger" || s === "unavailable" || (s === "not_found" && r.ledger.reason === "INVALID_INPUT"))
    key = "not_reconciled";
  else if (s === "ambiguous") key = "ambiguous";
  else if (s === "match") key = "match_incomplete";
  else key = "not_in_ledger";

  let title: string = vi.status[key];
  if (key === "ledger_mismatch" && !r.ledger.mismatched_fields.includes("amount_vnd")) {
    title = vi.status.ledger_mismatch_other;
  }

  // Colour follows the verdict, so a softer state title never looks safer than the verdict.
  let tone: Tone;
  if (r.verdict === "RECEIVED") tone = "ok";
  else if (r.verdict === "TAMPERED_SUSPECTED") tone = "danger";
  else if (key === "unreadable") tone = "info";
  else if (key === "not_reconciled") tone = "neutral";
  else tone = "warn";

  return { key, title, tone, showVerdictChip: title !== verdictLabel(r) };
}

/** The verdict label as shown. Results stored before 02/12 carry "Ảnh có dấu hiệu sửa"; it is shown with the word "chỉnh"
 * so old and new results read the same. Every other label is shown as returned. */
export function verdictLabel(r: { verdict: string; verdict_vi: string }): string {
  return r.verdict === "TAMPERED_SUSPECTED" && r.verdict_vi === "Ảnh có dấu hiệu sửa" ? "Ảnh có dấu hiệu chỉnh sửa" : r.verdict_vi;
}

/** "Cao (ước lượng)"; the decimal risk is never shown. */
export function riskText(level: RiskLevel | null): string {
  if (level === null) return vi.riskLevel.none;
  return `${vi.riskLevel[level]} (${vi.riskLevel.estimate})`;
}

/** Image check line. There is no reassuring wording: anything not computed is "not checked". */
export function forensicsText(r: CheckResult): string {
  const s = r.forensics.status;
  if (s === "OK" || s === "PARTIAL" || s === "NO_KEY_FIELDS") return vi.forensics.checked;
  return vi.forensics.notChecked;
}

/** The reduced-confidence line under the result (review 29/11). `reduced_confidence` stays as the
 * API returns it; only the wording shown depends on the case:
 * - RECEIVED: hidden. The server returns RECEIVED only under a Confirmed_Match (hard rule 1).
 * - forensics not deployed: says the image was not checked, so the verdict rests on the ledger
 *   and the bill content.
 * - otherwise: the general line. */
export function reducedConfidenceNote(r: CheckResult): string | null {
  if (!r.reduced_confidence || r.verdict === "RECEIVED") return null;
  if (r.forensics.status === "SKIPPED_NOT_DEPLOYED") return vi.result.reducedNoImageCheck;
  return vi.result.reduced;
}

export function layerText(status: string): string {
  return (vi.layer as Record<string, string>)[status] ?? vi.layer.ERROR;
}

/** 1234 -> "1,2 giây" */
export function secondsText(ms: number): string {
  const s = Math.max(0, ms) / 1000;
  return `${s.toFixed(1).replace(".", ",")} giây`;
}
