import { useEffect, useRef, useState } from "react";
import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { amountInWords, formatVnd, parseAmount } from "../lib/amount";
import { meterSegments } from "../lib/evidence";
import { deriveStatus, forensicsText, reducedConfidenceNote, riskText, type StatusKey, verdictLabel } from "../lib/status";
import { Evidence, type ForensicsControl } from "./Evidence";
import { FieldsTable, LayersDetails } from "./EvidenceTable";
import { CheckIcon, ClockIcon, InfoIcon, QuestionIcon, ReceiptIcon, RetakeIcon, StopIcon, WarnIcon, ZoomIcon } from "./Icons";

function StatusIcon({ k }: { k: StatusKey }) {
  if (k === "matched") return <CheckIcon size={24} />;
  if (k === "ledger_mismatch") return <WarnIcon size={24} />;
  if (k === "not_in_ledger") return <ClockIcon size={24} />;
  if (k === "unreadable") return <RetakeIcon size={24} />;
  return <QuestionIcon size={24} />;
}

/** The result screen. First screen: the state with its icon, the system label as returned, one
 * reason, a risk level in words, and the stop point. Then the bill, the amount, the three evidence
 * layers, and every field against the ledger. Layer timings stay collapsed. */
export function ResultCard({ result, imageUrl, forensics }: { result: CheckResult; imageUrl: string | null; forensics?: ForensicsControl }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [zoom, setZoom] = useState(false);
  useEffect(() => heading.current?.focus(), [result.check_id]);
  useEffect(() => {
    if (!zoom) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setZoom(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoom]);

  const status = deriveStatus(result);
  const reduced = reducedConfidenceNote(result);
  const amountField = result.fields.find((f) => f.name === "amount_vnd");
  const billAmount = parseAmount(amountField?.value);
  const ledgerAmount = parseAmount(amountField?.ledger_value);
  const segments = meterSegments(result.risk_level);
  const shownImage = imageUrl ?? result.forensics.image_url;
  const heatUrl = result.forensics.heatmap_url;

  return (
    <div className="stack">
      {result.cached ? (
        <p className="cached-note" role="note">
          <strong>{vi.result.cached}</strong>
          <span className="small">{vi.result.cachedNote}</span>
        </p>
      ) : null}

      <section className={`status tone-${status.tone}`} aria-labelledby="status-title">
        <div className="status-head">
          <span className="status-icon" aria-hidden="true">
            <StatusIcon k={status.key} />
          </span>
          <h1 id="status-title" ref={heading} tabIndex={-1}>
            {status.title}
          </h1>
        </div>
        {status.showVerdictChip ? (
          <span className="chip">
            <span className="sr-only">{vi.result.verdict}: </span>
            {verdictLabel(result)}
          </span>
        ) : null}
        <p>{result.explanation_vi}</p>
        {segments > 0 ? (
          <div className="meter">
            <div className="meter-head">
              <span>{vi.result.riskLabel}</span>
              <span>{riskText(result.risk_level)}</span>
            </div>
            <div className="meter-bar" role="img" aria-label={`${vi.result.riskMeter}: ${riskText(result.risk_level)}`}>
              {[1, 2, 3].map((i) => (
                <span key={i} data-on={i <= segments} />
              ))}
            </div>
          </div>
        ) : null}
      </section>

      <section className="stop" aria-label={vi.result.action}>
        <StopIcon size={22} />
        <div>
          <span className="label">{vi.result.action}</span>
          <p>{result.stop_point}</p>
        </div>
      </section>

      <section className="card stack" aria-label={vi.result.imageCard}>
        <h2 className="h-icon"><ReceiptIcon size={18} />{vi.result.imageCard}</h2>
        {shownImage ? (
          <button type="button" className="thumb-btn" onClick={() => setZoom(true)} aria-label={vi.result.zoom}>
            <span className="thumb-wrap">
              <img className="thumb" src={shownImage} alt="Ảnh bill đã soi" />
              {heatUrl ? <img className="heat" src={heatUrl} alt="" aria-hidden="true" /> : null}
            </span>
            <span className="thumb-hint"><ZoomIcon size={14} />{vi.result.zoom}</span>
          </button>
        ) : null}
        {heatUrl ? <p className="small">{vi.evidence.forensics.heatLegend}</p> : null}
        {zoom && shownImage ? (
          <div className="lightbox" role="dialog" aria-modal="true" aria-label={vi.result.imageCard} onClick={() => setZoom(false)}>
            <button type="button" className="lightbox-close" onClick={() => setZoom(false)}>{vi.result.close}</button>
            <span className="thumb-wrap lightbox-img" onClick={(e) => e.stopPropagation()}>
              <img className="thumb" src={shownImage} alt="Ảnh bill đã soi, phóng to" />
              {heatUrl ? <img className="heat" src={heatUrl} alt="" aria-hidden="true" /> : null}
            </span>
          </div>
        ) : null}
        <div className="bill-caption">
          <span className="pill">{forensicsText(result)}</span>
        </div>
        <div className="amount-row">
          <span className="label">{vi.result.amountBill}</span>
          {billAmount === null ? (
            <p>{vi.result.noAmount}</p>
          ) : (
            <>
              <p className="amount">{formatVnd(billAmount)}</p>
              <p className="small">{amountInWords(billAmount)}</p>
            </>
          )}
        </div>
        {ledgerAmount !== null && ledgerAmount !== billAmount ? (
          <div className="amount-row">
            <span className="label">{vi.result.amountLedger}</span>
            <p className="amount">{formatVnd(ledgerAmount)}</p>
            <p className="small">{amountInWords(ledgerAmount)}</p>
          </div>
        ) : null}
      </section>

      <Evidence result={result} status={status} forensics={forensics} />
      {reduced ? <p className="small">{reduced}</p> : null}
      <FieldsTable result={result} />

      {status.key === "not_in_ledger" ? (
        <section className="why" aria-label={vi.why.title}>
          <InfoIcon size={20} />
          <div>
            <strong>{vi.why.title}</strong>
            <p>{vi.why.body}</p>
          </div>
        </section>
      ) : null}

      <LayersDetails result={result} />
    </div>
  );
}
