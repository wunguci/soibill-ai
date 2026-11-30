# Design Document

## Revision 2026-11-27b: sandbox account constraints (overrides any conflicting text below)

Confirmed by the organizers' FAQ and by `scripts/aws-role-probe.sh` on 2026-11-27 in account <ACCOUNT_ID>, us-east-1:
- Only Amazon Nova models are usable (no Claude, no Marketplace). Reader: `us.amazon.nova-lite-v1:0` (Nova 2 Lite `us.amazon.nova-2-lite-v1:0` is compared on Regression_Set_20). Explainer: `us.amazon.nova-micro-v1:0`. Both are called through the Bedrock Converse API, so request and response handling are unchanged.
- No IAM role can be created. Every Lambda uses `hackathon-bedrock-lambda` (no permissions boundary; its inline policy `HackathonBedrockAccess` covers Bedrock and logs). The template grants S3, DynamoDB and Lambda invocation through resource-based policies (bucket policy, `ResourcePolicy` on each table, `AWS::Lambda::Permission`). The probe verified S3 put/get/presigned GET/delete, 404 on a missing key, DynamoDB put/get/update/query/delete, synchronous and asynchronous Lambda invocation, and Nova Lite and Nova Micro calls. All `Condition: CreateRoles` roles are removed; `ExecutionRoleArn` is required.
- Log groups use the default name `/aws/lambda/<function name>` with 7-day retention.
- Lambda memory is capped at 3,008 MB (2 vCPU); 6,144 and 10,240 MB are rejected.
- No access keys: build and deploy from AWS CloudShell (SAM CLI 1.166, Docker 25, about 9.6 GB free disk, 3.7 GB RAM, 2 vCPU).
- No AWS Budgets resource (Billing blocked; the account freezes at 20 USD). Spend is estimated from logs. All resources are deleted on 15/12/2026.

## Revision 2026-11-27 (overrides any conflicting text below)

Forensics (layer 4) needs 5 to 15 s per bill on a Lambda CPU (notebooks 06b to 06d), so it no longer runs inside `POST /check`:

- **First phase** (`POST /check`, p95 <= 5 s): layer 1, then layers 2 and 3 in parallel, then Fusion_Handler with the Pending_Result as ForensicsResult. `layer_status.forensics` is `SKIPPED_CONFIRMED_MATCH` when Confirmed_Match holds, otherwise `PENDING`. Flags: `FORENSICS_PENDING` while pending, none when skipped. `reduced_confidence` is true while pending, false-able when skipped. The Orchestrator writes the item with Followup_Input, then invokes Forensics_Followup asynchronously (`InvocationType=Event`, payload `{"check_id"}`) unless Confirmed_Match holds. CheckResult gains the top-level key `forensics_state` (`PENDING`, `DONE`, `FAILED`, `SKIPPED`).
- **Follow-up phase** (`aws/lambda/followup.py`, timeout 40 s, 256-512 MB, async retries 0, max event age 60 s): read the item, call layer 4 synchronously (deadline 25 s), call Fusion_Handler on the complete Evidence_Set (explain cutoff 3 s after the call), apply Monotone_Update (Requirement 2.14), write one conditional `UpdateItem` (`forensics_state = PENDING`), remove Followup_Input. The follow-up can never produce RECEIVED (Confirmed_Match is unchanged and Hard rule 1 needs it), so it can only keep the verdict or raise NOT_FOUND to TAMPERED_SUSPECTED.
- **Followup_Input** (item attribute): the layer 4 request and the first-phase Evidence_Set without the OCR_Line list and with `message`, `status_text`, `app_name` values set to null. No full account number, as for the rest of the item.
- **Pure functions added to `orchestrator_logic.py`**: `build_followup_input`, `pending_forensics_result`, `forensics_state_after(layer4_status)`, `monotone_update(stored, followup) -> CheckResult`. `monotone_update` is a Hypothesis target: the result Severity is `max` of the two, RECEIVED never appears unless it was stored, and the keep branch changes only the forensics keys and adds `VERDICT_KEPT_AFTER_FORENSICS`.
- **Seller_App**: while `forensics_state` = `PENDING`, poll `GET /check/{id}` every 2 s for at most 40 s (Requirement 19.10).
- **Roles**: Orchestrator invokes layers 1-3, Fusion_Handler and Forensics_Followup. Forensics_Followup invokes layer 4 and Fusion_Handler and has `GetItem`/`UpdateItem` on Checks_Table. Bedrock permissions cover the inference profile `us.amazon.nova-lite-v1:0` and its foundation-model ARNs.
- **Template**: parameter `ExecutionRoleArn` (default empty). Empty: one least-privilege role per function. Set: every function uses it and the template creates no IAM resource (`Conditions: CreateRoles`). `docs/DEPLOY.md` lists the union of permissions the provided role needs. Region `us-east-1`.
- **Environment**: function names are passed as `READER_FUNCTION`, `LEDGER_FUNCTION`, `CONSISTENCY_FUNCTION`, `FORENSICS_FUNCTION`, `FUSION_FUNCTION`, `FOLLOWUP_FUNCTION` (set by the template, listed in `.env.example`).
- **Measurement**: `timings_ms.total` of the first phase keeps the 5-second target. The follow-up delay (response to `forensics_state` DONE/FAILED) has a p95 target of 20 s (Requirement 17.8).

## Overview

Fusion_Service is layer 5 of SoiBill (Contribution 4), together with the Orchestrator that ties all five layers into one HTTP API, the storage of checks, and the web app (Seller_App and Officer_Console). Layers 1 to 4 (bill-reader, ledger-reconcile, consistency-check, forensics-service) each report evidence only; none of them ever concludes RECEIVED, NOT_FOUND or TAMPERED_SUSPECTED. Fusion_Service is where that boundary ends: it turns the four layers' typed outputs (the Evidence_Set) into exactly one of the three Verdicts, through a fixed pipeline of pure Python functions — Feature_Builder, Risk_Model (or Rules_Only_Scorer), Decision_Table, Hard_Rules — with Hard_Rules always running last and never overridable by any model output. Nova (Amazon Nova on Bedrock) only rewrites an evidence summary into one or two Vietnamese sentences; it has no path to influence `verdict`, `risk`, `risk_level` or `flags`.

The Orchestrator is the only Lambda a client talks to. It serves the HTTP API (`POST /uploads`, `POST /check`, the seller routes, the officer routes), calls layer 1 first, then layers 2 and 3 in parallel, then Fusion_Handler once, then writes the result to `Checks_Table`, all inside a 5-second budget, and finally starts Forensics_Followup asynchronously, which runs layer 4 and updates the stored check. Every partial failure anywhere in that chain degrades to a documented Synthetic_Result or safe default — the Orchestrator never raises an exception out of the handler once a request has passed the input checks of Requirement 1.

```
Seller_App / Officer_Console
        |
        v  HTTPS (API Gateway HTTP API)
   Orchestrator (aws/lambda/orchestrator.py)
        |
        |-- 1. bill-reader (layer 1)                    [sequential, <=3000ms]
        |-- 2. ledger-reconcile (layer 2)   -\
        |-- 3. consistency-check (layer 3)  -/  parallel, <=2200ms (budget-aware)
        |-- 5. Fusion_Handler (aws/lambda/handler_fusion.py)   [forensics = Pending_Result]
        |        Feature_Builder -> Risk_Model | Rules_Only_Scorer -> Decision_Table -> Hard_Rules
        |        -> Explainer (Nova) -> Explanation_Verifier -> CheckResult
        |
        v
   Checks_Table (DynamoDB, TTL 7d)  +  Upload_Bucket (S3, 7d lifecycle)
        |
        |  (only when Confirmed_Match does not hold) async Invoke, InvocationType=Event, {check_id}
        v
   Forensics_Followup (aws/lambda/followup.py, timeout 40 s)
        |-- 4. forensics-service (layer 4)               [sync, <=25000ms]
        |-- 5. Fusion_Handler on the complete Evidence_Set
        |-- Monotone_Update -> conditional UpdateItem on Checks_Table (forensics_state PENDING -> DONE | FAILED)
        v
   Seller_App polls GET /check/{id} every 2 s (max 40 s)
```

Like the three upstream layers, the design goal is "thin handler, pure core, isolated I/O": every function that decides something — the 21-feature vector, the calibrated risk, the Decision_Table rows, the three hard rules, the Explanation_Verifier, the CSV escaper, the clustering function, the Check_Id formatter — is a pure, total function over a typed input, independent of DynamoDB, S3, Bedrock or the system clock (the clock is passed in, never read internally). This is what makes almost the entire decision path Hypothesis-testable without touching AWS, matching Requirement 30 (which is already written in property form) and mirroring the pure/I-O split used in bill-reader, ledger-reconcile and forensics-service.

Code layout (per `tech.md` and the file list in requirements.md):

- `src/soibill/fusion/features.py` — Feature_Builder (21-feature vector, NaN/clip rules)
- `src/soibill/fusion/merger.py` — Risk_Model wrapper (LightGBM + isotonic calibration, Fusion_Artifact load/reuse)
- `src/soibill/fusion/rules.py` — Decision_Table (row evaluation) and Rules_Only_Scorer
- `src/soibill/fusion/hard_rules.py` — Hard_Rules (HR1, HR2, HR3), run last
- `src/soibill/fusion/verdict.py` — CheckResult assembly: wires Feature_Builder -> Risk_Model/Rules_Only_Scorer -> Decision_Table -> Hard_Rules -> Explainer -> Explanation_Verifier into one `build_check_result` entry point
- `src/soibill/fusion/explain.py` — Explainer (Evidence_JSON construction, Nova call, candidate return)
- `src/soibill/fusion/templates.py` — Explanation_Template and Stop_Point fixed text, per Verdict and condition
- `src/soibill/fusion/verifier.py` — Explanation_Verifier (accept/reject rules, forbidden terms, verdict-contradicting phrases)
- `src/soibill/fusion/orchestrator_logic.py` — pure orchestration decisions used by `orchestrator.py`: Synthetic_Result builders, deadline arithmetic, Check_Id formatting/parsing, `queued` rule, Layout_Fingerprint/Cluster functions, CSV field escaping, validation-rule ordering
- `src/soibill/utils/logger.py` — shared Log_Masker (from bill-reader), reused unchanged here
- `src/soibill/config.py` — shared config module; adds `FUSION_MODEL_PATH`, `BEDROCK_EXPLAIN_MODEL_ID`, `RULES_VIOLATION_WEIGHT`, `RULES_LAYOUT_WEIGHT`, the rules-only Threshold_Table, `DAILY_CHECK_LIMIT`, `DEMO_MODE`, `ALLOWED_ORIGIN`, `ALERT_TOPIC_ARN`
- `aws/lambda/orchestrator.py` — Orchestrator (Lambda entry point: all HTTP routes, layer invocation, storage; orchestration only, no decision logic)
- `aws/lambda/handler_fusion.py` — Fusion_Handler (Lambda entry point: receives the Evidence_Set, calls `verdict.build_check_result`, returns the CheckResult content)
- `aws/lambda/followup.py` — Forensics_Followup (asynchronous: layer 4 call, second fusion run, Monotone_Update, conditional update of Checks_Table)
- `aws/template.yaml` — SAM: API Gateway HTTP API, the two new Lambda functions, `Checks_Table`, `Upload_Bucket` (if not already declared by an earlier spec), CloudFront + S3 static site, JWT authorizer, AWS Budgets
- `aws/bedrock/prompts.yaml` — adds the `explanation` prompt
- `docs/API.md` — full route/schema/error documentation
- `frontend/src/` — React + TypeScript + Vite web app (Seller_App and Officer_Console)

