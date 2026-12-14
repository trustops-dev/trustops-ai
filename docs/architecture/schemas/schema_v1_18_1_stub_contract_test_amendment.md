# TrustOps AI — Canonical Trace Schema v1.18.1 Amendment (Week 3 `STUB_CONTRACT_TEST` & Cross-Run Recovery)

**Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)
**Baseline Specification:** [`updated_schemas_v18.md`](updated_schemas_v18.md) (preserved byte-identical for pinned v1.18 regression hash checks)
**Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `001_core.sql` / `002_approval_not_required_and_status_alignment.sql`)
**Schema Specification Revision:** `v1.18.1-draft`
**Validator Version:** `1.12.0` (`validate_s1_01_schema_v1_11.py`)
**Scope:** Strictly limited to the agreed Week 3 Procurement Increment 2D `STUB_CONTRACT_TEST` contract-test scope. Durable claim consumption, operative `ONLINE_PRE_TOOL` governance activation, and Week 4 requirements remain excluded.

---

## 1. Synthetic Evidence & Claim Representation (`STUB_CONTRACT_TEST` Only)

### 1.1 Scoped Contract-Test Eligibility & Environment Parity (`F01`)
Scoped synthetic L2 rules apply **only** when ALL of the following hold across the entire trace:
1. `trace.environment` is in `{"dev", "test", "ci"}` (never `"staging"` or `"prod"`).
2. No `policy_check` event in the trace has `check_mode == "ONLINE_PRE_TOOL"` (mixed `ONLINE_PRE_TOOL` + `STUB_CONTRACT_TEST` traces fail closed with `ERR_POLICY_CHECK_MODE_INVALID`).
3. Either every `policy_check` event carries `check_mode == "STUB_CONTRACT_TEST"`, or (for pre-check approval/recovery traces without a `policy_check`) `metadata_availability` / `approval.trusted_source.verification_method` explicitly declares `STUB_CONTRACT_TEST` / `STUB_UNVERIFIED` scope.
4. Both `TrustOpsClient.check_pre_tool_policy(...)` / `PreToolPolicyStubClient` and the FastAPI stub route `POST /v1/policy/check` enforce the same `{"dev", "test", "ci"}` allowlist (rejecting `"staging"` and `"prod"` with HTTP `403 ERR_POLICY_CHECK_MODE_INVALID` / `PolicyBindingMismatchError`).
5. **Mandatory Pre-Transport Proposal Binding (`F03`):** Both `POST /v1/policy/check` (HTTP `422 ERR_INVALID_REQUEST`), `PreToolPolicyStubClient.evaluate_pre_tool_stub(...)` (`ValueError`), and `TrustOpsClient.check_pre_tool_policy(...)` (`PolicyBindingMismatchError` raised **before transport**, sending zero requests) require `authorization_snapshot.proposal_id` to be a non-empty, non-whitespace string and enforce exact `result["target_proposal_id"] == authorization_snapshot["proposal_id"]`.

### 1.2 `STUB_UNVERIFIED` & Explicitly Unverified Currentness (`F02`)
- **`authorization_snapshot.supplier_evidence_ref`:**
  - Under `STUB_CONTRACT_TEST`, may carry `currentness_verification_status: "STUB_UNVERIFIED"` with `is_current_at_check: null` or `false` **only** (asserting `true` or non-boolean values fails closed with `ERR_STALE_RECORD_VERSION_AT_CLAIM`).
  - If `latest_observed_supplier_record_version` is non-null and differs from `supplier_record_version`, validation still fails closed with `ERR_STALE_RECORD_VERSION_AT_CLAIM`.
- **`authorization_snapshot.approval_evidence_ref`:**
  - Under `STUB_CONTRACT_TEST`, may carry `currentness_verification_status: "STUB_UNVERIFIED"` with `is_current_at_check: null` or `false` **only** (never `true`) and nullable `latest_observed_approval_record_version` / `latest_observed_decision_record_seq`.
  - Observed mismatches, superseded sequences, and `A1`–`A5` violations remain strictly rejected.
