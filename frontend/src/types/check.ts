// CheckResult returned by POST /check and GET /check/{id} (fusion-and-ui requirement 11,
// with the timings and decisions recorded in docs/DECISIONS.md). Kept in sync by hand.

export type Verdict = "RECEIVED" | "NOT_FOUND" | "TAMPERED_SUSPECTED";
export type RiskLevel = "low" | "medium" | "high";
export type LedgerStatus = "match" | "not_found" | "mismatch" | "no_ledger" | "ambiguous" | "unavailable";
export type ForensicsState = "PENDING" | "DONE" | "FAILED" | "SKIPPED";

export interface LedgerSummary {
  status: LedgerStatus;
  reason: string;
  txn_id: string | null;
  matched_on: string[];
  mismatched_fields: string[];
  matched_count: number;
  compared_count: number;
}

export interface FieldEntry {
  name: "txn_id" | "amount_vnd" | "datetime" | "sender_name" | "receiver_name" | "receiver_account_last4";
  value: string | null;
  line_id: number | null;
  bbox: number[] | null;
  ledger_value: string | null;
  ledger_check: "match" | "mismatch" | "not_compared";
  forensic_score: number | null;
}

export interface ConsistencyEntry {
  rule: string;
  passed: boolean | null;
  applicable: boolean;
  detail: string;
}

export interface ForensicsView {
  image_score: number | null;
  image_key_field: string | null;
  image_above_threshold: boolean | null;
  heatmap_key: string | null;
  heatmap_url: string | null;
  image_url: string | null;
  highlight: { field: string; bbox: number[] | null; score: number } | null;
  status: string;
}

export interface LayerStatus {
  reader: string;
  ledger: string;
  consistency: string;
  forensics: string;
}

export interface Pipeline {
  reader: { reader_status: string; read_fields: number; total_fields: number };
  ledger: { status: LedgerStatus };
  consistency: { passed_count: number; applicable_count: number; brand: string };
  forensics: { forensics_status: string; missing_key_fields: string[] };
  fusion: { hard_rules_applied: string[]; risk_source: "model" | "rules_only"; layer_status: LayerStatus };
}

export interface Timings {
  reader: number;
  parallel: number;
  ledger: number;
  consistency: number;
  fusion: number;
  explain: number;
  store: number;
  total: number;
}

export interface CheckResult {
  check_id: string;
  created_at: string;
  expires_at: string;
  verdict: Verdict;
  verdict_vi: string;
  risk: number | null;
  risk_raw: number | null;
  risk_level: RiskLevel | null;
  risk_source: "model" | "rules_only";
  risk_calibrated: boolean;
  reduced_confidence: boolean;
  flags: string[];
  ledger: LedgerSummary;
  fields: FieldEntry[];
  consistency: ConsistencyEntry[];
  forensics: ForensicsView;
  pipeline: Pipeline;
  explanation_vi: string;
  explanation_source: "template" | "nova";
  stop_point: string;
  model_version: string | null;
  demo: boolean;
  forensics_state: ForensicsState;
  timings_ms: Timings;
  /** True when a demo bill result is served from the server cache (no new check was run). */
  cached: boolean;
}

export interface ApiErrorBody {
  error_code: string;
  message: string;
}

export interface UploadTicket {
  upload_url: string;
  upload_fields: Record<string, string>;
  image_key: string;
}

export interface DemoScenario {
  file: string | null;
  id?: string;
  txn_id?: string;
  amount_on_image?: number | null;
  /** Shown instead of the transaction code when present. */
  label?: string;
  /** True: run this bill with no seller, so the ledger is not consulted. */
  no_ledger?: boolean;
  /** Seller of this bill when it is not the demo store. */
  seller_id?: string;
  /** True: the server runs this bill for real every time (it is not in the demo cache). */
  uncached?: boolean;
  expected_verdict: Verdict;
}

export interface DemoManifest {
  seller_id: string;
  scenarios: DemoScenario[];
}