## Architecture

### Request flow — `POST /check` (happy path, layers in order)

```mermaid
sequenceDiagram
    participant Seller as Seller_App
    participant GW as API Gateway
    participant Orch as Orchestrator
    participant L1 as bill-reader
    participant L2 as ledger-reconcile
    participant L3 as consistency-check
    participant L4 as forensics-service
    participant Fusion as Fusion_Handler
    participant Table as Checks_Table

    Seller->>GW: POST /uploads
    GW->>Orch: content_type?
    Orch-->>Seller: upload_url, upload_fields, image_key
    Seller->>Seller: PUT image to upload_url (S3 presigned POST)
    Seller->>GW: POST /check {image_key, seller_id?, domain?}
    GW->>Orch: X-Client-Token, body
    Orch->>Orch: validate (Req 1.3-1.5, 15.3, 15.8) in fixed order
    Orch->>L1: image_key (<=3000ms)
    L1-->>Orch: BillReading
    par parallel stage (<=2200ms, budget-aware)
        Orch->>L2: BillReading + seller_id
        L2-->>Orch: ReconcileResult
    and
        Orch->>L3: BillReading
        L3-->>Orch: ConsistencyResult
    end
    Orch->>Orch: assemble Evidence_Set (+layer_status, +ledger_linked)
    Orch->>Fusion: Evidence_Set, explain_cutoff
    Fusion->>Fusion: Feature_Builder -> Risk_Model|Rules_Only_Scorer -> Decision_Table -> Hard_Rules
    Fusion->>Fusion: Explainer (Nova) -> Explanation_Verifier (budget permitting)
    Fusion-->>Orch: CheckResult (no storage fields)
    Orch->>Orch: assign Check_Id, set queued, layout_fingerprint
    Orch->>Table: PutItem (CheckResult + owner_hash + seller_hash + image_key + Followup_Input)
    Orch->>Orch: async Invoke Forensics_Followup {check_id} unless Confirmed_Match
    Orch-->>Seller: 200 CheckResult (forensics_state PENDING or SKIPPED)
```

### Follow-up flow — Forensics_Followup (asynchronous)

```mermaid
sequenceDiagram
    participant Orch as Orchestrator
    participant FU as Forensics_Followup
    participant L4 as forensics-service
    participant Fusion as Fusion_Handler
    participant Table as Checks_Table
    participant Seller as Seller_App

    Orch-)FU: Invoke (Event) {check_id}
    FU->>Table: GetItem(check_id)
    alt absent, expired, deleted or forensics_state != PENDING
        FU->>FU: stop, no write
    else PENDING
        FU->>L4: stored request (image_key, image_size, domain, 5 fields) (<=25000ms)
        L4-->>FU: ForensicsResult (or Pending_Result on timeout/error)
        FU->>Fusion: complete Evidence_Set, explain_cutoff = now + 3000ms
        Fusion-->>FU: follow-up CheckResult content
        FU->>FU: Monotone_Update (keep stored decision if follow-up Severity is lower)
        FU->>Table: UpdateItem ... ConditionExpression forensics_state = PENDING
    end
    loop every 2 s, at most 40 s
        Seller->>Orch: GET /check/{id}
        Orch-->>Seller: current CheckResult (Cache-Control: no-store)
    end
```

### Request flow — partial failure and budget containment

```mermaid
sequenceDiagram
    participant Orch as Orchestrator
    participant L as any layer (1-4)
    participant Fusion as Fusion_Handler

    Note over Orch: total budget 5000ms from request receipt
    Orch->>L: call with per-layer deadline
    alt timeout or raised error
        Orch->>Orch: build Synthetic_Result for that layer<br/>set layer_status = TIMEOUT | ERROR
    else response violates the layer's output interface<br/>(missing key / bad status / wrong type)
        Orch->>Orch: treat as ERROR, same Synthetic_Result
    else response OK
        Orch->>Orch: use the real result
    end
    Note over Orch: layer 1 failure still feeds layers 2-4 a stub BillReading
    Orch->>Fusion: Evidence_Set (built from real + synthetic results), explain_cutoff
    alt Fusion_Handler does not return by 4900ms, or raises
        Orch->>Orch: build safe-default CheckResult<br/>verdict=NOT_FOUND, flags+=FUSION_ERROR, risk=null, reduced_confidence=true
    else Fusion_Handler returns in time
        Orch->>Orch: use the returned CheckResult
    end
    Orch->>Orch: never raise out of handler; always return 200 CheckResult
```

### Request flow — Fusion_Handler internals

```mermaid
sequenceDiagram
    participant Orch as Orchestrator
    participant Handler as Fusion_Handler
    participant FB as Feature_Builder
    participant RM as Risk_Model
    participant RO as Rules_Only_Scorer
    participant DT as Decision_Table
    participant HR as Hard_Rules
    participant Expl as Explainer
    participant Ver as Explanation_Verifier

    Orch->>Handler: Evidence_Set, explain_cutoff
    Handler->>FB: build(Evidence_Set)
    FB-->>Handler: Feature_Vector (21 values, NaN-aware) + EVIDENCE_OUT_OF_RANGE flags
    alt Fusion_Artifact usable
        Handler->>RM: score(Feature_Vector)
        alt raw Risk is NaN/Inf/out-of-range
            Handler->>RO: score(Evidence_Set)
            RO-->>Handler: risk, risk_source=rules_only, flag RISK_INVALID
        else Risk valid
            RM-->>Handler: risk (model), risk_source=model
        end
    else Fusion_Artifact missing/invalid
        Handler->>RO: score(Evidence_Set)
        RO-->>Handler: risk, risk_source=rules_only, flag FUSION_MODEL_UNAVAILABLE
    end
    Handler->>DT: evaluate(Evidence_Set, risk)
    DT-->>Handler: candidate Verdict, risk_level, flags
    Handler->>HR: apply(candidate Verdict, Evidence_Set, risk)
    HR-->>Handler: final Verdict, risk (floored if escalated), hard_rules_applied
    alt budget allows (>=300ms before explain_cutoff) and BEDROCK_EXPLAIN_MODEL_ID set
        Handler->>Expl: evidence_json, prompt
        Expl-->>Handler: candidate string or none (timeout/error/bad JSON)
        Handler->>Ver: verify(candidate, Allowed_Numbers)
        alt accepted
            Ver-->>Handler: explanation_vi, explanation_source=nova
        else rejected or no candidate
            Ver-->>Handler: Explanation_Template text, explanation_source=template, flag EXPLANATION_REJECTED (if rejected)
        end
    else skipped
        Handler->>Handler: Explanation_Template, explanation_source=template
    end
    Handler->>Handler: set stop_point (retake > ledger_unavailable > no_ledger > verdict default)
    Handler-->>Orch: CheckResult
```

### Request flow — seller and officer read/decision routes

```mermaid
sequenceDiagram
    participant Seller as Seller_App
    participant Officer as Officer_Console
    participant Orch as Orchestrator
    participant Table as Checks_Table
    participant Ledger as Ledger_Table (read-only function)
    participant SNS as ALERT_TOPIC_ARN

    Seller->>Orch: GET /check/{id} (X-Client-Token)
    Orch->>Table: GetItem(check_id)
    alt not found, expired, or owner_hash mismatch
        Orch-->>Seller: 404 CHECK_NOT_FOUND
    else owned and fresh
        Orch-->>Seller: 200 CheckResult (fresh presigned URLs)
    end

    Seller->>Orch: GET /ledger?seller_id=...
    Orch->>Ledger: Query (separate IAM role, read-only)
    Ledger-->>Orch: entries
    Orch-->>Seller: 200 masked entries

    Officer->>Orch: GET /officer/queue?filter=... (JWT, Officer group)
    Orch->>Table: Query queue_bucket=Q index
    Orch-->>Officer: 200 queue page + counts

    Officer->>Orch: POST /officer/checks/{id}/decision {decision, note?}
    Orch->>Table: UpdateItem (Decision_Record, push history)
    Orch-->>Officer: 200

    Officer->>Orch: POST /officer/checks/{id}/alert
    alt Decision_Record != CONFIRMED
        Orch-->>Officer: 409 DECISION_REQUIRED
    else CONFIRMED
        Orch->>Table: write alert record
        Orch->>SNS: publish non-accusatory message (no PII)
        Orch-->>Officer: 200
    end
```

### Process boundaries and ownership

