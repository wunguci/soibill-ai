// Forensics of the four demo bills, computed once with the same model and the same locked threshold
// (scripts/precompute-demo-forensics.py). Demo answers come from a cache and their images are not kept, so the
// on-demand route cannot run for them. Only the yes/no against the locked threshold is stored.
import type { CheckResult } from "../types/check";

export interface DemoForensicsEntry {
  image_above_threshold: boolean;
  /** File name of the precomputed heat map (in /demo/), present only when above the locked threshold. */
  heatmap?: string;
}

export interface DemoForensicsFile {
  scenarios: Record<string, DemoForensicsEntry>;
}

export async function loadDemoForensics(): Promise<DemoForensicsFile | null> {
  try {
    const res = await fetch("/demo/forensics.json");
    return res.ok ? ((await res.json()) as DemoForensicsFile) : null;
  } catch {
    return null;
  }
}

/** The result shown for a demo bill: forensics filled in from the precomputed entry. A copy; the verdict
 * and everything else stay as returned. Anything that is not a cached answer is returned unchanged. */
export function applyPrecomputed(result: CheckResult, entry: DemoForensicsEntry | undefined): CheckResult {
  if (!entry || !result.cached || result.forensics_state === "DONE") return result;
  return {
    ...result,
    forensics_state: "DONE",
    forensics: {
      ...result.forensics,
      status: "OK",
      image_above_threshold: entry.image_above_threshold,
      heatmap_url: entry.heatmap ? `/demo/${entry.heatmap}` : null,
    },
    pipeline: { ...result.pipeline, forensics: { ...result.pipeline.forensics, forensics_status: "OK" } },
  };
}

/** Whether the on-demand button applies: not a cached demo answer, and not done yet. */
export function canRunForensics(result: CheckResult): boolean {
  return !result.cached && (result.forensics_state === "SKIPPED" || result.forensics_state === "FAILED");
}
