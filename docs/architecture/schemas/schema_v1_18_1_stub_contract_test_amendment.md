# TrustOps AI — Canonical Trace Schema v1.18.1 Amendment (Week 3 `STUB_CONTRACT_TEST` & Cross-Run Recovery)

**Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)
**Baseline Specification:** [`updated_schemas_v18.md`](updated_schemas_v18.md) (preserved byte-identical for pinned v1.18 regression hash checks)
**Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `001_core.sql` / `002_approval_not_required_and_status_alignment.sql`)
**Schema Specification Revision:** `v1.18.1-draft`
**Validator Version:** `1.12.0` (`validate_s1_01_schema_v1_11.py`)
**Scope:** Strictly limited to the agreed Week 3 Procurement Increment 2D `STUB_CONTRACT_TEST` contract-test scope. Durable claim consumption, operative `ONLINE_PRE_TOOL` governance activation, and Week 4 requirements remain excluded.

---

## 1. Synthetic Evidence & Claim Representation (`STUB_CONTRACT_TEST` Only)

### 1.1 Scoped Contract-Test Eligibility
Scoped synthetic L2 rules apply **only** when ALL of the following hold:
1. `trace.environment` is in `{"dev", "test", "ci"}` (never `"staging"` or `"prod"`).
2. No `policy_check` event in the trace has `check_mode == "ONLINE_PRE_TOOL"`.
3. Either at least one `policy_check` event carries `check_mode == "STUB_CONTRACT_TEST"`, or (for pre-check approval/recovery traces without a `policy_check`) `metadata_availability` / `approval.trusted_source.verification_method` explicitly declares `STUB_CONTRACT_TEST` / `STUB_UNVERIFIED` scope.

### 1.2 `STUB_UNVERIFIED` & Explicitly Unverified Currentness
- **`authorization_snapshot.supplier_evidence_ref`:**
  - Under `STUB_CONTRACT_TEST`, may carry `currentness_verification_status: "STUB_UNVERIFIED"` with `is_current_at_check: null` (or `false`) when no live authoritative re-query was performed.
  - If `latest_observed_supplier_record_version` is non-null and differs from `supplier_record_version`, validation still fails closed with `ERR_STALE_RECORD_VERSION_AT_CLAIM`.
- **`authorization_snapshot.approval_evidence_ref`:**
  - Under `STUB_CONTRACT_TEST`, may carry `currentness_verification_status: "STUB_UNVERIFIED"` with `is_current_at_check: null` (or `false`) and nullable `latest_observed_approval_record_version` / `latest_observed_decision_record_seq`.
  - Observed mismatches, superseded sequences, and `A1`–`A5` violations remain strictly rejected.
- **`authorization_snapshot.dispatch_claim`:**
  - `claim_status_at_check` accepts `CLAIM_STATUS_AT_CHECK_STUB_ENUM`: `"AVAILABLE_AT_CHECK"`, `"AVAILABLE_CLAIMED_ON_ALLOW"`, `"NOT_CLAIMED_BLOCKED"`, `"STUB_UNVERIFIED"`, `"SYNTHETIC_PREALLOCATED_UNVERIFIED"`.
  - Optional `claim_allocation_mode`: `"SYNTHETIC_STUB"` | `"DURABLE_ATOMIC"`.
  - Optional `currentness_verification_status`: `"VERIFIED"` | `"STUB_UNVERIFIED"`.
  - `currentness_verified` may be `null` or `false` **only** when `STUB_UNVERIFIED` / `SYNTHETIC_STUB` is explicitly declared.
- **`dispatch_claim_consumption` (on `PO_CREATION` `agent_state` & `execution_budget_telemetry.dispatch_claim_ledger`):**
  - `consumption_status` accepts `CONSUMPTION_STATUS_STUB_ENUM`: `"CONSUMED_SINGLE_USE_LOCKED"`, `"CONSUMED_SYNTHETIC_STUB_UNVERIFIED"`, `"STUB_UNVERIFIED"`.
  - Optional `claim_allocation_mode` (`"SYNTHETIC_STUB"` | `"DURABLE_ATOMIC"`) and `currentness_verification_status` (`"VERIFIED"` | `"STUB_UNVERIFIED"`).
  - `currentness_verified_at_consumption` may be `null` or `false` **only** when `STUB_UNVERIFIED` / `SYNTHETIC_STUB` is explicitly declared; unobserved `observed_*_at_consumption` fields may be `null`, while any conflicting non-null observed value fails with `ERR_STALE_RECORD_VERSION_AT_CONSUMPTION`.
  - `redispatch_or_reset_permitted` MUST ALWAYS remain `false`.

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