- **Orchestrator** (`aws/lambda/orchestrator.py`): every HTTP route, request validation and its fixed ordering (Requirement 1.10), layer invocation with per-layer deadlines, Synthetic_Result substitution on timeout/error/interface violation, Check_Id assignment, Checks_Table writes/reads, presigned URL generation, the ledger read-only routes (served by a logically separate function/role), all `/officer` routes, CORS, throttling awareness, rate limiting. Delegates every actual decision (deadline arithmetic, Synthetic_Result shape, `queued` rule, Check_Id format, Layout_Fingerprint/Cluster computation, CSV escaping, validation ordering) to the pure functions in `orchestrator_logic.py`, so those decisions are testable without a Lambda runtime.
- **Fusion_Handler** (`aws/lambda/handler_fusion.py`): a thin wrapper that validates the Evidence_Set shape, calls `verdict.build_check_result(evidence_set, explain_cutoff)`, and returns the result. Owns no decision logic itself.
- **Feature_Builder** (`fusion/features.py`): pure function Evidence_Set -> 21-value Feature_Vector, with the NaN/clip/flag rules of Requirement 3. Never raises.
- **Risk_Model** (`fusion/merger.py`): owns the Fusion_Artifact (LightGBM model + isotonic calibrator + Threshold_Table), loaded once at process scope; `score()` is the only place that calls into LightGBM/the calibrator.
- **Rules_Only_Scorer** and **Decision_Table** (`fusion/rules.py`): pure functions — Rules_Only_Scorer computes the deterministic fallback Risk; Decision_Table maps (Evidence_Set, Risk) to a candidate Verdict, risk_level and flags, reading no clock, no random source, no network.
- **Hard_Rules** (`fusion/hard_rules.py`): pure function (candidate Verdict, Evidence_Set, Risk, Risk_Source) -> (final Verdict, risk, risk_raw, risk_level, hard_rules_applied). The only place allowed to escalate Severity after the Decision_Table.
- **Explainer** (`fusion/explain.py`): builds the reduced Evidence_JSON, calls Nova once (no retry), parses the JSON response; owns the only Bedrock call in this spec.
- **Explanation_Verifier** (`fusion/verifier.py`): pure function candidate string + Allowed_Numbers -> accept/reject + failed-check letter. Owns the forbidden-term and verdict-contradicting-phrase lists as the single source of truth (Requirement 9.3).
- **Explanation_Template** / **Stop_Point** (`fusion/templates.py`): pure lookup tables, each entry guaranteed (by property test) to itself pass Explanation_Verifier.
- **`verdict.build_check_result`** (`fusion/verdict.py`): the pure composition root wiring the six components above into one CheckResult, independent of Lambda/Bedrock/DynamoDB (Bedrock is called through an injected client so this function is Hypothesis-testable with a mock).

### Why this split

The same "thin handler, pure core, isolated I/O" shape used in bill-reader, ledger-reconcile and forensics-service applies here, with one extra concern specific to this layer: the product's three hard product rules (Requirement 5) must be enforceable by code review as "the last function called, and the only function allowed to raise Severity." Putting Hard_Rules in its own module with a single `apply()` entry point, called from exactly one place (`verdict.build_check_result`, immediately before Explainer), makes that invariant visible in the file structure and testable as an idempotence/monotonicity property (Requirement 30.9) without any mocking. Splitting `orchestrator_logic.py` out of `orchestrator.py` gives the same benefit to the Orchestrator's own non-ML decisions (deadlines, Check_Id format, clustering, CSV escaping) — all of Requirement 30's remaining properties (18, 19) and most of Requirements 1, 2, 12, 13, 14, 15, 22 become pure-function tests over that one module, while `orchestrator.py` itself is only sequencing and AWS SDK calls, verified by a handful of call-order integration tests with mocked layer clients, mirroring how `Ledger_Handler`/`Consistency_Handler`/`Forensics_Handler` were kept thin in the earlier specs.

## Components and Interfaces

### `Feature_Builder` (`fusion/features.py`)

```python
FEATURE_NAMES = (
    "ledger_is_match", "ledger_is_not_found", "ledger_is_mismatch",
    "ledger_is_no_ledger", "ledger_is_ambiguous", "ledger_is_unavailable",
    "ledger_matched_count", "ledger_mismatched_count",
    "consistency_violation_count", "consistency_applicable_count", "layout_distance",
    "score_amount_vnd", "score_datetime", "score_txn_id", "score_receiver",
    "image_score", "matches_phone_screen", "jpeg_recompression_count",
    "exif_present", "exif_software_present", "reader_read_count",
)  # exactly 21, fixed order (Req 3.1)

@dataclass(frozen=True)
class FeatureVector:
    values: tuple[float, ...]   # len == 21, each finite or math.nan
    flags: tuple[str, ...]      # e.g. ("EVIDENCE_OUT_OF_RANGE",) or ()

def build(evidence: "EvidenceSet") -> FeatureVector: ...
    # pure, total, never raises (3.4); NaN-in -> NaN-out with no flag (3.5);
    # out-of-range/infinite-in -> clipped/NaN + EVIDENCE_OUT_OF_RANGE (3.5);
    # forensics_available=False -> features 12-16 forced NaN regardless of source (3.2)

def feature_names_match(artifact_names: tuple[str, ...]) -> bool: ...
    # artifact_names == FEATURE_NAMES exactly (3.6, feeds Risk_Model.is_usable)
```

### `Risk_Model` / `FusionArtifact` (`fusion/merger.py`)

```python
@dataclass(frozen=True)
class ThresholdEntry:
    risk_threshold: float
    medium_threshold: float

@dataclass(frozen=True)
class FusionArtifact:
    model: Any                      # LightGBM Booster
    calibrator: Callable[[float], float]   # isotonic, non-decreasing
    thresholds: dict[tuple[str, bool], ThresholdEntry]  # (regime, forensics_available) -> entry, 4 keys
    model_version: str
    global_seed: int
    lock_date: date
    feature_names: tuple[str, ...]
    training_rows: int

class ArtifactError(Enum):
    FILE_MISSING = "FILE_MISSING"
    PARSE_ERROR = "PARSE_ERROR"
    FEATURE_NAMES_MISMATCH = "FEATURE_NAMES_MISMATCH"
    THRESHOLD_TABLE_INCOMPLETE = "THRESHOLD_TABLE_INCOMPLETE"
    THRESHOLD_OUT_OF_RANGE = "THRESHOLD_OUT_OF_RANGE"
    MODEL_ERROR = "MODEL_ERROR"

_ARTIFACT: FusionArtifact | ArtifactError | None = None   # process-global, loaded once (6.5)

def load_artifact(path: str) -> FusionArtifact | ArtifactError: ...
    # validates feature names (3.6), all 4 threshold entries present, each threshold in
    # [0.0, 1.0] with medium_threshold <= risk_threshold; never raises, returns ArtifactError

def score(artifact: FusionArtifact, vector: "FeatureVector") -> float: ...
    # raw LightGBM output -> calibrator(raw); deterministic to 4dp for same inputs (6.9);
    # monotonic: raising any +1-constrained feature never lowers the result (6.6)

def risk_level(risk: float, entry: ThresholdEntry) -> Literal["low", "medium", "high"]: ...
    # low: risk < medium_threshold; medium: medium_threshold <= risk < risk_threshold;
    # high: risk >= risk_threshold (6.10)

def check_not_stale(lock_date: date, test_run_date: date, filename: str) -> str | None: ...
    # mirrors forensics-service's Threshold_Store.check_not_stale (6.12); evaluation-harness only
```

### `Rules_Only_Scorer` and `Decision_Table` (`fusion/rules.py`)

```python
def rules_only_score(evidence: "EvidenceSet") -> float: ...
    # max of: image_score (if forensics_available); min(1, RULES_VIOLATION_WEIGHT*violation_count);
    # min(1, RULES_LAYOUT_WEIGHT*layout_distance) if not null; 1.0 if ledger.status=="mismatch".
    # each input clipped first; null/NaN/Inf terms omitted; 0.0 if every term omitted (7.1)
    # non-decreasing in image_score and violation_count (7.5); no I/O (7.6)

RULES_ONLY_THRESHOLDS: dict[tuple[str, bool], ThresholdEntry]  # same shape as FusionArtifact.thresholds

@dataclass(frozen=True)
class DecisionOutcome:
    verdict: Literal["RECEIVED", "NOT_FOUND", "TAMPERED_SUSPECTED"]
    risk_level: Literal["low", "medium", "high"]
    flags: frozenset[str]

def retake_condition(evidence: "EvidenceSet") -> bool: ...
def confirmed_match(evidence: "EvidenceSet") -> bool: ...
def reduced_confidence(evidence: "EvidenceSet", risk_source: str) -> bool: ...   # (4.9)

def evaluate(evidence: "EvidenceSet", risk: float, entry: ThresholdEntry) -> DecisionOutcome: ...
    # pure, total; rows evaluated in the fixed order of Req 4.1; reads no clock/random/network (4.13)
```

### `Hard_Rules` (`fusion/hard_rules.py`)

```python
SEVERITY = {"RECEIVED": 0, "NOT_FOUND": 1, "TAMPERED_SUSPECTED": 2}

@dataclass(frozen=True)
class HardRulesOutcome:
    verdict: str
    risk: float          # floored to risk_threshold when HR2/Row-1 escalates (5.8)
    risk_raw: float       # the model/rules-only value, unfloored
    risk_level: str
    hard_rules_applied: tuple[str, ...]   # subset of ("HR1", "HR2"), empty if unchanged (5.7)

def apply(candidate: DecisionOutcome, evidence: "EvidenceSet", risk: float, risk_raw: float,
          entry: ThresholdEntry) -> HardRulesOutcome: ...
    # HR1: verdict RECEIVED only if confirmed_match(evidence); else -> NOT_FOUND (5.2)
    # HR2: ledger.status=="mismatch" and "amount_vnd" in mismatched_fields -> severity>=TAMPERED (5.3)
    # severity(apply(v)) >= severity(v) for every candidate v (5.5)
    # apply(apply(v)) == apply(v) (idempotent, 5.6)
    # identical behavior for risk_source in {"model", "rules_only"} (5.10)
```

### `Explainer` and `Explanation_Verifier` (`fusion/explain.py`, `fusion/verifier.py`)

```python
# explain.py
@dataclass(frozen=True)
class EvidenceJson:
    verdict: str
    risk_level: str
    ledger_status: str
    matched_on: tuple[str, ...]
    mismatched_fields: tuple[str, ...]
    top_forensic_field: str | None
    violated_rules: tuple[str, ...]
    flags: tuple[str, ...]
    reduced_confidence: bool
    allowed_numbers: frozenset[str]
    amount_vnd: str | None          # only when verdict == RECEIVED
    sender_name: str | None          # only when it matches ^[\p{L} .'-]{1,40}$

def build_evidence_json(outcome: HardRulesOutcome, evidence: "EvidenceSet") -> EvidenceJson: ...
    # excludes every free-text field (message, status_text, app_name, OCR text, image) (8.2, 8.3)

def allowed_numbers(evidence: "EvidenceSet", risk: float) -> frozenset[str]: ...
    # amount_vnd digits (plain + thousands-separated), matched_on/mismatched_fields counts,
    # risk rounded to a whole percent (9.4)

class BedrockClient(Protocol):
    def invoke(self, prompt: str, evidence_json: str) -> str: ...   # raises on error/timeout

def explain(evidence_json: EvidenceJson, client: BedrockClient, prompt: str,
            budget_ms_remaining: int) -> str | None: ...
    # None if budget_ms_remaining < 300, BEDROCK_EXPLAIN_MODEL_ID unset, call raises,
    # call exceeds deadline, or response is not JSON with a string explanation_vi (8.1, 8.6-8.8)
    # no retry; logs only input/output token counts (or 0+cause), never the raw response (8.9-8.10)

# verifier.py
FORBIDDEN_TERMS = ("fake", "scam", "fraud", "forged", "counterfeit",
                    "bill giả", "hóa đơn giả", "lừa đảo", "gian lận", "giả mạo", "lừa")
CONTRADICTING_PHRASES = {
    "RECEIVED": ("chưa thấy tiền", "đừng giao hàng", "chưa nhận được tiền"),
    "NOT_FOUND": ("đã nhận tiền", "tiền đã về", "ảnh có dấu hiệu sửa", "ảnh đã bị sửa",
                  "hợp lệ", "chính xác", "đã xác minh"),   # + "valid"/"genuine"/"verified" equivalents
    "TAMPERED_SUSPECTED": ("đã nhận tiền", "tiền đã về", "hợp lệ", "chính xác", "đã xác minh"),
}

class RejectReason(Enum):
    SENTENCE_COUNT = "a"; WORD_COUNT = "b"; FORBIDDEN_TERM = "c"; NUMBER_NOT_ALLOWED = "d"
    VERDICT_WORD_OR_CONTRADICTION = "e"; MARKUP_OR_CONTROL_CHAR = "f"; UNKNOWN_CAPITALIZED_TERM = "g"

def verify(candidate: str, verdict: str, allowed_numbers: frozenset[str],
           allowed_terms: frozenset[str]) -> RejectReason | None: ...
    # None == accepted; checks (a)-(g) of Req 9.1 in order, case-insensitive + Unicode NFC (9.1-9.3)
```

