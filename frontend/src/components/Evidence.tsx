import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { evidenceRows, type EvidenceRow } from "../lib/evidence";
import type { DisplayStatus } from "../lib/status";
import { CheckIcon, LayersIcon, LedgerIcon, ScanIcon, SearchIcon, WarnIcon } from "./Icons";

function RowIcon({ row }: { row: EvidenceRow }) {
  if (row.key === "ledger") return <LedgerIcon size={18} />;
  if (row.key === "forensics") return <SearchIcon size={18} />;
  return row.tone === "ok" ? <CheckIcon size={18} /> : <WarnIcon size={18} />;
}

/** What the forensics row needs from the screen: whether the on-demand check can start, whether it is
 * running, whether the answer was computed ahead for a demo bill, and the click handler. */
export interface ForensicsControl {
  canRun: boolean;
  busy: boolean;
  precomputed: boolean;
  onRun: () => void;
}

/** The three evidence layers, always visible, with a word for each state (colour is never alone). */
export function Evidence({ result, status, forensics }: { result: CheckResult; status: DisplayStatus; forensics?: ForensicsControl }) {
  const F = vi.evidence.forensics;
  return (
    <section className="stack" aria-labelledby="evidence-title">
      <h2 id="evidence-title" className="h-icon"><LayersIcon size={18} />{vi.result.evidenceTitle}</h2>
      <div className="evidence">
        {evidenceRows(result, status, { busy: forensics?.busy }).map((row) => (
          <div key={row.key} className={`evidence-row ev-${row.tone}`}>
            <div className="ev-icon">
              <RowIcon row={row} />
            </div>
            <div className="ev-body">
              <div className="ev-head">
                <span className="ev-title">{row.title}</span>
                <span className="ev-state">{row.state}</span>
              </div>
              {row.body ? <span className="ev-text">{row.body}</span> : null}
              {row.key === "forensics" && forensics?.precomputed ? <span className="ev-text">{F.precomputed}</span> : null}
              {row.key === "forensics" && forensics?.canRun && !forensics.busy ? (
                <>
                  <button type="button" className="ev-action" onClick={forensics.onRun}>
                    <ScanIcon size={16} />
                    {result.forensics_state === "FAILED" ? F.retry : F.run}
                  </button>
                  <span className="ev-text">{F.runHint}</span>
                </>
              ) : null}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
