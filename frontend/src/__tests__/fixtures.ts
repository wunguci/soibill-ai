import type { CheckResult, FieldEntry } from "../types/check";

const FIELD_NAMES: FieldEntry["name"][] = [
  "txn_id", "amount_vnd", "datetime", "sender_name", "receiver_name", "receiver_account_last4",
];

/** A valid CheckResult shape; override the parts a test needs. */
export function makeResult(over: Partial<CheckResult> = {}): CheckResult {
  const base: CheckResult = {
    check_id: "chk_20261128_0001",
    created_at: "2026-11-28T10:00:00+07:00",
    expires_at: "2026-12-05T10:00:00+07:00",
    verdict: "RECEIVED",
    verdict_vi: "Đã nhận tiền",
    risk: 0.0751,
    risk_raw: 0.0751,
    risk_level: "low",
    risk_source: "rules_only",
    risk_calibrated: false,
    reduced_confidence: true,
    flags: ["FUSION_MODEL_UNAVAILABLE"],
    ledger: {
      status: "match", reason: "NONE", txn_id: "VM26112986870",
      matched_on: ["txn_id", "amount_vnd"], mismatched_fields: [], matched_count: 2, compared_count: 5,
    },
    fields: FIELD_NAMES.map((name) => ({
      name, value: name === "amount_vnd" ? "1.250.000 đ" : "x", line_id: 1, bbox: null,
      ledger_value: name === "amount_vnd" ? "1250000" : null,
      ledger_check: name === "receiver_name" ? "not_compared" : "match", forensic_score: null,
    })),
    consistency: [],
    forensics: {
      image_score: null, image_key_field: null, image_above_threshold: null, heatmap_key: null,
      heatmap_url: null, image_url: null, highlight: null, status: "SKIPPED_NOT_DEPLOYED",
    },
    pipeline: {
      reader: { reader_status: "OK", read_fields: 9, total_fields: 9 },
      ledger: { status: "match" },
      consistency: { passed_count: 11, applicable_count: 11, brand: "vi_mau" },
      forensics: { forensics_status: "SKIPPED_NOT_DEPLOYED", missing_key_fields: [] },
      fusion: {
        hard_rules_applied: [], risk_source: "rules_only",
        layer_status: { reader: "OK", ledger: "OK", consistency: "OK", forensics: "SKIPPED_CONFIRMED_MATCH" },
      },
    },
    explanation_vi: "Sổ ghi nhận khoản thanh toán này, số tiền và mã giao dịch khớp.",
    explanation_source: "template",
    stop_point: "Con số trong sổ là số tiền bạn đã nhận.",
    model_version: null,
    demo: true,
    forensics_state: "SKIPPED",
    timings_ms: { reader: 4200, parallel: 300, ledger: 250, consistency: 120, fusion: 15, explain: 0, store: 20, total: 4800 },
    cached: false,
  };
  return { ...base, ...over };
}