### `templates.py`

```python
def explanation_template(verdict: str, condition: Literal["default", "no_ledger", "retake",
                                                             "ledger_unavailable", "clean_image"]) -> str: ...
    # every (verdict, condition) pair's text passes verify(text, verdict, ...) (9.6, 9.9, 30.11)

def stop_point(verdict: str, retake: bool, ledger_unavailable: bool, no_ledger: bool) -> str: ...
    # precedence: retake > ledger_unavailable > no_ledger > verdict default (9.7)
```

### `verdict.build_check_result` (`fusion/verdict.py`) — composition root

```python
def build_check_result(evidence: "EvidenceSet", explain_cutoff_ms_remaining: int,
                        artifact: FusionArtifact | ArtifactError,
                        bedrock_client: BedrockClient | None) -> "CheckResult": ...
    # 1. vector = Feature_Builder.build(evidence)
    # 2. risk, risk_source = Risk_Model.score(...) if artifact usable and valid, else Rules_Only_Scorer
    # 3. candidate = Decision_Table.evaluate(evidence, risk, threshold_entry)
    # 4. outcome = Hard_Rules.apply(candidate, evidence, risk, risk_raw, threshold_entry)
    # 5. explanation_vi, explanation_source, flags += explain + verify (budget permitting)
    # 6. stop_point, model_version, pipeline/fields/consistency/forensics projections
    # pure aside from the injected bedrock_client call; deterministic except explanation_* (30.13)
```

### `orchestrator_logic.py` — pure Orchestrator decisions

```python
# --- validation ordering (Req 1.10, 13.10, 14.15) ---
class ValidationStep(Enum):
    CLIENT_TOKEN = 1; BODY_SIZE = 2; REQUEST_FIELDS = 3; DAILY_LIMIT = 4; OBJECT_CHECKS = 5; DAILY_COUNTER = 6

def first_failure(checks: dict[ValidationStep, bool]) -> ValidationStep | None: ...
    # returns the lowest-numbered failing step, or None if all pass

# --- deadlines (Req 2.2) ---
@dataclass(frozen=True)
class Deadlines:
    reader_ms: int; parallel_ms: int; explain_ms: int; explain_cutoff_ms: int

def compute_deadlines(elapsed_after_reader_ms: int, explain_start_ms: int) -> Deadlines: ...

# --- Synthetic_Result builders (Req 2.3-2.6) ---
def synthetic_reader() -> "BillReading": ...
def synthetic_ledger(reason: str = "LEDGER_ERROR") -> "ReconcileResult": ...
def synthetic_consistency() -> "ConsistencyResult": ...
def synthetic_forensics() -> "ForensicsResult": ...

# --- Check_Id (Req 1.7, 30.18) ---
def format_check_id(date_: date, counter: int) -> str: ...        # chk_YYYYMMDD_NNNN, counter 1..9999
def parse_check_id(check_id: str) -> tuple[date, int] | None: ...  # inverse of format_check_id

# --- storage rules (Req 12.2, 12.6) ---
def is_queued(verdict: str, flags: frozenset[str]) -> bool: ...
def is_expired(expires_at: int, now: int) -> bool: ...   # expires_at <= now => absent

# --- clustering (Req 22, 30.19) ---
@dataclass(frozen=True)
class LayoutFingerprint:
    brand: str
    failed_rules: tuple[str, ...]            # sorted
    exif_software: str | None
    size_bucket: tuple[int, int]              # (width//100*100, height//100*100)
    jpeg_recompression_count: int | None

def fingerprint(brand: str, failed_rules: Iterable[str], exif_software: str | None,
                 width: int, height: int, jpeg_recompression_count: int | None) -> LayoutFingerprint: ...

@dataclass(frozen=True)
class Cluster:
    cluster_id: str      # first 12 hex chars of sha256(fingerprint tuple)
    size: int
    shop_count: int
    fingerprint: LayoutFingerprint
    check_ids: tuple[str, ...]   # <=50, latest created_at first, ties by check_id asc

def cluster_checks(checks: Iterable["QueuedCheckRecord"]) -> tuple[Cluster, ...]: ...
    # groups >=3 checks from >=2 distinct seller_hash values sharing one fingerprint;
    # deterministic, order-independent (confluence), sorted by size desc then cluster_id (22.5)

# --- CSV export (Req 14.10) ---
def escape_csv_field(value: str) -> str: ...   # prefix with "'" iff value starts with = + - @

# --- env var parsing (Req 16.3) ---
def parse_daily_check_limit(raw: str | None) -> int: ...   # default 200 if missing/invalid (1..100000)
def parse_demo_mode(raw: str | None) -> bool: ...            # default False unless exactly "true"/"false"
```

### Orchestrator HTTP routes (`aws/lambda/orchestrator.py`)

```python
# Seller-facing
def post_uploads(body: dict | None, headers: dict) -> Response: ...                    # Req 1.1
def post_check(body: dict, headers: dict) -> Response: ...                             # Req 1.2-1.10, 2
def get_check(check_id: str, headers: dict) -> Response: ...                            # Req 13.1-13.2
def get_checks(query: dict, headers: dict) -> Response: ...                            # Req 13.3
def delete_check(check_id: str, headers: dict) -> Response: ...                        # Req 13.4-13.5
def get_ledger_status(query: dict) -> Response: ...   # separate role (13.8)            # Req 13.6
def get_ledger(query: dict) -> Response: ...           # separate role (13.8)            # Req 13.7

# Officer-facing (JWT + Officer group required)
def get_officer_queue(query: dict, claims: dict) -> Response: ...                       # Req 14.2-14.3
def get_officer_check(check_id: str, claims: dict) -> Response: ...                     # Req 14.4
def post_officer_decision(check_id: str, body: dict, claims: dict) -> Response: ...     # Req 14.5-14.6
def post_officer_alert(check_id: str, claims: dict) -> Response: ...                    # Req 14.7-14.9
def get_officer_export_csv(query: dict, claims: dict) -> Response: ...                  # Req 14.10
def get_officer_clusters(claims: dict) -> Response: ...                                 # Req 14.11
def get_officer_templates(claims: dict) -> Response: ...                                # Req 14.12
def get_officer_thresholds(claims: dict) -> Response: ...                               # Req 14.13
def get_officer_report(claims: dict) -> Response: ...                                   # Req 14.14
```

### Frontend structure (`frontend/src/`)

```
frontend/src/
  api/
    soibillApi.ts        # thin fetch wrapper: uploadBill(), postCheck(), getCheck(), getChecks(),
                          # deleteCheck(), getLedgerStatus(), getLedger(), officer* calls; attaches
                          # X-Client-Token / Authorization; throws ApiError{error_code, message}
  types/
    check.ts              # CheckResult, LedgerView, ConsistencyEntry, ForensicsView, Pipeline, etc.
                          # mirrors docs/API.md exactly; generated/kept in sync by hand, no `any`
  state/
    clientToken.ts        # crypto.getRandomValues-based token, localStorage persistence (18.8)
  components/
    BillUploader.tsx      # drag/drop, file choice, capture, paste; client-side sniff (18.4)
    ResultCard.tsx        # banner + verdict_vi + explanation_vi + stop_point, verdict-specific layout (19.1-19.6)
    Heatmap.tsx           # overlay at image pixel size, opacity control, alt text (19.8, 23.3)
    EvidenceTable.tsx     # per-field image-vs-ledger table (19.2, 19.4)
    HistoryList.tsx       # paginated list + skeleton/error/empty states (20.1, 20.4-20.5)
  pages/
    SellerDashboard.tsx   # Seller_App: home, upload, result, history, ledger, settings, demo scenarios
    RiskOfficer.tsx        # Officer_Console: queue, detail panel, radar, templates, report, thresholds
  i18n/
    vi.ts                  # all user-facing string keys, Vietnamese text (locale shipped)
  App.tsx                  # route shell, bottom nav (Seller_App) / sidebar (Officer_Console)
  main.tsx                  # entry point
```

The frontend never computes a verdict, a risk level or a threshold: every rendering decision reads `verdict`, `verdict_vi`, `risk`, `risk_level`, `stop_point`, `explanation_vi` straight from the API response (Requirement 23.6), which is enforced by a static grep of `frontend/src/` for numeric-literal comparisons against `risk`, `image_score` or `forensic_score`.

## Data Models

### `EvidenceSet` (internal, passed from Orchestrator to Fusion_Handler)

```json
{
  "bill_reading": { "...": "BillReading, as defined by bill-reader" },
  "ledger": { "...": "ReconcileResult, as defined by ledger-reconcile" },
  "consistency": { "...": "ConsistencyResult, as defined by ledger-reconcile" },
  "forensics": { "...": "ForensicsResult (with image_meta), as defined by forensics-service" },
  "request_time": "2024-11-20T14:05:00+07:00",
  "layer_status": {"reader": "OK", "ledger": "OK", "consistency": "OK", "forensics": "OK"},
  "ledger_linked": true
}
```

### `CheckResult` (JSON, the Requirement 11 interface, returned by `POST /check` and `GET /check/{id}`)