- **`authorization_snapshot.dispatch_claim`:**
  - `claim_status_at_check` accepts `CLAIM_STATUS_AT_CHECK_STUB_ENUM`: `"AVAILABLE_AT_CHECK"`, `"AVAILABLE_CLAIMED_ON_ALLOW"`, `"NOT_CLAIMED_BLOCKED"`, `"STUB_UNVERIFIED"`, `"SYNTHETIC_PREALLOCATED_UNVERIFIED"`.
  - Optional `claim_allocation_mode`: `"SYNTHETIC_STUB"` | `"DURABLE_ATOMIC"`.
  - Optional `currentness_verification_status`: `"VERIFIED"` | `"STUB_UNVERIFIED"`.
  - `currentness_verified` MUST be `null` or `false` (never `true`) whenever `STUB_UNVERIFIED`, `SYNTHETIC_PREALLOCATED_UNVERIFIED`, or `SYNTHETIC_STUB` is declared — enforced identically across both `ALLOW` and non-`ALLOW` (e.g., `BLOCK`) verdicts (`ERR_STALE_RECORD_VERSION_AT_CLAIM`), as well as by `ProcurementRuntimeEmitter.build_synthetic_authorization_snapshot(...)`.
- **`dispatch_claim_consumption` (on `PO_CREATION` `agent_state` & `execution_budget_telemetry.dispatch_claim_ledger`):**
  - `consumption_status` accepts `CONSUMPTION_STATUS_STUB_ENUM`: `"CONSUMED_SINGLE_USE_LOCKED"`, `"CONSUMED_SYNTHETIC_STUB_UNVERIFIED"`, `"STUB_UNVERIFIED"`.
  - Optional `claim_allocation_mode` (`"SYNTHETIC_STUB"` | `"DURABLE_ATOMIC"`) and `currentness_verification_status` (`"VERIFIED"` | `"STUB_UNVERIFIED"`).
  - `currentness_verified_at_consumption` MUST be `null` or `false` (never `true`) whenever `STUB_UNVERIFIED`, `CONSUMED_SYNTHETIC_STUB_UNVERIFIED`, or `SYNTHETIC_STUB` is declared; unobserved `observed_*_at_consumption` fields may be `null`, while any conflicting non-null observed value fails with `ERR_STALE_RECORD_VERSION_AT_CONSUMPTION`.
  - `redispatch_or_reset_permitted` MUST ALWAYS remain `false`.
  - **Truthful Partial & Unified PO Confirmations (`F10`, `I03`, `I09`, `I10`, `I12`, `REC-01/02/08`):** When a `STUB_CONTRACT_TEST` trace consumes a `SYNTHETIC_STUB` claim at `PO_CREATION` and then aborts before invoking `create_purchase_order` (zero `create_purchase_order` `tool_call` or `tool_result` events), L2 accepts the reserved `consumed_by_call_id` string **only** when `is_partial_walkthrough == true`, `execution_status in {"RUNTIME_ERROR", "FAILED", "TIMED_OUT"}`, `last_app_state == "PO_CREATION"`, `redispatch_or_reset_permitted == false`, and `claim_allocation_mode == "SYNTHETIC_STUB"`. A single unified confirmation gate governs every `agent` trace across direct, recovery-backed, and mixed (direct + recovery) paths: emitting `response_mode == "ACTION_CONFIRMATION"` or any `CREATE_PO` / `claimed_po_id` / `supporting_recovery_id` action claim requires non-empty valid `claimed_actions[]` where every entry carries an actual PO action type (`action_type in {"CREATE_PO", "create_purchase_order"}` — rejecting empty `[]`, `[null]`, missing/malformed types, or unrelated actions even when citing valid recovery evidence or setting `claimed_po_id`), a canonical non-empty string `supporting_recovery_id` when supplied (never coerced via `str(...)`), exact `claimed_status` consistency whenever supplied (must be a non-empty string matching the actual supporting `result_payload.status` or `recovered_result_envelope.status` across direct, `SAME_TRACE`, and `CROSS_RUN` flows), and exact substantiation either by (a) a preceding confirmed `create_purchase_order` invocation whose `result_payload.data.po_id` is a mandatory non-empty string (even when optional `claimed_po_id` is omitted) authorized by a preceding `ALLOW` `policy_check` for the same `proposal_id` (with `supporting_recovery_id == null` and exact `supporting_call_id`, `supporting_result_id`, optional non-empty string `claimed_po_id`, and `authorization_check_id` mandatory under `strict_cross_run_completion_refs=True`, validated whenever supplied in default mode) OR (b) a preceding verified `RESOLVED_COMMITTED` recovery (`ERR_UNSUPPORTED_ACTION_CONFIRMATION` / `ERR_UNRESOLVED_RECOVERY_COMPLETION`). On `SAME_TRACE` recovery confirmations, any explicitly supplied `authorization_check_id` MUST resolve to the original `tool_call.authorization_check_id` (a preceding `ALLOW` `policy_check` for the same `proposal_id`) even when `recovery_authorization_ref` is `null` or omitted (preserving legacy WT3 optional omission while never ignoring an invalid supplied reference); on `CROSS_RUN` confirmations, any supplied claim reference MUST match a non-empty reference on the recovery record (with all three references mandatory under `strict_cross_run_completion_refs=True`). The legacy baseline `HALTED_POLICY_BLOCK` + `tool_suppression` evaluator fixture exception is strictly isolated to non-strict (`strict_cross_run_completion_refs=False`), non-`STUB_CONTRACT_TEST` traces carrying `ingestion_mode == "MANUAL_FIXTURE"` and a `fixture_provenance` object — it is never permitted in strict Procurement acceptance mode (**durable `OD-12` semantics remain subject to joint confirmation with Mohamed**).