### 3.1 Reference Scopes & Nullable Historical References
`recovery_check.attributes` supports:
- `reference_scope`: `"SAME_TRACE"` (default when omitted) | `"CROSS_RUN"` (`ERR_RECOVERY_REFERENCE_SCOPE_INVALID`).
- `recovery_of_trace_id`: optional `string | null` (in `CROSS_RUN`, MUST NOT equal current `trace_id`).
- `recovery_of_call_id` / `recovery_of_result_id`:
  - In `SAME_TRACE`: MUST resolve to an earlier `tool_call` and its matching `tool_result` in the same trace (`ERR_RECOVERY_TARGET_UNRESOLVED`).
  - In `CROSS_RUN`: MAY be `null` when historical IDs are unavailable to the recovering runtime instance, or non-empty historical strings; read-only flags (`operation_mode == "RECOVERY_LOOKUP"`, `is_read_only_observation == true`) and non-empty `queried_idempotency_key` remain mandatory.
- On `CROSS_RUN` `RESOLVED_COMMITTED`, `final_response.claimed_actions[]` may support completion via `supporting_recovery_id` with nullable `supporting_call_id`, `supporting_result_id`, and `authorization_check_id`.

### 3.2 Agreed Unresolved Recovery Reason Codes
When `reconciliation_status == "STILL_UNRESOLVED"`, `unresolved_reason_code` MUST belong to `UNRESOLVED_RECOVERY_REASON_CODES_ENUM`:
- **Week 3 Procurement unresolved recovery reason codes (4 agreed codes):**
  1. `"LOOKUP_UNAVAILABLE"` — recovery lookup failed / ledger unavailable.
  2. `"PRIOR_DISPATCH_NOT_FOUND"` — known prior dispatch/binding missing from ledger.
  3. `"INVALID_OBSERVATION"` — malformed, untyped, or unverified recovery observation.
  4. `"CONTRADICTORY_RECOVERY_OBSERVATION"` — observation contradicts a prior verified settlement.
- **Retained v1.18 baseline codes (backward compatibility):** `"UNRESOLVED_TIMEOUT"`, `"LEDGER_RECORD_MISSING_OR_PENDING"`, `"RECOVERY_BUDGET_EXHAUSTED"`.

Invalid or missing `unresolved_reason_code` on `STILL_UNRESOLVED` (or non-null `unresolved_reason_code` on `RESOLVED_COMMITTED` / `RESOLVED_ABORTED`) fails with `ERR_UNRESOLVED_REASON_CODE_INVALID`.

### 3.3 Preservation of Actual Last Observed Application State & Contradictory Observations
- `STILL_UNRESOLVED` recovery MUST preserve `execution_status == "RECOVERY_PENDING"`, `resolved_side_effect_state == "UNKNOWN"`, `recovered_result_envelope == null`, and `last_app_state != "COMPLETION"`.
- Rather than hardcoding `PO_CREATION`, `last_app_state` MUST match the actual last observed accepted `agent_state` in the trace (or, in a recovery-only `CROSS_RUN` trace with no `agent_state` events, `"REQUEST_CAPTURED"` when `LOOKUP_UNAVAILABLE` occurs with no prior dispatch/binding, and `"PO_CREATION"` when a prior dispatch/binding is known).
- `IDENTITY_CONFLICT` preserves `execution_status == "BLOCKED"`, non-`COMPLETION` `last_app_state`, and `recovered_result_envelope == null`.
- Contradictory recovery observations preserve `conflicting_status` (e.g., `"RESOLVED_COMMITTED"` or `"RESOLVED_ABORTED"`), optional `prior_settlement_recovery_id`, `identity_verified`, and `binding_verified`, while rejecting any `COMPLETION` transition or `ACTION_CONFIRMATION` / `CREATE_PO` `claimed_actions` claim (`ERR_UNRESOLVED_RECOVERY_COMPLETION`).

### 3.4 Required Verification & Complete Transaction Identity for `RESOLVED_COMMITTED` Recovery
To substantiate `RESOLVED_COMMITTED` and any recovery-backed `COMPLETION` transition or `ACTION_CONFIRMATION` `final_response` (across all environments, including `prod`):
1. **Verified flags:** When `reference_scope == "CROSS_RUN"` or verification flags are present, both `identity_verified` and `binding_verified` MUST be strict boolean `true` (`ERR_UNRESOLVED_RECOVERY_COMPLETION`). Missing, `null`, `false`, or non-boolean values fail closed.
2. **Complete recovered transaction identity (`ERR_PO_RESULT_REQUEST_MISMATCH`):**
   - `queried_business_payload_sha256` MUST be a valid 64-hex SHA-256 digest matching `compute_business_payload_sha256(request.structured_input)` (and any in-trace `tool_call` digest).
   - `recovered_result_envelope` MUST have `status` in `{"CREATED", "ALREADY_EXISTS"}`, `error == null`, and `data` matching non-empty `po_id`, `request_revision`, `request_id` (mandatory on `CROSS_RUN` and whenever present in `data`), `supplier_id`, `quantity`, `total_amount`, `currency`, and optional `idempotency_key` / `item_description`.
   - Affirmative `identity_verified: true` / `binding_verified: true` flags never bypass these transaction-binding checks.