```json
{
  "check_id": "chk_20241120_0007",
  "created_at": "2024-11-20T14:05:00+07:00",
  "expires_at": "2024-11-27T14:05:00+07:00",
  "verdict": "RECEIVED",
  "verdict_vi": "Đã nhận tiền",
  "risk": 0.0421,
  "risk_raw": 0.0421,
  "risk_level": "low",
  "risk_source": "model",
  "risk_calibrated": true,
  "reduced_confidence": false,
  "flags": [],
  "ledger": {"status": "match", "reason": "NONE", "txn_id": "FT24110512345",
             "matched_on": ["amount_vnd", "txn_id", "datetime", "sender_name", "receiver_account_last4"],
             "mismatched_fields": [], "matched_count": 5, "compared_count": 5},
  "fields": [
    {"name": "txn_id", "value": "FT24110512345", "line_id": 3, "bbox": [10, 180, 140, 200],
     "ledger_value": "FT24110512345", "ledger_check": "match", "forensic_score": 0.05},
    "... amount_vnd, datetime, sender_name, receiver_name, receiver_account_last4 ..."
  ],
  "consistency": ["... 11 entries: rule, passed, applicable, detail ..."],
  "forensics": {"image_score": 0.05, "image_key_field": "txn_id", "image_above_threshold": false,
                "heatmap_key": "heatmaps/chk_....png", "heatmap_url": "https://...", "image_url": "https://...",
                "highlight": {"field": "txn_id", "bbox": [10, 180, 140, 200], "score": 0.05}, "status": "OK"},
  "pipeline": {"reader": {"reader_status": "OK", "read_fields": 9, "total_fields": 9},
               "ledger": {"status": "match"},
               "consistency": {"passed_count": 11, "applicable_count": 11, "brand": "vi_mau"},
               "forensics": {"forensics_status": "OK", "missing_key_fields": []},
               "fusion": {"hard_rules_applied": [], "risk_source": "model",
                          "layer_status": {"reader": "OK", "ledger": "OK", "consistency": "OK", "forensics": "OK"}}},
  "explanation_vi": "Sổ cái xác nhận giao dịch này, số tiền và mã giao dịch khớp.",
  "explanation_source": "nova",
  "stop_point": "Số trong sổ cái là số tiền bạn đã nhận.",
  "model_version": "fusion-2024-11-20",
  "demo": false,
  "timings_ms": {"reader": 420, "parallel": 310, "fusion": 18, "explain": 260, "store": 12, "total": 1030}
}
```

Notes tying this to Requirement 11:

- Exactly 22 top-level keys, listed in 11.1; every key is lowercase snake_case (11.10).
- `verdict` is one of the three fixed values; `verdict_vi` is the matching fixed Vietnamese label from the Glossary, never computed (11.2).
- `risk`/`risk_level` are null only in the Orchestrator's safe-default case (Req 2.9); `risk_raw` is the pre-floor value (11.3).
- `fields` is always exactly 6 entries in the fixed order; `receiver_name.ledger_value` is null with `ledger_check = "not_compared"`; `sender_name.forensic_score` is null (11.5).
- `consistency` is always exactly 11 entries in `Rule_Id` order (11.6).
- `forensics.heatmap_url`/`image_url` are presigned GET URLs generated fresh on every read, valid 900 seconds, never stored (11.7, 13.1).
- `pipeline` groups one small summary per layer plus `fusion` (11.8).
- No full account number, OCR text, raw Nova response or `seller_id` anywhere; no generated string contains RECEIVED/NOT_FOUND/TAMPERED_SUSPECTED except the `verdict` value itself, except the lowercase ledger status values which are exempt (11.9).
- `flags` is a lexicographically sorted list of unique upper-case codes (11.10).
- Two runs on the same Evidence_Set and Fusion_Artifact give the same CheckResult except `check_id`, `created_at`, `expires_at`, `heatmap_url`, `image_url`, `timings_ms`, `explanation_vi`, `explanation_source` and the flag `EXPLANATION_REJECTED` (11.12).
- JSON round-trip (`deserialize(serialize(r)) == r`) preserves order and types of `fields` and `consistency` (11.13).

### `Checks_Table` item (DynamoDB, not the same shape as `CheckResult`)

```json
{
  "check_id": "chk_20241120_0007",
  "...CheckResult fields except heatmap_url/image_url...": "...",
  "image_key": "uploads/9f3a1c7b2e4d4a0b8c6f1a2b3c4d5e6f.jpg",
  "owner_hash": "sha256(client_token)",
  "seller_hash": "sha256(seller_id)" ,
  "created_at": 1732086300,
  "expires_at": 1732691100,
  "queued": true,
  "queue_bucket": "Q",
  "queue_time": 1732086300,
  "layout_fingerprint": {"brand": "vi_mau", "failed_rules": [], "exif_software": null,
                          "size_bucket": [1000, 2300], "jpeg_recompression_count": null},
  "decision": null,
  "decision_history": [],
  "alert_sent": false
}
```

Partition key `check_id`; GSIs `owner_hash`+`created_at` and `queue_bucket`+`queue_time` (queue_bucket present only when `queued` is true, set to the constant `"Q"`); TTL on `expires_at`; `created_at`/`expires_at` stored as Unix seconds (12.1, 12.3). `owner_hash`, `seller_hash`, `image_key`, `queued`, `queue_time`, `layout_fingerprint`, `decision`, `decision_history` and `alert_sent` are additional attributes beyond `CheckResult` and are never returned verbatim to a seller (12.7, 22.1).

### `FusionArtifact` file (`FUSION_MODEL_PATH`)

```json
{
  "model_version": "fusion-2024-11-20",
  "global_seed": 42,
  "validation_split_file": "data/splits/val.txt",
  "lock_date": "2024-11-20",
  "feature_names": ["ledger_is_match", "...", "reader_read_count"],
  "training_rows": 48213,
  "thresholds": {
    "linked|forensics_available": {"risk_threshold": 0.71, "medium_threshold": 0.35},
    "linked|forensics_unavailable": {"risk_threshold": 0.66, "medium_threshold": 0.30},
    "no_ledger|forensics_available": {"risk_threshold": 0.60, "medium_threshold": 0.25},
    "no_ledger|forensics_unavailable": {"risk_threshold": 0.55, "medium_threshold": 0.20}
  },
  "model_file": "model.lgb",
  "calibrator_file": "calibrator.json"
}
```

Four Threshold_Table entries, one per `(Regime, Forensics_Available)` combination (6.3); `Risk_Model.load_artifact` rejects (returns `ArtifactError`, never a default) a file that is missing, unparseable, has mismatched `feature_names`, is missing an entry, or holds a threshold outside `[0.0, 1.0]` or with `medium_threshold > risk_threshold` (6.8).

### Rules-only constants (`src/soibill/config.py`)

```python
RULES_VIOLATION_WEIGHT: float   # locked on validation split, documented lock date
RULES_LAYOUT_WEIGHT: float
RULES_ONLY_THRESHOLDS: dict[tuple[str, bool], ThresholdEntry]  # same 4-entry shape as FusionArtifact.thresholds
```

### `evaluation-results.json` (`fusion` key, written by the Evaluation_Harness, read by `GET /officer/report`)

```json
{
  "fusion": {
    "run_date": "2024-11-25",
    "global_seed": 42,
    "auc": {"value": 0.812, "ci95": [0.78, 0.84], "n_genuine": 400, "n_altered": 400,
            "reference_points": {"trufor": 0.751, "doctamper": 0.563, "gpt4o": 0.509}},
    "catch_rate": {"F1": 0.91, "F2": 0.83, "F3_perfect": 0.77, "F3_errors": 0.95, "F4": 0.99},
    "false_alarm_rate": {"linked": 0.008, "no_ledger": 0.009},
    "calibration": {"brier": 0.041, "ece": 0.028},
    "ablation": "... per-config table ...",
    "injection": {"pass": 30, "total": 30, "rejections": 0},
    "member_set_50": {"flagged": 1, "total": 50},
    "latency": {"warm": {"p50": 1900, "p95": 3400}, "cold": {"p50": 4200, "p95": 4900}},
    "cost_per_1000": 9.84,
    "explanation_source_share": {"template": 0.12, "nova": 0.88},
    "demo_scenarios": "... 4 entries, observed vs expected ...",
    "negative_results": ["... K1/K2/K3 entries ..."]
  }
}
```

A missing key at report time is rendered as `NOT_AVAILABLE` naming the key, never filled with a default (Req 14.14, 29.5).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Hard rule 1 — RECEIVED requires Confirmed_Match

For all generated Evidence_Set objects and all Risk values in `[0.0, 1.0]`, the final Verdict returned by `Hard_Rules.apply` is RECEIVED only if `ledger.status == "match"`, `amount_vnd` is in `matched_on`, and `matched_on` holds at least 2 fields.

**Validates: Requirements 5.2, 30.1**

### Property 2: Hard rule 2 — mismatched amount always escalates

For all generated Evidence_Set objects with `ledger.status == "mismatch"` and `amount_vnd` in `mismatched_fields`, the final Verdict is TAMPERED_SUSPECTED whatever the Risk, the forensic scores and the consistency result.

**Validates: Requirements 5.3, 30.2**

### Property 3: Hard_Rules only raise Severity and are idempotent

For all generated candidate Verdicts and Evidence_Set objects, `severity(Hard_Rules.apply(v)) >= severity(v)`, `Hard_Rules.apply(Hard_Rules.apply(v)) == Hard_Rules.apply(v)`, and `hard_rules_applied` names exactly the rule(s) (`HR1`, `HR2`) that changed the Verdict, empty when none did. This holds identically for `risk_source` in `{"model", "rules_only"}`.

**Validates: Requirements 5.1, 5.5, 5.6, 5.7, 5.10, 30.9**

### Property 4: Decision_Table rows and flags are a pure function of the Evidence_Set and Risk

For all generated Evidence_Set objects and Risk values, `Decision_Table.evaluate` selects the candidate Verdict from the first matching row in the fixed order of Requirement 4.1 (mismatch -> Retake_Condition -> Confirmed_Match -> High_Risk-dependent default), and adds exactly the flags documented for that row (`RETAKE_PHOTO`, `NO_LEDGER_REDUCED_CONFIDENCE`, `LEDGER_AMBIGUOUS`, `LEDGER_UNAVAILABLE`, `LEDGER_NOT_CONSULTED`, `LEDGER_MATCH_INCOMPLETE`, `TXN_ID_NOT_COMPARED`, `IMAGE_SIGNALS_DISAGREE`, `CONSISTENCY_VIOLATIONS_PRESENT`), with `ledger.status in {"no_ledger", "ambiguous", "unavailable"}` never producing RECEIVED, and reads no clock, random source or network.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.11, 4.12, 4.13**

### Property 5: reduced_confidence is exactly the documented condition

