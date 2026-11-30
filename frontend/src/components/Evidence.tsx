import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { evidenceRows, type EvidenceRow } from "../lib/evidence";
import type { DisplayStatus } from "../lib/status";
import { CheckIcon, LedgerIcon, SearchIcon, WarnIcon } from "./Icons";

function RowIcon({ row }: { row: EvidenceRow }) {
  if (row.key === "ledger") return <LedgerIcon size={18} />;
  if (row.key === "forensics") return <SearchIcon size={18} />;
  return row.tone === "ok" ? <CheckIcon size={18} /> : <WarnIcon size={18} />;
}

/** The three evidence layers, always visible, with a word for each state (colour is never alone). */
export function Evidence({ result, status }: { result: CheckResult; status: DisplayStatus }) {
  return (
    <section className="stack" aria-labelledby="evidence-title">
      <h2 id="evidence-title">{vi.result.evidenceTitle}</h2>
      <div className="evidence">
        {evidenceRows(result, status).map((row) => (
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
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
