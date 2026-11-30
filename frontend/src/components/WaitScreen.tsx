import { useEffect, useState } from "react";
import { vi } from "../i18n/vi";

/** The real client-side steps: ask for an upload slot, upload, then one call that reads the bill
 * and checks the ledger. The server layers are shown with their times on the result screen. */
export function WaitScreen({ step }: { step: 0 | 1 | 2 }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const t0 = Date.now();
    const id = window.setInterval(() => setSeconds(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, []);
  return (
    <div className="stack" aria-busy="true">
      <h1>{vi.wait.title}</h1>
      <ol className="steps">
        {vi.wait.steps.map((label, i) => {
          const state = i < step ? "done" : i === step ? "active" : "todo";
          const word = state === "done" ? vi.wait.done : state === "active" ? vi.wait.active : vi.wait.todo;
          return (
            <li key={label} data-state={state}>
              <span className="dot" aria-hidden="true">
                {state === "done" ? "✓" : ""}
              </span>
              <span>
                {label} <span className="small">({word})</span>
              </span>
            </li>
          );
        })}
      </ol>
      <p className="small">
        {seconds} giây. {vi.wait.note}
      </p>
    </div>
  );
}