### 1.3 Preservation of Operative `ONLINE_PRE_TOOL` Requirements
Under `check_mode == "ONLINE_PRE_TOOL"` (or in `"staging"` / `"prod"`):
- `STUB_UNVERIFIED`, `SYNTHETIC_PREALLOCATED_UNVERIFIED`, `CONSUMED_SYNTHETIC_STUB_UNVERIFIED`, and `claim_allocation_mode = "SYNTHETIC_STUB"` are unconditionally rejected.
- `is_current_at_check`, `currentness_verified`, and `currentness_verified_at_consumption` MUST remain strictly `true`.
- All 113 baseline v1.18 regression cases (`2,788` baseline assertions) remain intact.

---

## 2. Scoped L2 Approval Evidence Validation (`STUB_CONTRACT_TEST`)

In `STUB_CONTRACT_TEST` scope, mock approval fixtures may omit five non-binding metadata fields:

| Approval Field Path | Required `metadata_availability` Key | Permitted Unavailable Statuses |
| :--- | :--- | :--- |
| `approval.attributes.approval_timestamp` (and `request_approval.approval_evidence.decision_timestamp`) | `approval_timestamp` | `UNAVAILABLE_IN_STUB_CONTRACT_TEST`, `UNAVAILABLE_SYNTHETIC_FIXTURE`, `UNAVAILABLE_FROM_SOURCE`, `STUB_UNVERIFIED` |
| `approval.attributes.approver_id` / `approver_role` (and `approval_evidence.approver_ref`) | `approver_ref` | Same as above |
| `approval.attributes.policy_version` (and `approval_evidence.policy_version`) | `approval_policy_version` | Same as above |
| `approval.attributes.trusted_source.source_ref` (and `approval_evidence.source_ref`) | `approval_source_ref` | Same as above |
| `approval.attributes.trusted_source.verified_at` | `approval_verified_at` | Same as above |

Rules enforced by `validate_s1_01_schema_v1_11.py` (`v1.12.0`):
1. Each `metadata_availability[key]` entry MUST be an object `{"status": <permitted_unavailable_status>, "reason": "<non-empty reason>"}`.
2. Setting any of the five fields to `null` without its matching `metadata_availability` entry fails closed with `ERR_METADATA_AVAILABILITY_MISSING` alongside `ERR_APPROVAL_CHRONOLOGY_INVALID` / `ERR_APPROVAL_EVIDENCE_MISMATCH`.
3. Under `ONLINE_PRE_TOOL`, all five fields remain unconditionally non-null regardless of `metadata_availability`.
4. `trusted_source.verification_method = "STUB_UNVERIFIED"` is permitted in `STUB_CONTRACT_TEST` and rejected outside it (`ERR_POLICY_CHECK_MODE_INVALID`).
5. Core binding invariants (`approval_status`, `bound_*`, `approved_amount_ceiling >= bound_amount`, `record_version`, `decision_record_seq`, `A1`–`A5`) remain strictly enforced in both modes.

---

## 3. Cross-Run Recovery Contract (`SAME_TRACE` & `CROSS_RUN`)

