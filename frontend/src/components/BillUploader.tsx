import { useEffect, useRef, useState } from "react";
import type { DemoManifest, DemoScenario } from "../types/check";
import { vi } from "../i18n/vi";
import { formatVnd } from "../lib/amount";
import { shortTime, type HistoryEntry } from "../lib/history";
import { checkFile } from "../lib/image";
import { judgeCode, setJudgeCode } from "../state/clientToken";
import { ActionBar } from "./ActionBar";
import {
  BadgeIcon, CameraIcon, ClipboardIcon, FlaskIcon, HistoryIcon, LockIcon, PlayIcon, ScanIcon, SettingsIcon, UploadIcon,
} from "./Icons";

export interface StartRequest {
  file: Blob;
  name: string;
  sellerId: string;
  judgeCode: string;
  /** File name of the demo bill this check came from, if any. */
  demoFile?: string;
}

interface Props {
  onStart: (req: StartRequest) => void;
  /** null: not chosen yet, so the demo store is used once the demo list has loaded. */
  initialSeller: string | null;
  /** Last checks kept on this device. */
  recent: HistoryEntry[];
  /** Open an earlier result that is not a demo bill (the demo ones run again from the cache). */
  onOpenRecent: (entry: HistoryEntry) => void;
}

/** Home and upload screen: a card to choose, drop or paste a bill image, then the demo bills. */
export function BillUploader({ onStart, initialSeller, recent, onOpenRecent }: Props) {
  const [file, setFile] = useState<{ blob: Blob; name: string; url: string } | null>(null);
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const [over, setOver] = useState(false);
  const [seller, setSeller] = useState(initialSeller ?? "");
  const [sellerTouched, setSellerTouched] = useState(initialSeller !== null);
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

  // Link the demo store by default, until the person types something else.
  useEffect(() => {
    if (demo && !sellerTouched) setSeller(demo.seller_id);
  }, [demo, sellerTouched]);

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
    setHint("");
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

  async function pasteFromButton() {
    try {
      const items = await navigator.clipboard.read();
      for (const it of items) {
        const type = it.types.find((t) => t === "image/png" || t === "image/jpeg");
        if (type) {
          const blob = await it.getType(type);
          await accept(blob, "ảnh dán");
          return;
        }
      }
      setHint(vi.upload.pasteHint);
    } catch {
      setHint(vi.upload.pasteHint);
    }
  }

  const sellerOk = seller === "" || (seller.length <= 64 && seller.trim() === seller);
  const linked = seller !== "" && sellerOk;

  function start(blob: Blob, name: string, sellerId: string, demoFile?: string) {
    setJudgeCode(showJudge ? code.trim() : "");
    onStart({ file: blob, name, sellerId, judgeCode: showJudge ? code.trim() : "", demoFile });
  }

  async function tryDemo(s: DemoScenario) {
    if (!s.file || !demo) return;
    try {
      const res = await fetch(`/demo/${encodeURIComponent(s.file)}`);
      if (!res.ok) throw new Error(String(res.status));
      // A demo bill that says so is sent with no seller: the ledger is not consulted.
      start(await res.blob(), s.file, s.no_ledger ? "" : (s.seller_id ?? demo.seller_id), s.file);
    } catch {
      setError(vi.errors.network);
    }
  }

  const scenarios = (demo?.scenarios ?? []).filter((s) => s.file);

  function openRecent(e: HistoryEntry) {
    const s = e.demoFile ? scenarios.find((x) => x.file === e.demoFile) : undefined;
    if (s) void tryDemo(s);
    else onOpenRecent(e);
  }
  const ledgerText = !linked
    ? vi.ledgerBar.unlinked
    : demo && seller === demo.seller_id
      ? vi.ledgerBar.linkedDemo
      : vi.ledgerBar.custom(seller);

  return (
    <>
      <div className="stack">
        <p className="ledger-bar" data-linked={linked} role="status">
          <span className="dot-state" aria-hidden="true" />
          <span>{ledgerText}</span>
        </p>

        <div>
          <h1>{vi.upload.title}</h1>
          <p className="small" style={{ marginTop: 6 }}>{vi.upload.hint}</p>
        </div>

        <div
          className="drop"
          data-over={over}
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
          {file ? (
            <img src={file.url} alt="Ảnh bill đã chọn" />
          ) : (
            <span className="drop-icon" aria-hidden="true">
              <UploadIcon size={24} />
            </span>
          )}
          <div>
            <p className="drop-title">{file ? vi.upload.chosen(file.name) : vi.upload.dropTitle}</p>
            <p className="small">{file ? vi.upload.change : vi.upload.dropSub}</p>
          </div>
          <div className="drop-actions">
            <button type="button" className="pick" onClick={() => input.current?.click()}>
              <CameraIcon size={18} />
              {vi.upload.pick}
            </button>
            <button type="button" className="icon-btn" aria-label={vi.upload.pasteLabel} onClick={() => void pasteFromButton()}>
              <ClipboardIcon size={20} />
            </button>
          </div>
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg"
            className="sr-only"
            tabIndex={-1}
            aria-label={vi.upload.choose}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void accept(f, f.name);
              e.target.value = "";
            }}
          />
          <p className="privacy">
            <LockIcon size={14} />
            <span>{vi.upload.privacy}</span>
          </p>
        </div>
        {hint ? <p className="small" role="status">{hint}</p> : null}
        {error ? (
          <p className="inline-error" role="alert">
            {error}
          </p>
        ) : null}

        {recent.length > 0 ? (
          <section className="stack" aria-labelledby="recent-title">
            <div className="list-title">
              <h2 id="recent-title" className="h-icon"><HistoryIcon size={18} />{vi.upload.recentTitle}</h2>
            </div>
            <ul className="demo-list">
              {recent.map((e) => (
                <li key={e.checkId}>
                  <button type="button" onClick={() => openRecent(e)} aria-label={`${vi.upload.recentOpen}: ${e.title}`}>
                    <span>
                      <span className="demo-amount">{e.amount === null ? "—" : formatVnd(e.amount)}</span>
                      <span className="demo-sub">{shortTime(e.at)}</span>
                    </span>
                    <span className={`recent-chip tone-${e.tone}`}>{e.title}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="small">{vi.upload.recentNote}</p>
          </section>
        ) : null}

        {scenarios.length > 0 ? (
          <section className="stack" aria-labelledby="demo-title">
            <div className="list-title">
              <h2 id="demo-title" className="h-icon"><FlaskIcon size={18} />{vi.upload.demoTitle}</h2>
            </div>
            <ul className="demo-list">
              {scenarios.map((s, i) => (
                <li key={s.file}>
                  <button type="button" onClick={() => void tryDemo(s)}>
                    <span className="thumbbox">
                      <img src={`/demo/${encodeURIComponent(s.file ?? "")}`} alt="" />
                      <span>
                        <span className="demo-amount">
                          {typeof s.amount_on_image === "number" ? formatVnd(s.amount_on_image) : vi.upload.demoItem(i + 1, "")}
                        </span>
                        <span className="demo-sub">{s.label ?? vi.upload.demoItem(i + 1, s.txn_id ?? "")}</span>
                      </span>
                    </span>
                    <span className="demo-go"><PlayIcon size={12} />{vi.upload.demoOpen}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="small">
              {vi.upload.demoNote} {vi.simulated}.
            </p>
          </section>
        ) : null}

        <details className="advanced">
          <summary><span className="h-icon"><SettingsIcon size={18} />{vi.upload.advanced}</span></summary>
          <div className="stack">
            <div className="field">
              <label htmlFor="seller">{vi.upload.seller}</label>
              <input
                id="seller"
                value={seller}
                maxLength={64}
                autoComplete="off"
                aria-describedby="seller-help"
                aria-invalid={!sellerOk}
                onChange={(e) => {
                  setSellerTouched(true);
                  setSeller(e.target.value);
                }}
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
                <BadgeIcon size={16} />
                {vi.upload.judge}
              </button>
            )}
          </div>
        </details>
      </div>
      <ActionBar>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!file || !sellerOk}
          onClick={() => file && start(file.blob, file.name, seller)}
        >
          <ScanIcon size={20} />
          {vi.upload.start}
        </button>
      </ActionBar>
    </>
  );
}
