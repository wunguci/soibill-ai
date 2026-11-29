import { useEffect, useRef, useState } from "react";
import type { DemoManifest, DemoScenario } from "../types/check";
import { vi } from "../i18n/vi";
import { checkFile } from "../lib/image";
import { judgeCode, setJudgeCode } from "../state/clientToken";
import { ActionBar } from "./ActionBar";

export interface StartRequest {
  file: Blob;
  name: string;
  sellerId: string;
  judgeCode: string;
}

interface Props {
  onStart: (req: StartRequest) => void;
  initialSeller: string;
}

/** Home and upload screen: choose, drop or paste a bill image, or try one of the demo bills. */
export function BillUploader({ onStart, initialSeller }: Props) {
  const [file, setFile] = useState<{ blob: Blob; name: string; url: string } | null>(null);
  const [error, setError] = useState("");
  const [over, setOver] = useState(false);
  const [seller, setSeller] = useState(initialSeller);
  const [showJudge, setShowJudge] = useState(judgeCode() !== "");
  const [code, setCode] = useState(judgeCode());
  const [demo, setDemo] = useState<DemoManifest | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch("/demo/demo.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d: DemoManifest | null) => setDemo(d))
      .catch(() => setDemo(null));
  }, []);

  useEffect(() => () => {
    if (file) URL.revokeObjectURL(file.url);
  }, [file]);

  async function accept(blob: Blob, name: string) {
    const check = await checkFile(blob);
    if (!check.ok) {
      setError(check.reason === "format" ? vi.upload.badFormat : vi.upload.badSize);
      return;
    }
    setError("");
    setFile({ blob, name, url: URL.createObjectURL(blob) });
  }

  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      const item = Array.from(e.clipboardData?.files ?? [])[0];
      if (item) void accept(item, item.name || "ảnh dán");
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, []);

  const sellerOk = seller === "" || (seller.length <= 64 && seller.trim() === seller);

  function start(blob: Blob, name: string, sellerId: string) {
    setJudgeCode(showJudge ? code.trim() : "");
    onStart({ file: blob, name, sellerId, judgeCode: showJudge ? code.trim() : "" });
  }

  async function tryDemo(s: DemoScenario) {
    if (!s.file || !demo) return;
    try {
      const res = await fetch(`/demo/${encodeURIComponent(s.file)}`);
      if (!res.ok) throw new Error(String(res.status));
      start(await res.blob(), s.file, demo.seller_id);
    } catch {
      setError(vi.errors.network);
    }
  }

  const scenarios = (demo?.scenarios ?? []).filter((s) => s.file).slice(0, 3);

  return (
    <>
      <div className="stack">
        <h1>{vi.upload.title}</h1>
        <p className="small">{vi.upload.hint}</p>
        <div
          className="drop"
          data-over={over}
          role="button"
          tabIndex={0}
          aria-label={vi.upload.choose}
          onClick={() => input.current?.click()}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              input.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            const f = e.dataTransfer.files[0];
            if (f) void accept(f, f.name);
          }}
        >
          {file ? <img src={file.url} alt="Ảnh bill đã chọn" /> : null}
          <strong>{file ? vi.upload.chosen(file.name) : vi.upload.choose}</strong>
          <span className="small">{vi.upload.drop}</span>
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg"
            className="sr-only"
            tabIndex={-1}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void accept(f, f.name);
              e.target.value = "";
            }}
          />
        </div>
        {error ? (
          <p className="inline-error" role="alert">
            {error}
          </p>
        ) : null}

        <div className="field">
          <label htmlFor="seller">{vi.upload.seller}</label>
          <input
            id="seller"
            value={seller}
            maxLength={64}
            autoComplete="off"
            aria-describedby="seller-help"
            aria-invalid={!sellerOk}
            onChange={(e) => setSeller(e.target.value)}
          />
          <span id="seller-help" className="small">
            {sellerOk ? vi.upload.sellerHelp : vi.upload.badSeller}
          </span>
        </div>

        {showJudge ? (
          <div className="field">
            <label htmlFor="judge">{vi.upload.judgeCode}</label>
            <input
              id="judge"
              type="password"
              value={code}
              autoComplete="off"
              aria-describedby="judge-help"
              onChange={(e) => setCode(e.target.value)}
            />
            <span id="judge-help" className="small">
              {vi.upload.judgeHelp}
            </span>
          </div>
        ) : (
          <button type="button" className="linklike" onClick={() => setShowJudge(true)}>
            {vi.upload.judge}
          </button>
        )}

        {scenarios.length > 0 ? (
          <section className="card stack" aria-labelledby="demo-title">
            <h2 id="demo-title">{vi.upload.demoTitle}</h2>
            <ul className="demo-list">
              {scenarios.map((s, i) => (
                <li key={s.file}>
                  <button type="button" onClick={() => void tryDemo(s)}>
                    <img src={`/demo/${encodeURIComponent(s.file ?? "")}`} alt="" />
                    <span>{vi.upload.demoItem(i + 1, s.txn_id ?? "")}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="small">
              {vi.upload.demoNote} {vi.simulated}.
            </p>
          </section>
        ) : null}
      </div>
      <ActionBar>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!file || !sellerOk}
          onClick={() => file && start(file.blob, file.name, seller)}
        >
          {vi.upload.start}
        </button>
      </ActionBar>
    </>
  );
}