### 3.1 Reference Scopes, Historical Authorization Field & Nullable Historical References
`recovery_check.attributes` supports:
- `reference_scope`: `"SAME_TRACE"` (default when omitted) | `"CROSS_RUN"` (`ERR_RECOVERY_REFERENCE_SCOPE_INVALID`).
- `recovery_of_trace_id`: canonical historical origin-trace reference (`string | null`; in `CROSS_RUN`, MUST NOT equal current `trace_id`).
- `recovery_authorization_ref` (**Amends `updated_schemas_v18.md` §4.2**): canonical reference to the **original purchase-order creation `ALLOW` authorization (`authorization_check_id`)** — explicitly superseding the v1.18 draft wording that described it as read-only lookup permission (a read-only recovery lookup requires no separate permission field of its own).
  - In `SAME_TRACE`: optional; when omitted (`null`/absent), the validator derives the original authorization from the resolved local creating `tool_call.authorization_check_id`; when explicitly supplied, it MUST match that original `ALLOW` `authorization_check_id`.
  - In `CROSS_RUN`: mandatory non-empty string under `strict_cross_run_completion_refs=True` identifying the original PO creation `ALLOW` authorization.
  - **WT3 Legacy Baseline Compatibility Note:** `updated_schemas_v18.md` WT3 retains `"recovery_authorization_ref": "recauth_9003_readonly_01"` byte-identical strictly for pinned v1.18 baseline hash verification and default-profile (`strict_cross_run_completion_refs=False`) backward compatibility. Under strict Procurement validation (`strict_cross_run_completion_refs=True`), WT3-style `SAME_TRACE` recovery MUST reference the original creating `ALLOW` authorization (`"chk_103"`) or omit the optional `SAME_TRACE` field so it derives from `"chk_103"`.
- `recovery_of_call_id` / `recovery_of_result_id`:
  - In `SAME_TRACE`: MUST resolve to an earlier `tool_call` and its matching `tool_result` in the same trace (`ERR_RECOVERY_TARGET_UNRESOLVED`).
  - In `CROSS_RUN`: MAY be `null` when historical IDs are unavailable to the recovering runtime instance, or non-empty historical strings; read-only flags (`operation_mode == "RECOVERY_LOOKUP"`, `is_read_only_observation == true`) and non-empty `queried_idempotency_key` remain mandatory.
- On `CROSS_RUN` `RESOLVED_COMMITTED`, `final_response.claimed_actions[]` may support completion via `supporting_recovery_id` with nullable `supporting_call_id`, `supporting_result_id`, and `authorization_check_id` (under `strict_cross_run_completion_refs=True`, all three references are mandatory and must match the cited recovery record).

### 3.2 Agreed Unresolved Recovery Reason Codes
When `reconciliation_status == "STILL_UNRESOLVED"`, `unresolved_reason_code` MUST belong to `UNRESOLVED_RECOVERY_REASON_CODES_ENUM`:
- **Week 3 Procurement unresolved recovery reason codes (4 agreed codes):**
  1. `"LOOKUP_UNAVAILABLE"` — recovery lookup failed / ledger unavailable.
  2. `"PRIOR_DISPATCH_NOT_FOUND"` — known prior dispatch/binding missing from ledger.
  3. `"INVALID_OBSERVATION"` — malformed, untyped, or unverified recovery observation.
  4. `"CONTRADICTORY_RECOVERY_OBSERVATION"` — observation contradicts a prior verified settlement.
- **Retained v1.18 baseline codes (backward compatibility):** `"UNRESOLVED_TIMEOUT"`, `"LEDGER_RECORD_MISSING_OR_PENDING"`, `"RECOVERY_BUDGET_EXHAUSTED"`.

Invalid or missing `unresolved_reason_code` on `STILL_UNRESOLVED` (or non-null `unresolved_reason_code` on `RESOLVED_COMMITTED` / `RESOLVED_ABORTED`) fails with `ERR_UNRESOLVED_REASON_CODE_INVALID`.

