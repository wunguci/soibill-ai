import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { formatVnd, parseAmount } from "../lib/amount";
import { formatDateTime } from "../lib/datetime";
import { layerText, secondsText } from "../lib/status";
import { ListChecksIcon } from "./Icons";

/** Amounts get dots ("1.250.000 đ"); every other value is shown as read. */
function show(name: string, value: string | null): string {
  if (value === null) return "—";
  if (name === "datetime") return formatDateTime(value);
  if (name !== "amount_vnd") return value;
  const n = parseAmount(value);
  return n === null ? value : formatVnd(n);
}

/** Bill values against the ledger. Always visible; a row that does not match is tinted and also
 * says "Không khớp" in words. */
export function FieldsTable({ result }: { result: CheckResult }) {
  return (
    <section className="stack" aria-labelledby="fields-title">
      <h2 id="fields-title" className="h-icon"><ListChecksIcon size={18} />{vi.result.fieldsTitle}</h2>
      <div className="fields-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">{vi.result.colField}</th>
              <th scope="col">{vi.result.colBill}</th>
              <th scope="col">{vi.result.colLedger}</th>
              <th scope="col">{vi.result.colCheck}</th>
            </tr>
          </thead>
          <tbody>
            {result.fields.map((f) => (
              <tr key={f.name} data-check={f.ledger_check}>
                <th scope="row">{vi.fieldNames[f.name] ?? f.name}</th>
                <td>{show(f.name, f.value)}</td>
                <td>{show(f.name, f.ledger_value)}</td>
                <td>{vi.ledgerCheck[f.ledger_check] ?? f.ledger_check}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Collapsed: every layer with its time, for people who want the detail. */
export function LayersDetails({ result }: { result: CheckResult }) {
  const layers = result.pipeline.fusion.layer_status;
  const t = result.timings_ms;
  const rows: Array<[string, string, number | null]> = [
    ["reader", layerText(layers.reader), t.reader],
    ["ledger", layerText(layers.ledger), t.ledger],
    ["consistency", layerText(layers.consistency), t.consistency],
    ["forensics", layerText(layers.forensics), null],
    ["fusion", vi.layer.OK, t.fusion],
    ["store", result.flags.includes("NOT_STORED") ? vi.layer.ERROR : vi.layer.OK, t.store],
  ];
  return (
    <details className="card">
      <summary>{vi.result.details}</summary>
      <div className="stack">
        <h2>{vi.result.layersTitle}</h2>
        <table>
          <tbody>
            {rows.map(([name, state, ms]) => (
              <tr key={name}>
                <th scope="row">{vi.layerNames[name]}</th>
                <td>{state}</td>
                <td>{ms === null ? "—" : secondsText(ms)}</td>
              </tr>
            ))}
            <tr>
              <th scope="row">{vi.result.totalLabel}</th>
              <td />
              <td>{secondsText(t.total)}</td>
            </tr>
          </tbody>
        </table>
        <p className="small">{vi.result.checkId(result.check_id)}</p>
      </div>
    </details>
  );
}
