import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import { layerText, secondsText } from "../lib/status";

/** Collapsed details: bill values against the ledger, and every layer with its time. */
export function EvidenceTable({ result }: { result: CheckResult }) {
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
        <h2>{vi.result.fieldsTitle}</h2>
        <table>
          <thead>
            <tr>
              <th scope="col">Trường</th>
              <th scope="col">Trên bill</th>
              <th scope="col">Trong sổ</th>
              <th scope="col">So sánh</th>
            </tr>
          </thead>
          <tbody>
            {result.fields.map((f) => (
              <tr key={f.name}>
                <th scope="row">{vi.fieldNames[f.name] ?? f.name}</th>
                <td>{f.value ?? "—"}</td>
                <td>{f.ledger_value ?? "—"}</td>
                <td>{vi.ledgerCheck[f.ledger_check] ?? f.ledger_check}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
              <th scope="row">Tổng</th>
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