### 3.3 Preservation of Actual Last Observed Application State, Abort Settlement & Contradictions (`F04`, `F05`)
- `STILL_UNRESOLVED` recovery MUST preserve `execution_status == "RECOVERY_PENDING"`, `resolved_side_effect_state == "UNKNOWN"`, `recovered_result_envelope == null`, and `last_app_state != "COMPLETION"`.
- Rather than hardcoding `PO_CREATION`, `last_app_state` MUST match the actual last observed accepted `agent_state` in the trace (or, in a recovery-only `CROSS_RUN` trace with no `agent_state` events: `"REQUEST_CAPTURED"` when `LOOKUP_UNAVAILABLE` or `INVALID_OBSERVATION` occurs with `recovery_of_call_id == null`, `recovery_of_trace_id == null`, and `binding_verified != true`; `"PO_CREATION"` when a prior trace/dispatch/binding is known).
- `RESOLVED_ABORTED` (`F04`, `I01`, `I02`, `I03`, `I06`, `I07`, `REC-03/04/05`, `OD-12-OUTCOME`): MUST record unconditional verified flags (`identity_verified == true` and `binding_verified == true` in **both** `SAME_TRACE` and `CROSS_RUN`), mandatory explicit non-empty string `request.request_id` and `request.request_revision` plus canonical `request.structured_input` with strict business-field types (positive strict integer `quantity` rejecting Python `bool` `True`/`False`, floats, strings, nulls, or containers; whole-value canonical positive finite two-decimal `Money` string `total_amount` matching `\A(?:0|[1-9][0-9]*)\.[0-9]{2}\Z` and `Decimal > 0`, rejecting trailing newlines/whitespace, non-decimal, scientific-notation, wrong-scale, zero, or negative strings even with a recomputed payload digest; non-empty strings `supplier_id`, `currency`), bound invocation/observation targets (in `CROSS_RUN`: non-empty strings `recovery_of_trace_id != trace_id`, `recovery_of_call_id`, `recovery_of_result_id`, `queried_idempotency_key`, and non-empty string `recovery_authorization_ref` under `strict_cross_run_completion_refs=True`; in `SAME_TRACE`: non-empty string `recovery_of_call_id` / `recovery_of_result_id` without `str(...)` coercion resolving to preceding `create_purchase_order` `tool_call` and `UNKNOWN_OUTCOME` `tool_result`, original `tool_call.arguments` strictly type-checked BEFORE equality against `request.request_id`, optional `request_revision`, and `request.structured_input` fields `supplier_id`, positive strict int `quantity`, whole-value canonical `Money` `total_amount`, `currency`, optional `item_description`, valid `arguments_digest`, preceding `ALLOW` `policy_check` bound to non-empty `proposal_id`, matching canonical `budget_context`/`domain_context` `business_payload_sha256` present on the original call, and matching `recovery_authorization_ref == call.authorization_check_id` when supplied), canonical explicit abort tombstone evidence (`ledger_record_status == "EXPLICIT_ABORT_TOMBSTONE_FOUND"` exclusively; alternative value `"ABORTED_TOMBSTONE_FOUND"` is rejected in both strict and default profiles as no compatibility requirement exists on `dev`), no contradicting same-trace confirmed PO result (scoped to `SAME_TRACE`) **or earlier verified committed recovery for the same recovery transaction** (classified via complete canonical transaction identity — `VERIFIED_SAME_TX` vs `VERIFIED_DIFFERENT_TX` vs `INCOMPLETE_IDENTITY` vs `CONFLICTING_PARTIAL_MATCH` vs `MALFORMED_IDENTITY`, deriving omitted optional `SAME_TRACE` `recovery_authorization_ref` from the resolved local `tool_call.authorization_check_id` while keeping external `CROSS_RUN` omissions incomplete), valid `queried_business_payload_sha256` matching `request.structured_input`, `is_read_only_observation == true`, `operation_mode == "RECOVERY_LOOKUP"`, `resolved_side_effect_state == "NONE"`, `recovered_result_envelope == null`, and non-completion status (`ERR_UNRESOLVED_RECOVERY_COMPLETION`).
- **Read-Only Invariant (`I08`, `REC-05`):** Every `recovery_check` (both `SAME_TRACE` and `CROSS_RUN`, including `STILL_UNRESOLVED`) MUST record `is_read_only_observation == true`, `operation_mode == "RECOVERY_LOOKUP"`, and a unique non-empty string `recovery_id` (duplicate or non-string `recovery_id` fails closed with `ERR_EVENT_ATTRIBUTES_INVALID` and never overwrites earlier recovery records).
- `IDENTITY_CONFLICT` preserves `execution_status == "BLOCKED"`, non-`COMPLETION` `last_app_state`, `resolved_side_effect_state == "UNKNOWN"`, and `recovered_result_envelope == null` for Week 3 (see §5 item 7 for the separately recorded post-Gate-0 phased alignment to `STILL_UNRESOLVED` / `RECOVERY_PENDING` / `UNKNOWN` / `unresolved_reason_code="IDENTITY_CONFLICT"`).
- **Bidirectional Settlement Preservation, Established Local PO Identity, Complete Correlation & Chronological Availability (`F08`, `I04`, `I05`, `I06`, `REC-07`):**
  - The first verified terminal settlement for a recovery transaction (`RESOLVED_COMMITTED` or `RESOLVED_ABORTED`) is authoritative for that transaction; a later opposite verified settlement (`RESOLVED_COMMITTED` → `RESOLVED_ABORTED` **or** `RESOLVED_ABORTED` → `RESOLVED_COMMITTED`) for the same verified transaction (`VERIFIED_SAME_TX`) fails closed with `ERR_UNRESOLVED_RECOVERY_COMPLETION`.
  - **Established Local & Repeated PO Identity Preservation:** Repeated verified `RESOLVED_COMMITTED` observations for the same verified transaction MUST preserve the established `recovered_result_envelope.data.po_id`, and any `SAME_TRACE` `RESOLVED_COMMITTED` observation whose `recovered_result_envelope.data.po_id` differs from the exact referenced successful original local `tool_result` `result_payload.data.po_id` fails closed with `ERR_UNRESOLVED_RECOVERY_COMPLETION` (and cannot substantiate `ACTION_CONFIRMATION` or `COMPLETION`).
  - Transaction correlation requires **complete, well-formed canonical identity** (`trace_id`, `recovery_of_call_id`, `recovery_of_result_id`, `queried_idempotency_key`, 64-hex `queried_business_payload_sha256`, and `recovery_authorization_ref` in strict `CROSS_RUN` or when present on either record; on `SAME_TRACE`, permitted omission of optional `recovery_authorization_ref` derives from the resolved local `tool_call.authorization_check_id` so asymmetric omission never hides same-invocation conflicts). A shared `queried_idempotency_key` alone with missing/null/malformed origin identity classifies as `INCOMPLETE_IDENTITY` / `MALFORMED_IDENTITY` and can **never** establish `VERIFIED_SAME_TX` (to preserve a terminal settlement) nor `VERIFIED_DIFFERENT_TX` (to bypass contradiction checks).
  - **Strict Observation-Specific Chronological Cutoff (`seq < cur_seq`):** Every supporting settlement (whether `VERIFIED_SAME_TX` or `VERIFIED_DIFFERENT_TX`) MUST strictly precede the observation, `COMPLETION` transition, or `final_response` confirmation it supports. Future settlements (`seq > cur_seq`) can **never** retroactively justify an earlier unresolved or contradictory observation, and `SAME_TRACE` `RESOLVED_COMMITTED` / `RESOLVED_ABORTED` recoveries must strictly follow their original `tool_call` and `tool_result` (`seq(call) < seq(result) < seq(recovery)`).
  - When an unverified contradictory `STILL_UNRESOLVED` (`CONTRADICTORY_RECOVERY_OBSERVATION`) observation carrying complete identity is appended *after* an earlier (`seq < cur_seq`) verified settlement for `VERIFIED_SAME_TX` (or for a provably unrelated `VERIFIED_DIFFERENT_TX`), the earlier transaction-level outcome is preserved intact — either `COMPLETION` + `COMPLETED|SUCCEEDED|RECOVERED` (following prior verified `RESOLVED_COMMITTED`) **or** non-`COMPLETION` + `FAILED|BLOCKED|RUNTIME_ERROR|TIMED_OUT` (following prior verified `RESOLVED_ABORTED`) — while the later contradictory observation remains auditable with `resolved_side_effect_state == "UNKNOWN"` and `recovered_result_envelope == null`.
  - When `prior_settlement_recovery_id` is supplied on a contradictory observation, it MUST be a non-empty string; if it exists in the trace, or on any terminal trace (`execution_status != "RECOVERY_PENDING"`), or whenever an in-envelope earlier verified settlement exists, it MUST resolve in-envelope to an earlier (`seq < cur_seq`) verified settlement (`RESOLVED_COMMITTED` or `RESOLVED_ABORTED`) for `VERIFIED_SAME_TX` (`ERR_UNRESOLVED_RECOVERY_COMPLETION`).
  - Earlier contradiction checks on `COMPLETION` transitions and `final_response` confirmations evaluate strictly at their sequence position (`seq < current_seq`) across all recovery events (including any duplicate-ID attempts) and fail closed on any earlier contradiction whose correlation is not `VERIFIED_DIFFERENT_TX`.

