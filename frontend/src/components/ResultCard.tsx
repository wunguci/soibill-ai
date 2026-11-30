import { useEffect, useRef } from "react";
import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { amountInWords, formatVnd, parseAmount } from "../lib/amount";
import { deriveStatus, forensicsText, reducedConfidenceNote, riskText } from "../lib/status";
import { EvidenceTable } from "./EvidenceTable";

const MARKS = {
  matched: "✓",
  ledger_mismatch: "≠",
  not_in_ledger: "…",
  not_reconciled: "?",
  ambiguous: "≈",
  match_incomplete: "≈",
  unreadable: "↻",
};

/** First screen of the result: state, the system verdict label as returned, one reason, the
 * action, and the amount with its reading. Details are collapsed below. */
export function ResultCard({ result, imageUrl }: { result: CheckResult; imageUrl: string | null }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [result.check_id]);

  const status = deriveStatus(result);
  const reduced = reducedConfidenceNote(result);
  const amountField = result.fields.find((f) => f.name === "amount_vnd");
  const billAmount = parseAmount(amountField?.value);
  const ledgerAmount = parseAmount(amountField?.ledger_value);

  return (
    <div className="stack">
      {result.cached ? (
        <p className="cached-note" role="note">
          <strong>{vi.result.cached}</strong>
          <span className="small">{vi.result.cachedNote}</span>
        </p>
      ) : null}
      <section className={`status tone-${status.tone}`} aria-labelledby="status-title">
        <h1 id="status-title" ref={heading} tabIndex={-1}>
          <span className="mark" aria-hidden="true">
            {MARKS[status.key]}
          </span>
          {status.title}
        </h1>
        {status.showVerdictChip ? (
          <span className="chip">
            <span className="sr-only">{vi.result.verdict}: </span>
            {result.verdict_vi}
          </span>
        ) : null}
        <p>{result.explanation_vi}</p>
      </section>

      <section className="card stack" aria-label={vi.result.action}>
        <span className="label">{vi.result.action}</span>
        <p>
          <strong>{result.stop_point}</strong>
        </p>
      </section>

      <section className="card stack" aria-label={vi.result.amountBill}>
        <span className="label">{vi.result.amountBill}</span>
        {billAmount === null ? (
          <p>{vi.result.noAmount}</p>
        ) : (
          <>
            <p className="amount">{formatVnd(billAmount)}</p>
            <p className="small">{amountInWords(billAmount)}</p>
          </>
        )}
        {ledgerAmount !== null && ledgerAmount !== billAmount ? (
          <>
            <span className="label">{vi.result.amountLedger}</span>
            <p className="amount">{formatVnd(ledgerAmount)}</p>
            <p className="small">{amountInWords(ledgerAmount)}</p>
          </>
        ) : null}
      </section>

      <section className="card facts">
        <div>
          <span className="label">{vi.result.riskLabel}</span>
          <span>{riskText(result.risk_level)}</span>
        </div>
        <div>
          <span className="label">{vi.result.image}</span>
          <span>{forensicsText(result)}</span>
        </div>
        {reduced ? <p className="small" style={{ gridColumn: "1 / -1" }}>{reduced}</p> : null}
      </section>

      {imageUrl ? <img className="thumb" src={imageUrl} alt="Ảnh bill đã soi" /> : null}
      <EvidenceTable result={result} />
    </div>
  );
}