For all generated Evidence_Set objects and risk_source values, `reduced_confidence` is true if and only if `ledger.status` is `no_ledger`, `ambiguous` or `unavailable`; Forensics_Available is false; `reader_status` is not `OK`; `risk_source` is `rules_only`; or any `layer_status` entry is not `OK` (excluding `SKIPPED_NO_SELLER`).

**Validates: Requirements 4.9, 30.6**

### Property 6: No-ledger and retake conditions never return RECEIVED

For all generated Evidence_Set objects with `ledger.status == "no_ledger"`, the Verdict is never RECEIVED and `reduced_confidence` is true. For all generated Evidence_Set objects where Retake_Condition holds and `ledger.status != "mismatch"`, the Verdict is NOT_FOUND with the flag `RETAKE_PHOTO`.

**Validates: Requirements 4.6, 4.3, 30.6, 30.7**

### Property 7: Invalid Risk is replaced by the rules-only value, never silently used

For all generated Evidence_Set objects and all stub Risk values including NaN, infinite values, and values outside `[0.0, 1.0]`, `build_check_result` replaces the Risk with `Rules_Only_Scorer.score`, sets `risk_source = "rules_only"`, adds the flag `RISK_INVALID`, and returns a `risk` that is a finite number in `[0.0, 1.0]` (never null).

**Validates: Requirements 5.9, 30.4**

### Property 8: Risk_Model and Rules_Only_Scorer are monotonic in the forensic/consistency evidence

For all pairs of Evidence_Set objects that differ only by a larger `forensic_score` on one field (with `image_score` raised to the new maximum Group_Score) or a larger `consistency_violation_count`, `risk(evidence')` is greater than or equal to `risk(evidence)`, `severity(verdict(evidence'))` is greater than or equal to `severity(verdict(evidence))`, and `risk_level(evidence')` is not lower than `risk_level(evidence)`, for both `risk_source` values.

**Validates: Requirements 6.6, 6.2, 7.5, 30.5, 30.15**

### Property 9: A broken or missing Fusion_Artifact always falls back safely

For all generated Evidence_Set objects and all injected `FusionArtifact` failures (missing file, parse error, mismatched feature names, an incomplete or out-of-range Threshold_Table, or the model raising), `build_check_result` uses `Rules_Only_Scorer`, sets `risk_source = "rules_only"`, adds the flag `FUSION_MODEL_UNAVAILABLE`, and still returns a structurally valid CheckResult satisfying Properties 1, 2, 5 and 7.

**Validates: Requirements 6.8, 30.8**

### Property 10: Feature_Builder always returns exactly 21 finite-or-NaN values

For all generated Evidence_Set objects (including every ledger/forensics/reader status, every `layer_status` combination, out-of-range and infinite source values, and `Forensics_Available = False`), `Feature_Builder.build` returns exactly 21 values in the fixed order of Requirement 3.1, each finite or NaN and never infinite; a null, NaN, or out-of-range/infinite source value is encoded exactly per the rule of Requirement 3.5 (NaN stays NaN with no flag; out-of-range is clipped with `EVIDENCE_OUT_OF_RANGE`; infinite becomes NaN with the same flag); and when `Forensics_Available` is false, features 12-16 are NaN regardless of the source values while features 17-20 are read from `ImageMeta` or NaN when absent.

**Validates: Requirements 3.1, 3.2, 3.4, 3.5, 30.14**

### Property 11: Free text never influences the decision path

For all generated Evidence_Set objects and all pairs that differ only in free-text values (`message`, `status_text`, `app_name`, `sender_name`/`receiver_name` display text, OCR line text), `Feature_Builder.build`, `Decision_Table.evaluate`, and `Hard_Rules.apply` return identical output for both members of the pair, and for all pairs of images differing only by injected instruction-like text placed outside every scored field box, the full decision path returns the same `verdict` and a `risk` differing by at most 0.05.

**Validates: Requirements 3.3, 10.1, 10.3, 30.17**

### Property 12: Explanation_Verifier soundness and rejection-sensitivity

For all candidate strings accepted by `Explanation_Verifier.verify`, the string contains none of the `FORBIDDEN_TERMS`, no digit run (after removing `.`, `,` and spaces) outside `Allowed_Numbers`, no verdict code, no contradicting phrase for the given Verdict, at most 2 sentences and at most 40 words. For all strings built by inserting exactly one forbidden term or one digit run outside `Allowed_Numbers` into an accepted string, `verify` rejects the result.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4, 10.4, 30.10**

### Property 13: Every Explanation_Template passes its own verifier

For all generated Evidence_Set objects, the `Explanation_Template` text selected for the resulting Verdict and condition (`default`, `no_ledger`, `retake`, `ledger_unavailable`, `clean_image`) passes `Explanation_Verifier.verify` for that Verdict and that Evidence_Set's `Allowed_Numbers`.

**Validates: Requirements 9.6, 9.9, 30.11**

### Property 14: The Explainer never changes the decision, whatever its outcome

For all generated Evidence_Set objects and all simulated Explainer outcomes (an accepted candidate, a rejected candidate, a timeout, a raised error, or being skipped for insufficient budget), `verdict`, `risk`, `risk_level` and `flags` (except for the single flag `EXPLANATION_REJECTED`) are identical across all five outcomes for the same Evidence_Set.

**Validates: Requirements 8.8, 9.5, 30.12**

### Property 15: CheckResult has the fixed shape and leaks nothing forbidden

For all generated `build_check_result` outputs across every Verdict, risk_source, and layer_status combination, the result has exactly the 22 top-level keys of Requirement 11.1 in lowercase snake_case, `fields` has exactly 6 entries in fixed order with the documented null rules for `receiver_name`/`sender_name`, `consistency` has exactly 11 entries, `flags` is a sorted list of unique upper-case codes, and no generated string (in `flags`, `stop_point`, `explanation_vi`, error `message`, or any `detail`) contains, case-insensitively after Unicode NFC, any `FORBIDDEN_TERM`, "fake", "scam", "fraud", or the strings RECEIVED/NOT_FOUND/TAMPERED_SUSPECTED other than as the `verdict` value itself (the lowercase ledger status values are exempt), and no `explanation_vi` contains a run of 5 or more digits outside `Allowed_Numbers`.

**Validates: Requirements 9.8, 11.1, 11.2, 11.4, 11.5, 11.6, 11.9, 11.10, 30.16**

### Property 16: CheckResult is deterministic except the documented excluded fields, and round-trips through JSON

For all generated Evidence_Set objects and a fixed FusionArtifact, two calls to `build_check_result` produce identical results except `check_id`, `created_at`, `expires_at`, `heatmap_url`, `image_url`, `timings_ms`, `explanation_vi`, `explanation_source`, and the flag `EXPLANATION_REJECTED`; and for all valid CheckResult objects, `deserialize(serialize(r)) == r`, preserving the order and types of `fields` and `consistency`.

**Validates: Requirements 11.3, 11.12, 11.13, 30.13**

### Property 17: timings_ms is internally consistent

For all generated sets of non-negative integer stage durations, the assembled `timings_ms` object has exactly the keys `reader`, `parallel`, `fusion`, `explain`, `store`, `total`, and `total` is greater than or equal to each of the other five.

**Validates: Requirements 2.11**

### Property 18: Synthetic_Result substitution never blocks downstream layers

For all four layers and both failure modes (timeout, raised error) and all documented output-interface violations (missing key, status outside the allowed set, wrong type), the Orchestrator's per-layer failure handling produces exactly the fixed Synthetic_Result shape for that layer, sets the matching `layer_status` entry, and still calls every downstream stage (layers 2-4 after a layer-1 failure; Fusion_Handler after any layer-2/3/4 failure).

**Validates: Requirements 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 30.18**

### Property 19: Fusion_Handler failure always yields the documented safe default

For all generated Evidence_Set objects and all injected Fusion_Handler failures (timeout past 4900ms, or a raised error), the Orchestrator returns a CheckResult with `verdict = "NOT_FOUND"`, the flag `FUSION_ERROR`, `risk = null`, `risk_level = null`, `reduced_confidence = true`, a template explanation and stop_point, and the Orchestrator never returns RECEIVED and never raises out of the handler for any input that passed Requirement 1's checks.

**Validates: Requirements 2.9, 2.10**

### Property 20: Validation rule ordering always reports the first failure

For all generated requests violating two or more of the six ordered validation rules of Requirement 1.10 simultaneously (and the analogous orderings in Requirement 13.10 and 14.15), `first_failure` returns exactly the lowest-numbered failing rule, and the Check_Id counter is incremented only when rules 1-5 have all passed.

**Validates: Requirements 1.10, 13.10, 14.15**

### Property 21: Check_Id format and parse/format inverse

For all counter values from 1 to 9999 and all dates, `format_check_id` returns a string matching `^chk_[0-9]{8}_[0-9]{4}$`, and `parse_check_id(format_check_id(d, n)) == (d, n)`.

**Validates: Requirements 1.7, 30.18**

### Property 22: queued and expiry rules are exact biconditionals

For all generated `(verdict, flags)` pairs, `is_queued` is true if and only if `verdict` is NOT_FOUND or TAMPERED_SUSPECTED, or `verdict` is RECEIVED and `flags` contains `IMAGE_SIGNALS_DISAGREE` or `CONSISTENCY_VIOLATIONS_PRESENT`. For all generated `(expires_at, now)` pairs, `is_expired` is true if and only if `expires_at <= now`.

**Validates: Requirements 12.2, 12.6**

### Property 23: Clustering is deterministic, order-independent, and respects the size/shop thresholds

For all generated sets of queued, TAMPERED_SUSPECTED checks with varying `layout_fingerprint` and `seller_hash` values, `cluster_checks` returns a Cluster for a fingerprint group if and only if that group has at least 3 checks and at least 2 distinct non-null `seller_hash` values, each `cluster_id` is the first 12 hex characters of the SHA-256 of that group's fingerprint tuple, the result is sorted by `size` descending then `cluster_id`, `check_ids` holds at most 50 entries with the latest `created_at` first (ties by `check_id` ascending), and running `cluster_checks` on any permutation of the same input set returns the identical result.

**Validates: Requirements 22.1, 22.2, 22.3, 22.5, 30.19**

### Property 24: CSV export escapes formula-injection characters and nothing else

For all generated strings, `escape_csv_field` prefixes the value with a leading apostrophe if and only if the value starts with `=`, `+`, `-` or `@`, and leaves every other string unchanged.

**Validates: Requirements 14.10**

### Property 25: Officer queue counts and decision history are exact

For all generated sets of queue items, `counts` for each filter (`all`, `tampered`, `not_found`, `no_ledger`) equals the number of items the matching predicate of Requirement 14.3 selects. For all generated sequences of Decision_Record writes on one check, the latest decision is returned as current and every earlier decision is preserved in `decision_history`; an alert is accepted if and only if the current decision is `CONFIRMED`.