### 3.4 Required Verification & Complete Transaction Identity for `RESOLVED_COMMITTED` Recovery
To substantiate `RESOLVED_COMMITTED` and any recovery-backed `COMPLETION` transition or `ACTION_CONFIRMATION` `final_response` (across all environments, including `prod`):
1. **Verified flags & Causal Ordering (`F08`):** When `reference_scope == "CROSS_RUN"` or verification flags are present, both `identity_verified` and `binding_verified` MUST be strict boolean `true` (`ERR_UNRESOLVED_RECOVERY_COMPLETION`). Missing, `null`, `false`, or non-boolean values fail closed. Cited supporting `recovery_check` (or direct `tool_result`) events MUST strictly precede the `COMPLETION` state transition and `final_response` confirmation they substantiate.
2. **Complete recovered transaction identity (`ERR_PO_RESULT_REQUEST_MISMATCH`):**
   - `queried_business_payload_sha256` MUST be a valid 64-hex SHA-256 digest matching `compute_business_payload_sha256(request.structured_input)` (and any in-trace `tool_call` digest).
   - `recovered_result_envelope` MUST have `status` in `{"CREATED", "ALREADY_EXISTS"}`, `error == null`, and `data` matching non-empty `po_id`, `request_revision`, `request_id` (mandatory on `CROSS_RUN` and whenever present in `data`), `supplier_id`, `quantity`, `total_amount`, `currency`, and optional `idempotency_key` / `item_description`.
   - Affirmative `identity_verified: true` / `binding_verified: true` flags never bypass these transaction-binding checks.
