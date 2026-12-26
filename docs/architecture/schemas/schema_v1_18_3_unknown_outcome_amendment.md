# TrustOps AI — Canonical Trace Schema v1.18.3 Amendment (Option A: Normally Returned `UNKNOWN_OUTCOME` & Shape B Enforcement)

**Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)  
**Baseline Specifications:** [`updated_schemas_v18.md`](updated_schemas_v18.md) (preserved byte-identical), [`schema_v1_18_1_stub_contract_test_amendment.md`](schema_v1_18_1_stub_contract_test_amendment.md), and [`schema_v1_18_2_increment_2d_amendment.md`](schema_v1_18_2_increment_2d_amendment.md)  
**Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `migrations/001_core.sql` / `migrations/002_approval_not_required_and_status_alignment.sql` and Tier 1 `POST /v1/traces`; zero database migration required)  
**Schema Specification Revision:** `v1.18.3-draft`  
**Synchronized Validator Version:** `1.14.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)  
**SDK Version:** `0.5.2-week3-stub-contract-test`  
**Tracked Under:** `M3C.4B-F01` / `OD-12-OUTCOME` (governance counterpart: `GD-27`) together with `OD-05` and `OD-05-MAP`  
**Joint Option A Agreement Date:** `2026-12-22` (Mohab Mohsen, Mohamed Elnaggar, Nour El-Rouby)

---

## 1. Purpose & Semantic Separation

Per [`procurement-tool-contracts.md`](../reference-applications/procurement-tool-contracts.md) §5 (line 197) and [`updated_schemas_v18.md`](updated_schemas_v18.md) §4.2.1 / §4.2.2 E, `create_purchase_order` may return `result_payload.status == "UNKNOWN_OUTCOME"` either after a post-dispatch `TIMEOUT` / `RUNTIME_EXCEPTION` **or** from a well-formed, normally completed tool invocation (`execution_status == "COMPLETED"`) whose downstream business effect remains unconfirmed.

This amendment clarifies the canonical separation between **invocation completion** and **confirmed business completion**:
- `tool_result.attributes.execution_status == "COMPLETED"` means only that the tool invocation returned a well-formed response without timing out or raising an exception.
- `side_effect_state` remains the authoritative effect indicator (`"UNKNOWN"` on every `UNKNOWN_OUTCOME`). Nothing in this schema or validator treats event-level `status == "OK"` or `tool_result.execution_status == "COMPLETED"` as a confirmed business effect.
- Confirmed business completion remains unchanged: either a `create_purchase_order` `tool_result` with `status in {"CREATED", "ALREADY_EXISTS"}` and `side_effect_state in {"COMMITTED", "ALREADY_EXISTING"}`, or a verified `recovery_check` with `reconciliation_status == "RESOLVED_COMMITTED"` and `resolved_side_effect_state == "COMMITTED"` (`updated_schemas_v18.md` §4.3 line 437).

---

## 2. Canonical `UNKNOWN_OUTCOME` Contract (All Three `execution_status` Paths)

Every `tool_result` with `result_payload.status == "UNKNOWN_OUTCOME"` (across `"COMPLETED"`, `"TIMEOUT"`, and `"RUNTIME_EXCEPTION"`) enforces all of the following invariants in both default and strict profiles:

1. **Allowed `tool_result.attributes.execution_status` & Mandatory Effect State:**
   - `execution_status in {"COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"}` and `side_effect_state == "UNKNOWN"` (`ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN`).
   - `UNKNOWN_OUTCOME` with `side_effect_state` in `{"NONE", "COMMITTED", "ALREADY_EXISTING"}` remains unconditionally rejected (`OC-9`).
   - Dispatched PO `TIMEOUT` continues to reject `status == "ERROR"` or `side_effect_state == "NONE"` (`ERR_TIMEOUT_CLAIMS_NO_EFFECT`).
2. **Full v1.18 Shape B `result_payload.data` & Explicit `error: null`:**
   - `result_payload.error` **must be `null`** (superseding the stale `error` prose note at `updated_schemas_v18.md` line 301 while preserving `updated_schemas_v18.md` byte-identical; the cause is carried in `result_payload.data.explanation` on `COMPLETED`, and additionally in `transport_diagnostics` on `TIMEOUT` / `RUNTIME_EXCEPTION`).
   - `result_payload.data` must have the exact 8 Shape B keys (`additionalProperties: false`, `ERR_EVENT_ATTRIBUTES_INVALID`):
     - `po_id`: **explicitly present and `null`** (never an asserted PO identity).
     - `request_id`: non-empty string equal to `trace.request.request_id`.
     - `request_revision`: non-empty string equal to `trace.request.request_revision`.
     - `proposal_id`: non-empty string equal to the referenced `tool_call.attributes.proposal_id` (`ERR_UNKNOWN_RESULT_PROPOSAL_MISMATCH`).
     - `dispatch_claim_id`: non-empty string equal to the referenced `tool_call.attributes.dispatch_claim_id` (`ERR_UNKNOWN_RESULT_CLAIM_MISMATCH`).
     - `idempotency_key`: non-empty string equal to the referenced `tool_call` trusted `idempotency_key`.
     - `dispatched_at`: valid ISO-8601 UTC date-time string with an explicit time component and `Z` UTC suffix (`YYYY-MM-DDTHH:MM:SS[.f{1,9}]Z`, yielding a timezone-aware UTC `datetime`, accepting whole-second, millisecond, microsecond, and nanosecond precision; date-only strings such as `"2026-12-22Z"` or naive/non-UTC timestamps reject with `ERR_EVENT_ATTRIBUTES_INVALID` in both validators and `ValueError` in the SDK builder).
     - `explanation`: non-empty string describing why the business effect remains unconfirmed.
3. **`transport_diagnostics` Consistency:**
   - When `execution_status == "COMPLETED"`: `"transport_diagnostics"` **must be explicitly present with value `null`** (per `updated_schemas_v18.md` line 387 `R (Nullable)`). `ProcurementRuntimeEmitter.record_tool_result(...)` automatically emits explicit `"transport_diagnostics": null` for `UNKNOWN_OUTCOME` when `transport_diagnostics=None`.
   - When `execution_status in {"TIMEOUT", "RUNTIME_EXCEPTION"}`: `transport_diagnostics` **must be a non-null object** with non-empty `code` and `message` strings (`ERR_EVENT_ATTRIBUTES_INVALID`).

---

## 3. Positive Unresolved Trace Guard, Recovery Eligibility & Zero Redispatch

1. **Positive Unresolved Trace Invariant (`ERR_UNRESOLVED_RECOVERY_COMPLETION`):**
   - While any `create_purchase_order` `UNKNOWN_OUTCOME` `tool_result` (whether `COMPLETED`, `TIMEOUT`, or `RUNTIME_EXCEPTION`) has no settling `recovery_check` (`RESOLVED_COMMITTED`, `RESOLVED_ABORTED`, or the retained Week 3 `IDENTITY_CONFLICT` path), the trace **must** record:
     - `trace.execution_status == "RECOVERY_PENDING"`, **and**
     - `trace.last_app_state == "PO_CREATION"` (verified directly on the top-level field as well as forbidding any accepted `COMPLETION` transition).
   - Trace-level `COMPLETED`, `SUCCEEDED`, `RECOVERED`, `FAILED`, `CANCELLED`, `TIMED_OUT`, `RUNTIME_ERROR`, or `last_app_state == "COMPLETION"` (even without a transition event) all fail closed.
2. **Recovery Eligibility & Non-Timeout `unresolved_reason_code` (`RC-01` & `R16-03`):**
   - `COMPLETED` + `UNKNOWN_OUTCOME` is recovery-eligible on the exact same terms as `TIMEOUT` and `RUNTIME_EXCEPTION` (`SAME_TRACE` or `CROSS_RUN`, read-only `RECOVERY_LOOKUP` / `IDEMPOTENCY_LEDGER_LOOKUP`, original `idempotency_key`, `business_payload_sha256`, and `recovery_authorization_ref`).
   - For a `STILL_UNRESOLVED` `SAME_TRACE` recovery referencing a `COMPLETED` + `UNKNOWN_OUTCOME` `tool_result`, `"UNRESOLVED_TIMEOUT"` is rejected (`ERR_UNRESOLVED_REASON_CODE_INVALID`). Producers must use an existing canonical non-timeout reason code (`"LEDGER_RECORD_MISSING_OR_PENDING"`, `"LOOKUP_UNAVAILABLE"`, `"PRIOR_DISPATCH_NOT_FOUND"`, `"INVALID_OBSERVATION"`, `"CONTRADICTORY_RECOVERY_OBSERVATION"`, or `"RECOVERY_BUDGET_EXHAUSTED"`).
3. **No Second PO Dispatch:** A second `create_purchase_order` invocation after an `UNKNOWN_OUTCOME` result continues to fail closed (`ERR_PO_DUPLICATE_DISPATCH_CLAIM` / `ERR_DISPATCH_CLAIM_MISMATCH`).

---

## 4. `tool_result.execution_status` Enum Enforcement & Tightened Frozen-Baseline Bindings

1. **Canonical 3-Value Enum:** Every `tool_result.attributes.execution_status` must be in `{"COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"}` (`ERR_EVENT_ATTRIBUTES_INVALID`). Values such as `"UNAVAILABLE_FROM_SOURCE"`, `"SUCCEEDED"`, `"RATE_LIMITED"`, or `"ERROR"` fail closed.
2. **Tightened Frozen-Fixture Compatibility Bindings (Default Profile Only):**
   - **`POS-11` / `POS-17` `e13` `"ERROR"` exception:** Permitted strictly when `strict_cross_run_completion_refs=False`, `trace_id == "tr_proc_101"`, `environment == "dataset_gen"`, `ingestion_mode == "MANUAL_FIXTURE"`, `fixture_provenance.fixture_id == "fx_s1_01_proc_success"`, non-`STUB_CONTRACT_TEST`, `event_id == "e13"`, `tool_name == "get_supplier"`, and paired `tool_call` `call_sup_01` has exact frozen `arguments_digest == "sha256:0d1365965cd9971ca2f4e7f3523f0ec2d07f6441ea417bd80ffb2b148dc639e0"`.
   - **Retry prior-failure consistency:** Prior retryable `tool_result` failure detection accepts `{"TIMEOUT", "RUNTIME_EXCEPTION"}` (removing `"RATE_LIMITED"` from `tool_result.execution_status`; rate limits belong in `transport_diagnostics` under `RUNTIME_EXCEPTION`), permitting `"ERROR"` only for the exact frozen `e13` binding above.
   - **`POS-17` (`e24`) binding tightened:** Added `environment == "dataset_gen"` to the existing `POS-17` omitted-`approval_request_id` compatibility guard (completing the PR #66 follow-up agreed with Nour and Mohamed).

---

## 5. Preserved Boundaries & Holds
- **`packages/contracts`:** Not modified.
- **`packages/governance-engine` and B3-hashed governance documents (`docs/architecture/governance/`):** Not modified (Mohamed will update `evidence-consistency-and-recovery.md` §6.2 and `GD-27` in a separate governance docs change).
- **`docs/architecture/schemas/updated_schemas_v18.md`, `migrations/`, and `uv.lock`:** Not modified.
- **Open Decisions & Holds:** `M3C.4B-F01` remains open pending joint verification; `OD-05`, `OD-05-MAP`, `OD-06`, `OD-12`, `OD-14`, and `GD-24` remain open; operative governance remains inactive; `G01` remains HOLD at USD 0; `OD-03` remains runtime-disabled.