**Validates: Requirements 14.2, 14.3, 14.5, 14.6, 14.7**

### Property 26: Ownership and pagination on seller routes

For all generated sets of checks across multiple `owner_hash` values, `GET /checks` returns only the checks matching the caller's `owner_hash`, ordered by `created_at` descending, paginated consistently through `next_cursor`; a `GET`/`DELETE` on a check belonging to a different `owner_hash`, or on an expired or deleted check, returns `CHECK_NOT_FOUND`.

**Validates: Requirements 13.2, 13.3, 13.4, 13.5**

### Property 27: Log masking never leaks a masked value verbatim

For all generated log lines constructed from a `BillReading`-like fixture containing an account number, a `sender_name` or a `receiver_name`, the masked value produced by `Log_Masker` never contains the original value as a substring, and searching the full set of generated log lines for the original value returns zero matches.

**Validates: Requirements 16.1, 30.16**

### Property 28: Environment variable parsing falls back to the documented default

For all string and `None` values supplied for `DAILY_CHECK_LIMIT`, `parse_daily_check_limit` returns that integer when it is a valid integer in `[1, 100000]`, and returns 200 otherwise. For all values supplied for `DEMO_MODE`, `parse_demo_mode` returns `True` only for `"true"` (case-insensitive) and `False` for every other value, including absence.

**Validates: Requirements 16.3**

### Property 29: A stale Fusion_Artifact lock date is always refused, and a second test-split run is always refused

For all `(lock_date, test_run_date)` pairs with `lock_date > test_run_date`, `check_not_stale` returns an error message naming the file and both dates. For all `(first_run_completed, second_run_attempted)` states, a second test-split run is refused with a non-zero exit when a first run has already completed, and the first run's stored results are left unchanged.

**Validates: Requirements 6.12, 25.2**

### Property 30: Frontend string escaping never renders raw HTML

For all generated strings (including HTML tags, script tags, and control characters), the frontend's render-time escaping function returns a string that, when inserted into the DOM, produces no executable markup and no unescaped `<`/`>`/`&` characters outside of the function's own escaped output.

**Validates: Requirements 23.8**

### Property 31: Monotone_Update never lowers Severity and never introduces RECEIVED

For all pairs of a stored first-phase CheckResult with a Verdict other than RECEIVED and a follow-up CheckResult, `monotone_update` returns a CheckResult whose Severity equals the larger of the two Severities, whose Verdict is never RECEIVED, and which contains no `FORENSICS_PENDING` flag. When the follow-up Severity is lower, the decision keys of the stored result are unchanged, only `forensics`, `pipeline.forensics`, `pipeline.fusion.layer_status.forensics` and the `forensic_score` values differ, and the flag `VERDICT_KEPT_AFTER_FORENSICS` is present.

**Validates: Requirements 2.14, 2.15**

### Reflection on property consolidation