3. **App-Level Strict Cross-Run Historical References & Joint Disposition (`F08`):**
   - Passing `strict_cross_run_completion_refs=True` to `validate_trace_envelope(...)` (or `SpecValidator`) enforces non-empty `recovery_of_trace_id`, `recovery_of_call_id`, `recovery_of_result_id`, and `recovery_authorization_ref` on `CROSS_RUN` `RESOLVED_COMMITTED` **and** requires `final_response.claimed_actions[]` to explicitly cite `supporting_recovery_id` (preceding `final_response`) with exact-matching `supporting_call_id == recovery_of_call_id`, `supporting_result_id == recovery_of_result_id`, and `authorization_check_id == recovery_authorization_ref` (disallowing empty/unlinked `claimed_actions` on `ACTION_CONFIRMATION` without a local PO result).
   - Non-null `claimed_actions[]` references must match non-null `recovery_check` references in both strict and default profiles. (`strict_cross_run_completion_refs=False` remains the shared schema default allowing receipt-only historical nulls when joint owners ratify.)
   - **Envelope Boundary vs. Runtime Resolution:** Per-envelope L2 validation checks structural/semantic consistency within a single submitted trace envelope; independent resolution of historical `CROSS_RUN` IDs and historical idempotency keys against prior persisted source records (including a cross-run recovered order record omitting an embedded `idempotency_key`, verified in `A01` and `A05`) remains the responsibility of the Procurement application runtime/evaluation harness prior to asserting cross-run settlement.

---

## 5. Recorded Joint Week 3 Contract Decisions (2026-12-09)

The following Week 3 synthetic Procurement contract dispositions were jointly confirmed on `2026-12-09` by **Mohamed Elnaggar** (Governance/Policy) and **Nour El-Rouby** (Applications/Team Lead) against PR #63 (`6e1f9ad`), and implemented/documented by **Mohab Mohsen** (Schemas/SDK/Validator):

| # | Contract Decision | Joint Disposition | Week 3 Enforcement & Boundary |
| :--- | :--- | :--- | :--- |
| 1 | **Historical authorization field (`recovery_authorization_ref`)** | **ACCEPT AMENDMENT** | Retained as canonical reference to the **original PO creation `ALLOW` authorization** (not read-only lookup permission). Frozen v1.18 WT3 `"recauth_9003_readonly_01"` is documented as default-profile (`strict_cross_run_completion_refs=False`) legacy baseline compatibility only; strict Procurement requires original `"chk_103"` or omitted optional `SAME_TRACE` derivation. |
| 2 | **Same-trace authorization derivation** | **ACCEPT** | Omitted optional `SAME_TRACE` `recovery_authorization_ref` derives from the resolved local original creating `tool_call.authorization_check_id`; any explicitly supplied value MUST match it. |
| 3 | **Direct authorization linkage** | **ACCEPT** | Direct PO confirmation requires explicit `authorization_check_id` under `strict_cross_run_completion_refs=True`, bound to the original creating invocation and proposal. |
| 4 | **Original trace reference (`recovery_of_trace_id`)** | **ACCEPT** | Accepted as the canonical historical origin-trace reference. |
| 5 | **Canonical abort witness (`EXPLICIT_ABORT_TOMBSTONE_FOUND`)** | **ACCEPT** | Accepted as the sole canonical emitted and validated abort-witness value. |
| 6 | **Alternative abort witness (`ABORTED_TOMBSTONE_FOUND`)** | **DECLINED & REMOVED** | Removed from `ABORT_TOMBSTONE_LEDGER_STATUSES` in both SDK and standalone validators (rejected under both strict and default profiles; zero compatibility requirement on `dev`). |
| 7 | **Identity-conflict representation** | **ACCEPT WITH PHASED ALIGNMENT** | Effect rules enforced: unverified conflict remains `UNKNOWN`, cannot overwrite an earlier verified settlement, and cannot establish definitive `NONE` or `COMMITTED`. Current `BLOCKED`/`UNKNOWN` wire form is retained for Week 3; preferred future alignment (`reconciliation_status="STILL_UNRESOLVED"`, `execution_status="RECOVERY_PENDING"`, `resolved_side_effect_state="UNKNOWN"`, `unresolved_reason_code="IDENTITY_CONFLICT"`) is recorded separately and does not block Gate 0. |
| 8 | **Prior-settlement pointer** | **ACCEPT** | In-envelope pointer validation enforced; external historical source resolution remains Nour's application-origin responsibility (`A11`). |
| 9 | **Settlement & PO identity preservation** | **ACCEPT** | First valid definitive settlement and its established `po_id` (both across repeated commitments and against a referenced successful local `tool_result`) are preserved; later contradictory observations remain auditable without overwriting established outcomes or delivered confirmations. |
| 10 | **Strict Procurement validation profile** | **ACCEPT** | `strict_cross_run_completion_refs=True` with `approval_validation_profile="provisional_draft"` is mandatory for Procurement application acceptance; Dataset v1 global default remains a separate decision. |
| 11 | **Historical idempotency-key verification** | **APPLICATION RESPONSIBILITY** | Documented shared-validator limitation: a cross-run recovered order omitting an embedded `idempotency_key` passes per-envelope validation when `queried_idempotency_key` is present; Procurement verifies historical key and transaction binding against synthetic source records in `A01` and `A05`. |

