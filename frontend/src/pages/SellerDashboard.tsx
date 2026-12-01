import { useEffect, useState } from "react";
import type { CheckResult } from "../types/check";
import { vi } from "../i18n/vi";
import {
  ApiError, NetworkError, deleteCheck, getCheck, postCheck, requestUpload, runForensics, uploadImage,
} from "../api/soibillApi";
import { applyPrecomputed, canRunForensics, loadDemoForensics } from "../lib/demoForensics";
import { addHistory, entryFromResult, loadHistory, removeHistory, type HistoryEntry } from "../lib/history";
import { checkFile } from "../lib/image";
import { deriveStatus } from "../lib/status";
import { ActionBar } from "../components/ActionBar";
import { BackIcon, RefreshIcon, ScanIcon, TrashIcon } from "../components/Icons";
import { BillUploader, type StartRequest } from "../components/BillUploader";
import { ErrorPanel, type ShownError } from "../components/ErrorPanel";
import { ResultCard } from "../components/ResultCard";
import { WaitScreen } from "../components/WaitScreen";

type Screen =
  | { kind: "home" }
  | { kind: "wait"; step: 0 | 1 | 2 }
  | { kind: "result"; result: CheckResult; imageUrl: string | null; precomputed: boolean }
  | { kind: "error"; error: ShownError; request: StartRequest | null };

function toShownError(e: unknown): ShownError {
  if (e instanceof ApiError) return { code: e.code, message: e.message, retryAfterS: e.retryAfterS };
  if (e instanceof NetworkError) {
    const message = e.kind === "no_api" ? vi.errors.noApi : e.kind === "upload" ? vi.errors.uploadFailed : vi.errors.network;
    return { code: e.kind, message, retryAfterS: null };
  }
  return { code: "INTERNAL_ERROR", message: vi.errors.unknown, retryAfterS: null };
}