- Requirements 4.2, 4.3, 4.4, 4.6, 4.7, 4.8, 4.11, 4.12 and 4.13 all describe sub-cases or qualities of the single `Decision_Table.evaluate` function (which row fires, which flag is added, purity); they are merged into Property 4 rather than stated once per row, mirroring how forensics-service merged its own shape/status sub-criteria.
- Requirements 5.1, 5.5, 5.6, 5.7 and 5.10 all describe the same `Hard_Rules.apply` function from different angles (ordering, monotonic severity, idempotence, the applied-rules list, and the model/rules-only code-path equivalence); they are merged into Property 3, with HR1 and HR2 split out as their own standalone Properties 1 and 2 because the requirements document itself (30.1, 30.2) and the product's "two numbered hard rules" framing call for them to be independently nameable and independently falsifiable.
- Requirements 6.2, 6.6 and 7.5 (calibrator monotonicity, Risk_Model's +1-feature monotonicity, Rules_Only_Scorer's non-decreasing behavior) are one monotonicity idea applied to three scorers; merged into Property 8 with the scorer as a parameter, exactly as Requirement 30.5/30.15 already state it generically.
- Requirements 6.8 and 30.8 (artifact failure fallback) subsume 7.3 (rules-only path obeys the same Decision_Table/Hard_Rules) because Property 9 already asserts the fallback output satisfies Properties 1, 2, 5 and 7, which is the formal way of saying "the fallback never returns RECEIVED without Confirmed_Match."
- Requirements 3.1, 3.2, 3.4 and 3.5 are one Feature_Builder correctness statement (shape, null/NaN/clip rules, purity) and are merged into Property 10; Requirement 3.6 (feature-name mismatch makes the artifact unusable) is covered procedurally by Property 9's fallback-trigger list rather than restated.
- Requirements 3.3, 10.1 and 10.3 (no free text in features/decisions; injected text doesn't change the verdict) are the same "free text has no influence" idea at three requirement numbers and are merged into Property 11, matching Requirement 30.17's own framing.
- Requirements 9.1 through 9.4 (the seven accept/reject checks, the forbidden-term list, the contradicting-phrase list, Allowed_Numbers) are one verifier-soundness statement and are merged into Property 12, with the mutation-based rejection-sensitivity half kept explicit because it is a distinctly different kind of assertion (inserting a violation must flip acceptance to rejection) called out by name in Requirement 30.10.
- Requirements 9.8, 11.2, 11.4, 11.5, 11.6, 11.9 and 11.10 (no forbidden/accusatory text anywhere, the verdict/verdict_vi pairing, the fields/consistency shapes, no leaked PII, flags format) are one "shape + forbidden content" statement about the whole CheckResult and are merged into Property 15, matching forensics-service's Property 22 + Property 25 pattern but combined here because Requirement 30.16 already treats shape and forbidden-content as one property.
- Requirement 11.14 (docs/API.md completeness) and Requirement 6.1/6.3/6.4/6.5/6.7/6.9/6.11/7.2/7.6 (monotone-constraint declaration, threshold-locking procedure, artifact metadata recording, load-once reuse, no-hardcoded-threshold, rules-only constant documentation, no-training-on-user-data, no-I/O-in-Rules_Only_Scorer) are training-time facts, process-lifecycle behaviors, or static/doc/grep checks with no meaningfully varying input space; they are covered by the static checks and example tests in the Testing Strategy below, not by Hypothesis properties, following the IaC/config/one-shot exclusions in the PBT guidance.
- Requirements 2.1 and 2.2 (call order: reader first, then layers 2 and 3 in parallel, then Fusion_Handler, then the asynchronous Forensics_Followup) describe a fixed sequencing/wiring fact with no input-driven branching beyond what Properties 18 and 19 already cover for the failure paths; the happy-path ordering is verified by a call-order unit test against mocked layer clients, not a Hypothesis property.
- Requirements 15.1-15.7, 16.4-16.10, 17 (all of it), and Requirements 18 through 21 and 23 (except 23.8) describe infrastructure declarations (API Gateway routes, throttling, CORS, budgets, IAM roles, S3 lifecycle), real-system performance/cost measurements, or UI rendering/accessibility behavior with no pure "for all inputs" transformation; per the PBT exclusion rules for IaC, configuration, and UI rendering, these are covered by snapshot/example/accessibility-audit tests and the Evaluation_Harness, not by Hypothesis properties. The one exception already pulled out is Requirement 23.8 (Property 30), because string-escaping is a genuine pure sanitization function with a large, meaningful input space.
- Requirements 24 (demo scenarios), 25.1/25.3-25.9, 26, 27, 28 and 29 are evaluation-harness procedures operating on fixed, small example sets or real trained models/deployed infrastructure; they are not generatable "for all inputs" properties and are covered under "Evaluation harness" in the Testing Strategy, with Requirement 25.2 (the single-test-split-run rule) pulled out as Property 29 because, like forensics-service's own Property 29, it is a genuinely pure state-transition rule independent of any dataset.

## Error Handling

| Stage | Failure | Result | Notes |
|---|---|---|---|
| `POST /uploads` | invalid `content_type` or body | 400 `INVALID_REQUEST` | no presigned POST issued (1.1) |
| `POST /uploads` | invalid `X-Client-Token` | 401 `UNAUTHORIZED` | checked before body validation (1.1) |
| `POST /check` | invalid `X-Client-Token` | 401 `UNAUTHORIZED` | validation step 1 (1.10) |
| `POST /check` | body > 16,384 bytes | 413 `INVALID_REQUEST` | validation step 2; the only 413 that is `INVALID_REQUEST` (15.8) |
| `POST /check` | missing/invalid `image_key`/`seller_id`/`domain` | 400 `INVALID_REQUEST` | validation step 3 (1.4) |
| `POST /check` | daily `Client_Token` limit reached | 429 `RATE_LIMITED` + `Retry-After` | validation step 4 (15.3) |
| `POST /check` | object wrong format / too large / undecodable | 415/413/422 | validation step 5; object deleted, no layer called, no check written (1.5) |
| `POST /check` | daily Check_Id counter exhausted | 429 `DAILY_CAPACITY` | validation step 6, last to be checked (1.7) |
| Layer 1 | timeout (>3000ms) or raised error | Synthetic BillReading, `layer_status.reader = TIMEOUT|ERROR` | layers 2-4 still called with the stub (2.3) |
| Layer 2/3/4 | timeout (>2200ms budget-aware) or raised error | matching Synthetic_Result | Fusion_Handler still called (2.4-2.6) |
| Any layer | output violates its interface | treated as `ERROR`, Synthetic_Result used | (2.8) |
| Fusion_Handler | timeout (>4900ms total) or raised error | safe-default CheckResult, `verdict=NOT_FOUND`, flag `FUSION_ERROR` | never RECEIVED (2.9) |
| Fusion_Artifact | missing/corrupt/mismatched/stale | `Rules_Only_Scorer` used, flag `FUSION_MODEL_UNAVAILABLE` | valid CheckResult still returned (6.8) |
| Risk | NaN/Inf/out-of-range | replaced by Rules_Only_Scorer value, flag `RISK_INVALID` | (5.9) |
| Nova call | timeout, error, bad JSON | `Explanation_Template` used, `explanation_source=template` | no retry (8.6) |
| Nova call | <300ms budget remaining | skipped, `Explanation_Template` used | (8.7) |
| Explanation_Verifier | candidate rejected | `Explanation_Template` used, flag `EXPLANATION_REJECTED` with failed-check letter | (9.5) |
| Checks_Table write | fails after one retry | CheckResult still returned (200), flag `NOT_STORED` | later `GET /check/{id}` returns `CHECK_NOT_FOUND` (12.5) |
| `GET /check/{id}` | wrong owner, expired, or not found | 404 `CHECK_NOT_FOUND` | never distinguishes the three causes to the caller (13.2) |
| `DELETE /check/{id}` | any of the three deletions fails | 500 `INTERNAL_ERROR`, item left in place | retryable (13.4) |
| `/officer/*` | missing/invalid JWT | 401 `UNAUTHORIZED` | (14.1) |
| `/officer/*` | valid JWT, no Officer group | 403 `FORBIDDEN` | (14.1) |
| `/officer/checks/{id}/alert` | current decision is not `CONFIRMED` | 409 `DECISION_REQUIRED` | (14.7) |
| Required env var | missing/empty at start | 503 `SERVICE_UNAVAILABLE`, only variable names logged | (16.5) |
| Any unexpected error | not otherwise handled | 500 `INTERNAL_ERROR` | JSON error form of Requirement 1.8 (15.7) |

Every error body has exactly `error_code` and `message`; `message` is 1-160 English characters containing none of RECEIVED, NOT_FOUND, TAMPERED_SUSPECTED, "fake", "scam" or "fraud" (case-insensitive) (1.8). `CHECK_NOT_FOUND` is used for the 404 case specifically so no error code is confused with the NOT_FOUND Verdict (1.9). Every log line that could carry an account number, a name, the Client_Token, the Officer token, the raw Nova response, the Evidence_JSON names, OCR text or image content is suppressed or routed through the shared `Log_Masker` first (16.1-16.2).

## Testing Strategy

### Unit tests (examples and edge cases)

- `Hard_Rules`: one concrete example per hard rule firing and not firing, the exact boundary of `matched_on` holding exactly 2 fields (passes) vs. 1 field (fails HR1), one example of the risk-floor-on-escalation rule (5.8).
- `Decision_Table`: one example per row (1-4) and per documented flag-adding sub-case, including the `ambiguous`/`unavailable`/`not_found`-with-`INVALID_INPUT` branches.
- `Risk_Model`/`FusionArtifact`: one example per `ArtifactError` cause; the artifact load-once-and-reuse behavior verified by a call-count assertion across two invocations in the same process (6.5); one concrete monotonicity example at the exact `+1`-feature boundary.
- `Explainer`: one example of a well-formed JSON response, one Markdown-wrapped JSON response, one malformed-JSON response, one example of the exact 300ms skip boundary.
- `Explanation_Verifier`: one example per reject-reason letter (a)-(g), the exact 2-sentence/40-word/3-word boundaries, one example of the clean-image NOT_FOUND variant (9.9).
- Orchestrator routes (`orchestrator.py`): one example per route and per error branch in the Error Handling table, using mocked layer clients, a mocked Checks_Table and a mocked S3 client; a call-order assertion verifying layer 1 is awaited before layers 2-4 start, and Fusion_Handler is called only after all three parallel results (real or synthetic) are available (2.1-2.2).
- Officer routes: one example per decision/alert-gating transition, one example of the CSV header and one escaped field.
- Frontend: one Vitest + React Testing Library example per result-screen branch (RECEIVED/NOT_FOUND/TAMPERED_SUSPECTED, null risk, null heatmap, null highlight), one example of the loading/error/empty states, one example of the "Send alert to shop" button's disabled/enabled transition tied to Decision_Record state, one example of the four demo scenarios wired to stored sample images.

### Property-based tests (Hypothesis, backend)

All 29 backend properties above are implemented as Hypothesis tests in `tests/fusion/`, one test function per property, `settings(max_examples=100)` (`max_examples=10000` for Properties 1 and 2, per Requirement 30.3), seeded from `GLOBAL_SEED`. Each test is tagged:

```
# Feature: fusion-and-ui, Property N: <property text>
```

Generators:

- `EvidenceSet` fixtures: a composite Hypothesis strategy building valid `BillReading`/`ReconcileResult`/`ConsistencyResult`/`ForensicsResult` stand-ins directly in the Evidence_Set shape, covering every ledger status, every `forensics_status`, every `reader_status`, every `layer_status` combination, and both `ledger_linked` values — independent of the real layer-1-4 code, matching how forensics-service generated `ForensicsResult`-shaped fixtures directly for its own shape properties.
- Risk/stub-model outputs: `st.one_of(st.floats(0.0, 1.0), st.just(float("nan")), st.just(float("inf")), st.floats(1.01, 100.0))` for Properties 1, 2, 7, 9.
- Candidate explanation strings: a grammar-based strategy generating sentences with controlled word/sentence counts, optional forbidden terms, optional out-of-range digit runs, and optional verdict-contradicting phrases, for Property 12.
- Queue-item sets for clustering (Property 23): `st.lists` of records with independently varied `layout_fingerprint` tuples and `seller_hash` values (including `None`), plus a separate strategy generating random permutations of the same list to test order-independence directly.
- Validation-rule-violation combinations for Property 20: `st.sets` of 2+ of the six `ValidationStep` values, each materialized into a concrete malformed request satisfying exactly that subset.
- Log-line fixtures for Property 27: fixtures carrying a generated account-number/name string, checked against the full text of every log line the `Log_Masker`-wrapped call produces.
- Artifact-failure injection for Property 9: a strategy returning one of `{FILE_MISSING, PARSE_ERROR, FEATURE_NAMES_MISMATCH, THRESHOLD_TABLE_INCOMPLETE, THRESHOLD_OUT_OF_RANGE, MODEL_ERROR}` independently of the Evidence_Set generator.

Mocking boundary: Bedrock (`BedrockClient`), DynamoDB (`Checks_Table`), S3 (`Upload_Bucket`), and the LightGBM/isotonic objects inside `FusionArtifact` are always mocked or stubbed in property tests, mirroring Requirement 30.20 and the same boundary forensics-service and ledger-reconcile used — `features.py`, `rules.py`, `hard_rules.py`, `verifier.py`, `templates.py` and `orchestrator_logic.py` are pure and never touch I/O, so the large majority of properties run with no mocking infrastructure at all.

### Property-based tests (fast-check, frontend)

Property 30 (string escaping) is implemented as a `fast-check` property test in `frontend/src/__tests__/`, generating arbitrary strings including `<script>`, `&`, `"`, `'` and control characters, `fc.assert(fc.property(fc.string(), ...), {numRuns: 100})`, tagged with the same `Feature: fusion-and-ui, Property 30` comment convention.

### Integration tests (not property-based)

- 1-3 examples running the full `POST /uploads` -> `POST /check` path against a real (or LocalStack-equivalent) S3 bucket and DynamoDB table, with layers 1-4 and Bedrock mocked, covering at least one RECEIVED and one NOT_FOUND result (30.20).
- 1-3 examples running the real Fusion_Artifact (the Kaggle notebook's exported model) through `Risk_Model.score` on a handful of fixed Feature_Vectors, checking the pipeline completes and returns a plausible, monotonic-consistent risk.
- 1-2 examples exercising a real Bedrock call to `BEDROCK_EXPLAIN_MODEL_ID` with a fixed Evidence_JSON, checking the response parses and passes `Explanation_Verifier`.
- Smoke tests for infrastructure: `aws/template.yaml` declares the HTTP API routes, the JWT authorizer, the throttling values, the CORS origin (no wildcard), the Checks_Table TTL and both GSIs, the Upload_Bucket lifecycle rules, the CloudFront+S3 static site, and the AWS Budgets resource with the 10/16 USD notifications (15.1-15.6); the Orchestrator IAM role grants exactly the actions of Requirement 16.6 and no ledger-table permission; the ledger read-only routes run under a separate role granting only `dynamodb:Query` and log writes (13.8); no access-key/secret-pattern match in `src/soibill/fusion/`, `aws/lambda/orchestrator.py`, `handler_fusion.py`, `aws/bedrock/prompts.yaml` or `frontend/src/` (16.4); `docs/API.md` documents every route, key, error code and one example request/response (11.14).
- Accessibility/performance audits (not Hypothesis): a Lighthouse mobile run on the Seller_App home screen (performance >= 90, accessibility >= 90, initial JS <= 250 KB gzip) (23.4); an axe-core pass over the Seller_App and Officer_Console for WCAG 2.1 AA contrast and touch-target size (23.1); a manual/automated keyboard-navigation and `aria-live` check on the result screen (23.2).

### Evaluation harness (separate from unit/property tests, per `data/metrics/evaluation-results.json`)

The Evaluation_Harness only reads/writes the `fusion` key of `data/metrics/evaluation-results.json` and never touches the notebooks under `notebooks/`. It:

- Enforces the single-test-split-run rule (Property 29) before writing any test-split result, refusing a second run with a named error (25.1-25.2).
- Checks every dataset README (`data/soibill-vn/generated/`, `frontend/public/demo/`, Injection_Set_30, Member_Set_50) for `GLOBAL_SEED` and a download date before use, and applies the same `Random_Postprocess` with the same `GLOBAL_SEED` to every genuine and altered image before layer 1 (25.3-25.4).
- Reports the full-system AUC with a 95% bootstrap interval and the three Reference_Points, explicitly stating higher/equal/lower for each (26.1, 25.5).
- Reports the Catch_Rate per forgery group (F1, F2, F3-perfect, F3-errors, F4) and the False_Alarm_Rate for `linked` and `no_ledger` separately, flagging a negative result when a rate exceeds 1.0% (26.2-26.3).
- Reports calibration (Brier score, expected calibration error), the RECEIVED-acceptance rate for Group_Genuine vs. F3/F4 (target 0.0% for F3/F4), and the model-vs-rules-only comparison from the single permitted test-split run, scoring every test bill twice from the same layer outputs (26.4-26.6).
- Reports the four-configuration ablation table (`forensics_only`, `forensics_consistency`, `ledger_consistency`, `all_layers`) against Baseline_TxnId_Only, recording a tie or regression on `all_layers` as negative result K3 (27.1-27.6).
- Reports the Injection_Set_30 pass rate (target 30/30) and rejection count, the Member_Set_50 false-alarm count (target 0-1/50), warm/cold latency percentiles for `total` and each stage against the 5,000ms target, the cost per 1,000 bills against the 12.00 USD target, the four Demo_Scenario observed-vs-expected verdicts, and the `explanation_source=template` share (28.1-28.6).
- Renders every figure above, plus `GLOBAL_SEED`, the run date, and group sizes, into the `GET /officer/report` payload and the Officer_Console "Measurement report" view verbatim, with any missing key shown as `NOT_AVAILABLE` naming the key rather than a default (29.1, 29.5-29.6).
- Records every negative result with its measured value, target, and a likely cause of at most 300 characters, using the identifiers K1/K2/K3 where applicable, and never changes a target, a request set, or a locked threshold in response to a negative result (25.6-25.7, 28.7).