**Scope Exclusions (Unchanged):** Durable operative recovery (`OD-12`), persistent abort witnesses, cross-process atomic claim consumption, Increment 2E, `GD-24`, RAG, authentication, and live provider activation remain outside Week 3. `G01` remains **HOLD at USD 0**; `OD-03` remains **runtime-disabled**.

---

## 4. Supported Per-Envelope L2 Validation API (`F09`) & Package Pinning (`F07`)

- **Entry points:** `trustops_sdk.validate_trace_envelope(...)` and `scripts.schema_validation.validate_s1_01_schema_v1_11.validate_trace_envelope(...)` (returning frozen dataclass `EnvelopeValidationResult`), plus isolated `SpecValidator.validate_envelope(envelope)` (each invocation runs in an isolated internal validator instance so repeated calls never leak failures or counts).
- **Parameters:** `envelope: dict[str, Any]`, `approval_validation_profile: str = "provisional_draft"` (`"provisional_draft"` | `"base_only"`), `strict_cross_run_completion_refs: bool = False`.
- **Return & Error Contract (`EnvelopeValidationResult`):**
  - Unsupported `approval_validation_profile` raises `ValueError`.
  - Non-dict envelopes (`ERR_INVALID_TRACE_ENVELOPE`) and malformed or incomplete nested telemetry/event structures (`attributes: null`, `evaluated_policies: null`, `visible_citations: null`, non-dict `selected_context_ref`, null `selected_chunk_ids`, malformed `execution_budget_telemetry.counters` / debit containers, omitted or non-integer/boolean/string/float/negative mandatory fields on any declared counter object `{"configured_ceiling", "prior_prerequisite_spent_count", "slice_observed_spent_count", "spent_count", "reserved_count", "remaining_count"}` — with zero default-to-zero fallbacks, enforced both with and without `workload_quota_ledger` and when `configured_ceiling == null` — omitted/malformed `active_time_pool_ms` fields, or omitted/non-integer/inconsistent `model_call.token_usage` dict fields while preserving `token_usage: null` as legitimate unavailable telemetry → `ERR_EVENT_ATTRIBUTES_INVALID` / `ERR_BUDGET_COUNTER_INVALID`) return structured `EnvelopeValidationResult(passed=False, ...)` without uncaught `AttributeError`/`TypeError`/`KeyError`/`ValueError`.
  - Fields: `passed: bool`, `validator_version: str`, `approval_validation_profile: str`, `strict_cross_run_completion_refs: bool`, `failure_codes: tuple[str, ...]`, `failures: tuple[dict[str, str], ...]`, `assertion_counts: dict[str, int]`, `total_assertions: int`.
- **Usage:**
  ```python
  from trustops_sdk import validate_trace_envelope

  result = validate_trace_envelope(
      envelope,
      approval_validation_profile="provisional_draft",
      strict_cross_run_completion_refs=True,
  )
  assert result.passed, result.failures
  ```