/** Seller app: upload, wait, result, error. */
export function SellerDashboard() {
  const [screen, setScreen] = useState<Screen>({ kind: "home" });
  const [announce, setAnnounce] = useState("");
  const [deleteState, setDeleteState] = useState<"idle" | "busy" | "done" | "failed">("idle");
  const [lastSeller, setLastSeller] = useState<string | null>(null);
  const [recent, setRecent] = useState<HistoryEntry[]>(() => loadHistory());
  const [forensicsBusy, setForensicsBusy] = useState(false);

  useEffect(() => () => {
    if (screen.kind === "result" && screen.imageUrl) URL.revokeObjectURL(screen.imageUrl);
  }, [screen]);

  async function run(req: StartRequest) {
    setLastSeller(req.sellerId);
    setDeleteState("idle");
    setAnnounce(vi.wait.title);
    try {
      const check = await checkFile(req.file);
      if (!check.ok) {
        throw new ApiError(0, check.reason === "format" ? "UNSUPPORTED_FORMAT" : "IMAGE_TOO_LARGE",
          check.reason === "format" ? vi.upload.badFormat : vi.upload.badSize);
      }
      setScreen({ kind: "wait", step: 0 });
      const ticket = await requestUpload(check.kind, req.judgeCode);
      setScreen({ kind: "wait", step: 1 });
      await uploadImage(ticket, req.file);
      setScreen({ kind: "wait", step: 2 });
      const result = await postCheck({
        image_key: ticket.image_key,
        ...(req.sellerId ? { seller_id: req.sellerId } : {}),
        ...(req.judgeCode ? { judge_code: req.judgeCode } : {}),
      });
      const status = deriveStatus(result);
      setAnnounce(`${result.cached ? vi.result.cached + ". " : ""}${status.title}. ${result.stop_point}`);
      setRecent(addHistory(entryFromResult(result, req.demoFile ?? null)));
      // A demo bill is answered from the cache and its image is not kept, so its forensics was computed ahead.
      let shown = result;
      if (result.cached && req.demoFile) {
        shown = applyPrecomputed(result, (await loadDemoForensics())?.scenarios[req.demoFile]);
      }
      setForensicsBusy(false);
      setScreen({ kind: "result", result: shown, imageUrl: URL.createObjectURL(req.file), precomputed: shown !== result });
    } catch (e) {
      const error = toShownError(e);
      setAnnounce(`${vi.errors.titles[error.code] ?? vi.errors.generic}. ${error.message}`);
      setScreen({ kind: "error", error, request: req });
    }
  }

  async function openRecent(entry: HistoryEntry) {
    setScreen({ kind: "wait", step: 2 });
    try {
      const result = await getCheck(entry.checkId);
      setAnnounce(`${deriveStatus(result).title}. ${result.stop_point}`);
      setForensicsBusy(false);
      setScreen({ kind: "result", result, imageUrl: null, precomputed: false });
    } catch (e) {
      setRecent(removeHistory(entry.checkId));
      const error = toShownError(e);
      setScreen({ kind: "error", error: { ...error, message: vi.upload.recentFailed }, request: null });
    }
  }

  /** Image forensics on request (about 15 s). The verdict does not change; a failure keeps it and offers a retry. */
  async function startForensics(result: CheckResult, imageUrl: string | null) {
    setForensicsBusy(true);
    setAnnounce(vi.evidence.forensics.running);
    const place = (next: CheckResult) =>
      setScreen((s) =>
        s.kind === "result" && s.result.check_id === result.check_id
          ? { kind: "result", result: next, imageUrl, precomputed: false }
          : s,
      );
    try {
      const updated = await runForensics(result.check_id);
      place(updated);
      setAnnounce(`${vi.evidence.forensics.title}: ${vi.evidence.forensics[updated.forensics.image_above_threshold ? "above" : "below"]}`);
    } catch {
      place({ ...result, forensics_state: "FAILED", forensics: { ...result.forensics, status: "MODEL_UNAVAILABLE" } });
      setAnnounce(vi.evidence.forensics.failed);
    } finally {
      setForensicsBusy(false);
    }
  }

  async function remove(result: CheckResult) {
    if (!window.confirm(vi.result.confirmDelete)) return;
    setDeleteState("busy");
    try {
      await deleteCheck(result.check_id);
      setRecent(removeHistory(result.check_id));
      setDeleteState("done");
      setAnnounce(vi.result.deleted);
      setScreen({ kind: "home" });
    } catch {
      setDeleteState("failed");
      setAnnounce(vi.result.deleteFailed);
    }
  }

  return (
    <>
      <div className="sr-only" aria-live="polite" role="status">
        {announce}
      </div>
      {screen.kind === "home" ? (
        <>
          {deleteState === "done" ? <p className="small" role="status">{vi.result.deleted}</p> : null}
          <BillUploader
            onStart={(req) => void run(req)}
            initialSeller={lastSeller}
            recent={recent}
            onOpenRecent={(e) => void openRecent(e)}
          />
        </>
      ) : null}
      {screen.kind === "wait" ? <WaitScreen step={screen.step} /> : null}
      {screen.kind === "result" ? (
        <>
          <ResultCard
            result={screen.result}
            imageUrl={screen.imageUrl}
            forensics={{
              canRun: canRunForensics(screen.result),
              busy: forensicsBusy,
              precomputed: screen.precomputed,
              onRun: () => void startForensics(screen.result, screen.imageUrl),
            }}
          />
          {deleteState === "failed" ? <p className="inline-error" role="alert">{vi.result.deleteFailed}</p> : null}
          <ActionBar>
            <button type="button" className="btn btn-primary" onClick={() => setScreen({ kind: "home" })}>
              <ScanIcon size={18} />
              {deriveStatus(screen.result).key === "unreadable" ? vi.result.retake : vi.result.newCheck}
            </button>
            {screen.result.cached ? null : (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={deleteState === "busy"}
                onClick={() => void remove(screen.result)}
              >
                <TrashIcon size={18} />
                {deleteState === "busy" ? vi.result.deleting : vi.result.delete}
              </button>
            )}
          </ActionBar>
        </>
      ) : null}
      {screen.kind === "error" ? (
        <>
          <ErrorPanel error={screen.error} />
          <ActionBar>
            <button type="button" className="btn btn-primary" onClick={() => setScreen({ kind: "home" })}>
              <BackIcon size={18} />
              {vi.errors.back}
            </button>
            {screen.request && !["RATE_LIMITED", "DAILY_CAPACITY", "LIFETIME_CAPACITY", "UPLOAD_CAPACITY"].includes(screen.error.code) ? (
              <button type="button" className="btn btn-secondary" onClick={() => screen.request && void run(screen.request)}>
                <RefreshIcon size={18} />
                {vi.errors.retry}
              </button>
            ) : null}
          </ActionBar>
        </>
      ) : null}
    </>
  );
}
