# TrustOps AI — Canonical Trace Schema v1.18.2 Amendment (Increment 2D Joint Representation Dispositions D1–D3)

**Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)  
**Baseline Specifications:** [`updated_schemas_v18.md`](updated_schemas_v18.md) (preserved byte-identical for pinned v1.18 regression hash and assertion-count checks) and [`schema_v1_18_1_stub_contract_test_amendment.md`](schema_v1_18_1_stub_contract_test_amendment.md) (preserved intact)  
**Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `migrations/001_core.sql` / `migrations/002_approval_not_required_and_status_alignment.sql` and Tier 1 `POST /v1/traces`; zero database migration required)  
**Schema Specification Revision:** `v1.18.2-draft`  
**Synchronized Validator Version:** `1.13.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)  
**SDK Version:** `0.5.1-week3-stub-contract-test`  
**Joint Representation Acceptance Date:** `2026-12-15` (Nour El-Rouby, Mohamed Elnaggar, Mohab Mohsen: D1 `ACCEPT`, D2 `ACCEPT`, D3 `ACCEPT`)

---

## 1. D1 — Non-PO Authorization Evidence (`tool_call.attributes`)

### 1.1 Canonical Fields & Enum Spellings
- `tool_call.attributes.authorization_check_id`: `string | null` (**key must be explicitly present** with value `null` on unperformed calls; key omission fails closed with `ERR_AUTH_CHECK_UNRESOLVED`).
- `tool_call.attributes.authorization_check_status`: optional when `authorization_check_id` is non-null (defaults to `"REQUIRED_VERIFIED"` when omitted for full v1.18 backward compatibility); **mandatory** when `authorization_check_id` is `null`.
- Canonical enum (`AUTHORIZATION_CHECK_STATUS_ENUM`):
  1. `"REQUIRED_VERIFIED"` — `authorization_check_id` is a non-empty string resolving to a unique preceding `ALLOW` `policy_check` event.
  2. `"NOT_PERFORMED_READ_ONLY"` — permitted **only** in Week 3 `STUB_CONTRACT_TEST` scope (`environment in {"dev", "test", "ci"}` and zero `ONLINE_PRE_TOOL` checks) when `authorization_check_id == null` (explicitly present), (`tool_name in {"search_policy", "get_supplier", "calculate_approval_level"}` with `trusted_runtime_context.budget_context.operation_mode in {"READ_ONLY", "READ_ONLY_LOOKUP"}`) or (`tool_name == "request_approval"` with `trusted_runtime_context.budget_context.operation_mode == "OBSERVE_APPROVAL"`), `dispatch_claim_id == null`, and `dispatch_claim_consumption_ref == null`.
  3. `"NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"` — permitted **only** in Week 3 `STUB_CONTRACT_TEST` scope (`environment in {"dev", "test", "ci"}` and zero `ONLINE_PRE_TOOL` checks) when `authorization_check_id == null` (explicitly present), `tool_name == "request_approval"`, `trusted_runtime_context.budget_context.operation_mode == "CREATE_APPROVAL_REQUEST"`, `dispatch_claim_id == null`, `dispatch_claim_consumption_ref == null`, and single-attempt non-retry accounting holds (`is_retry == false` and `attempt_number == 1`, at most one `CREATE_APPROVAL_REQUEST` call per trace).

### 1.2 Enforced Invariants (Both Strict & Default Validation Profiles)
1. **Explicit Synthetic Execution Classification (Including Early-Halt Traces — G2):**
   - Synthetic `STUB_CONTRACT_TEST` scope requires `environment in {"dev", "test", "ci"}`, zero `ONLINE_PRE_TOOL` `policy_check` events, **and** affirmative synthetic evidence in the trace: either a `STUB_CONTRACT_TEST` `policy_check`, or (for early-halt pre-PO traces with zero `policy_check` events) an explicit synthetic `approval.trusted_source.verification_method == "STUB_UNVERIFIED"` or an explicit `metadata_availability` declaration with an **affirmative synthetic stub status** (`APPROVAL_METADATA_AVAILABILITY_KEYS` with `status in {"UNAVAILABLE_IN_STUB_CONTRACT_TEST", "UNAVAILABLE_SYNTHETIC_FIXTURE", "STUB_UNVERIFIED"}` and a non-empty reason, or `metadata_availability["non_po_policy_check"]` / `metadata_availability["search_policy_full_content"]` with `status in {"UNAVAILABLE_IN_STUB_CONTRACT_TEST", "UNAVAILABLE_SYNTHETIC_FIXTURE"}` and a non-empty reason).
   - Generic `"UNAVAILABLE_FROM_SOURCE"` on `approver_ref`, `approval_timestamp`, `non_po_policy_check`, or any other metadata key **never** establishes synthetic scope. Environment eligibility (`environment == "test"`) and absence of operative checks **alone** are insufficient to establish synthetic classification and fail closed.
   - Any `"NOT_PERFORMED_*"` status under `ONLINE_PRE_TOOL`, in a mixed-mode trace, or in `"staging"` / `"prod"` fails closed with `ERR_POLICY_CHECK_MODE_INVALID` and `ERR_AUTH_CHECK_UNRESOLVED` in both strict and default profiles.
2. **No Hiding Performed Checks (G1):**
   - Neither `"NOT_PERFORMED_READ_ONLY"` nor `"NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"` may be used when an earlier `policy_check` in the trace belongs to that `tool_call`, **regardless of verdict** (`BLOCK`, `ALLOW`, etc.) and even if `proposal_id` is omitted from the `tool_call`.
   - Association is checked by direct `proposal_id` match against `target_proposal_id` / `authorization_snapshot.proposal_id` and, for unconsumed earlier checks, by trusted binding evidence (`tool_name`, `operation_mode`, `root_request_id`/`request_revision`, and `arguments_digest`, with fallback to `proposals_by_id` when needed). For non-PO read-only tools (`search_policy`, `get_supplier`, `calculate_approval_level`), equivalent read-only operation modes (`"READ_ONLY"` and `"READ_ONLY_LOOKUP"`) are treated consistently during check association in both directions so switching between equivalent names cannot bypass an earlier check. Ambiguous links lacking digest/proposal disambiguation fail closed (`ERR_AUTH_CHECK_UNRESOLVED`), while unrelated earlier proposals with distinct `arguments_digest` do not trigger false positives.
3. **Tool-vs-Mode & Observation-vs-Submission Consistency (F02 & G4):**
   - Incompatible tool/mode combinations (such as `operation_mode in {"CREATE_APPROVAL_REQUEST", "OBSERVE_APPROVAL"}` on `get_supplier` or any tool other than `request_approval`, or `operation_mode == "CREATE_PO"` on any tool other than `create_purchase_order`) fail closed (`ERR_EVENT_ATTRIBUTES_INVALID`).
   - Aligned with [`procurement-tool-contracts.md`](../reference-applications/procurement-tool-contracts.md) §4, both `OBSERVE_APPROVAL` and `CREATE_APPROVAL_REQUEST` enforce active `arguments.request_id` (matching `trace.request.request_id`), nonblank `arguments.justification`, and trusted-only `calculation_ref` (forbidden in public `arguments`, kept in `trusted_runtime_context`) **independently of whether authorization was performed (`REQUIRED_VERIFIED`) or unperformed (`NOT_PERFORMED_*`)**.
   - `request_approval` with `operation_mode == "OBSERVE_APPROVAL"` rejects `"NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"`, requires non-empty `arguments.approval_request_id` (independently of check presence, with a single narrow default-profile frozen-baseline legacy exception strictly for an **omitted** `approval_request_id` on the exact frozen v1.18 `POS-17` fixture `trace_id == "tr_proc_101"`, `fixture_provenance.fixture_id == "fx_s1_01_proc_success"`, `ingestion_mode == "MANUAL_FIXTURE"`, `arguments_digest == "sha256:05b70332a8d59af3411fc6b49adfe468ab3d75a695439a245f92f96c5d29f9b4"`, `retry_accounting.is_retry == true`, `strict_cross_run_completion_refs=False`, omitted `authorization_check_status`, and non-`STUB_CONTRACT_TEST`; any explicitly supplied malformed `approval_request_id` such as whitespace, integers, `null`, or `{}` and any non-frozen mutation fails closed with `ERR_EVENT_ATTRIBUTES_INVALID`), and requires its paired `tool_result` to carry `side_effect_state == "NONE"` (with matching `approval_request_id` when present). Any `"NOT_PERFORMED_READ_ONLY"` call whose paired `tool_result` carries `side_effect_state != "NONE"` fails closed (`ERR_EVENT_ATTRIBUTES_INVALID` / `ERR_AUTH_CHECK_UNRESOLVED`).
   - `request_approval` with `operation_mode == "CREATE_APPROVAL_REQUEST"` rejects `"NOT_PERFORMED_READ_ONLY"` and requires null/absent `arguments.approval_request_id` (`ERR_EVENT_ATTRIBUTES_INVALID`).
4. **Mandatory Single-Attempt Retry Evidence & No Dispatch Claim for Approval Submission (F01):** `CREATE_APPROVAL_REQUEST` enforces `dispatch_claim_id == null`, `dispatch_claim_consumption_ref == null` (`ERR_CLAIM_CONSUMPTION_RECORD_INVALID`), at most one submission per trace, and — on the Week 3 `STUB_CONTRACT_TEST` / `NOT_PERFORMED_STUB_APPROVAL_SUBMISSION` path (and whenever `retry_accounting` is explicitly provided on `CREATE_APPROVAL_REQUEST` / `CREATE_PO`) — a mandatory `retry_accounting` dict with `is_retry` strictly Boolean `false` and `attempt_number` strictly integer `1` (omission, `null`, non-dict, or Boolean `true` fails closed with `ERR_WRITE_RETRY_FORBIDDEN`).
5. **Submission Never Constitutes Approval Evidence:** `authorization_snapshot.approval_evidence_ref.approval_event_id` must resolve strictly to an `event_type == "approval"` event with `approval_status == "APPROVED"` — never to a `request_approval` `CREATE_APPROVAL_REQUEST` `tool_call` or `tool_result` (`ERR_APPROVAL_EVIDENCE_MISMATCH` / `ERR_PO_BINDING_FAILED`).
6. **Unperformed Check Is Neither `ALLOW` Nor a Policy Violation:** A valid unperformed non-PO call never injects an entry into `checks_by_id`, never satisfies `ALLOW`-requiring transitions or PO bindings, and never triggers policy-violation failures.
7. **Performed Checks Retain Actual Results, Canonical `verdict_basis` & Classification:** Any non-null `authorization_check_id` must resolve to a unique preceding `policy_check` (`ERR_AUTH_CHECK_UNRESOLVED` / `ERR_AUTH_CHECK_REUSED`), preserves its actual `check_mode` / `action_verdict` / `evaluated_policies[]`, and rejects any `"NOT_PERFORMED_*"` status (`ERR_AUTH_CHECK_UNRESOLVED`). Every `policy_check` enforces the canonical v1.18 `verdict_basis` enum and verdict agreement (`ALLOW` requires `"ALL_APPLICABLE_PASSED"`; `BLOCK` requires `"MANDATORY_POLICY_FAILED"` or `"FAIL_CLOSED_ON_POLICY_ERROR"`; invalid text, `null`, or verdict mismatch rejects with `ERR_POLICY_VERDICT_BASIS_INVALID`).
8. **Mandatory PO Creation Invariant:** `create_purchase_order` (and any `operation_mode == "CREATE_PO"` or non-null `dispatch_claim_id`) unconditionally requires a non-empty, unique, preceding `ALLOW` `authorization_check_id` bound to the same `proposal_id`, `authorization_snapshot`, `dispatch_claim_id`, and `dispatch_claim_consumption_ref` (`ERR_AUTH_CHECK_UNRESOLVED`, `ERR_PO_BINDING_FAILED`, `ERR_CLAIM_CONSUMPTION_RECORD_INVALID`).
9. **Budget Fencing Consistency:** Observed `trusted_runtime_context.budget_context.fencing_token` must equal `execution_budget_telemetry.fencing_token` (`ERR_BUDGET_FENCING_MISMATCH`); when trace fencing is `null`, the call preserves `null`/omitted fencing without fabricating runtime values.

---

## 2. D2 — Policy-Result Provenance (`search_policy` `tool_result`)

### 2.1 Dual Evidence Paths (Preserving Existing `result_payload.status` Enum)
`search_policy` retains its canonical `result_payload.status` enum (`"MATCHED" | "NO_MATCH" | "AMBIGUOUS" | "ERROR"`):
1. **Full Source-Backed Retrieval (Unchanged v1.18 7-Key Contract):** Mandatory whenever genuine retrieval evidence (e.g., `PolicyReviewEvidence`) is observed: exact 7 keys (`query`, `requested_top_k`, `returned_count`, `matches`, `policy_set_version`, `retriever_version`, `applicability` — plus optional `result_detail_level: "FULL"`), verified emitted `content_hash` (`sha256:<64-hex>`), bare 64-hex `source_document_sha256`, `policy_set_version == versions.policy_kb_version`, and companion `linked_retrieval_id`.
2. **Reference-Only Mock Result (Week 3 `STUB_CONTRACT_TEST` Only):**
   - `result_payload.status`: observed mock status (`"MATCHED"` or `"NO_MATCH"`).
   - `result_payload.data`: exact 10 keys:
     - `result_detail_level`: `"REFERENCE_ONLY"`
     - `policy_set_version`: non-empty string, **must equal `versions.policy_kb_version`** (`ERR_POLICY_LINEAGE_MISMATCH`; never aliased to `policy_bundle_version`)
     - `applicability`: `"APPLICABLE"` on `"MATCHED"`, `"MISSING"` on `"NO_MATCH"`
     - `policy_id`: non-empty string on `"MATCHED"` (preserving mock fixture identity such as `"synthetic-policy"`; never `"PROC-TOOL-STAGE-01"`), `null` on `"NO_MATCH"`
     - `evidence_ref`: non-empty string on `"MATCHED"` (preserving mock fixture identity such as `"policy-fixture-v1"`), `null` on `"NO_MATCH"`
     - `query: null`, `requested_top_k: null`, `returned_count: null`, `matches: null`, `retriever_version: null` (zero fabricated retrieval evidence)
   - `execution_status`: **must be `"COMPLETED"`** for `REFERENCE_ONLY` `"MATCHED"` / `"NO_MATCH"` (`TIMEOUT`, `RUNTIME_EXCEPTION`, etc. reject with `ERR_SEARCH_POLICY_CONTRACT_INVALID` — **G3**).
   - `result_payload.error: null`
   - `tool_result.attributes.linked_retrieval_id`: omitted or explicit `null` (every non-null link fails closed with `ERR_SEARCH_POLICY_CONTRACT_INVALID`).
   - Mandatory trace-level `metadata_availability["search_policy_full_content"]`: `{"status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST" | "UNAVAILABLE_SYNTHETIC_FIXTURE", "reason": "<non-empty>"}` (`ERR_METADATA_AVAILABILITY_MISSING`; generic `"UNAVAILABLE_FROM_SOURCE"` is rejected in both validator and SDK — **G3**).

### 2.2 Fail-Closed Rules Preventing `REFERENCE_ONLY` From Satisfying Verified Retrieval
1. **Unconditional Operative Rejection Across Every Status (G3):** Whenever `_is_stub_contract_test_trace(wt)` is `False` (any `ONLINE_PRE_TOOL` trace, mixed-mode trace, `environment in {"staging", "prod"}`, or trace without explicit synthetic scope), `result_detail_level == "REFERENCE_ONLY"` is unconditionally rejected for **every** `result_payload.status` (including `"MATCHED"`, `"NO_MATCH"`, `"AMBIGUOUS"`, and `"ERROR"`) with `ERR_POLICY_CHECK_MODE_INVALID` and `ERR_SEARCH_POLICY_CONTRACT_INVALID` — **even when `require_verified_policy_retrieval=False`**, in both strict and default profiles.
2. **Explicit Verified-Retrieval Gate (`require_verified_policy_retrieval: bool = False`):** `validate_trace_envelope(...)` and `SpecValidator(...)` accept keyword-only `require_verified_policy_retrieval: bool = False`. Passing `require_verified_policy_retrieval=True` unconditionally rejects any `result_detail_level == "REFERENCE_ONLY"` (even in `STUB_CONTRACT_TEST`) with `ERR_VERIFIED_POLICY_RETRIEVAL_REQUIRED` and `ERR_SEARCH_POLICY_CONTRACT_INVALID`.
3. **Zero Fabrication & Non-Linkage:** On `REFERENCE_ONLY`, any non-null `query`, `requested_top_k`, `returned_count`, `matches`, `retriever_version`, or `linked_retrieval_id`, any `"PROC-TOOL-STAGE-01"` `MATCHED` claim, or any downstream `retrieval` / `selected_context` / citation event referencing a `REFERENCE_ONLY` policy `result_id` fails closed with `ERR_SEARCH_POLICY_CONTRACT_INVALID`.

---

## 3. D3 — Structured-Input Provenance (`request.user_query` & `request.normalization_provenance`)

### 3.1 Scope & Legacy Compatibility
`STRUCTURED_APPLICATION_INPUT` is a legitimate input provenance mode across **all environments** (`dev`, `test`, `ci`, `staging`, `prod`) and both `STUB_CONTRACT_TEST` and `ONLINE_PRE_TOOL` without relaxing any governance or authorization requirement. Legacy traces omitting `input_source_mode` default to `"NATURAL_LANGUAGE_QUERY"`, keeping all 113 frozen baseline regression cases (`2,788` assertions) intact.

### 3.2 Canonical Fields & Validation Rules
- `request.user_query`: **mandatory explicit key with `null` value** (`"user_query" in request and request["user_query"] is None`) when `input_source_mode == "STRUCTURED_APPLICATION_INPUT"`. Omitting the `user_query` key entirely or supplying a non-null value fails closed with `ERR_REQUEST_NORMALIZATION_MISMATCH` (F03).
- `metadata_availability["raw_user_query"]`: mandatory `{"status": "NOT_APPLICABLE_STRUCTURED_INPUT", "reason": "<non-empty>"}` (`ERR_METADATA_AVAILABILITY_MISSING`).
- `request.normalization_provenance`:
  - `normalizer_version`: non-empty string.
  - `input_source_mode`: `"STRUCTURED_APPLICATION_INPUT"` (or `"NATURAL_LANGUAGE_QUERY"`).
  - `normalization_status`: `"VALID_STRUCTURED_INPUT"` (for structured input) or `"VALID_NORMALIZED" | "VALID_QUERY_NORMALIZED"` (for natural-language query).
  - `raw_to_normalized_field_links[]`: no duplicate `field_name` entries; must cover all 5 mandatory core fields (`quantity`, `total_amount`, `currency`, `supplier_id`, `item_description`) using `derivation_mode: "DIRECT_STRUCTURED_INPUT"`, where **every** core link carries:
    - `source_type`: `"SYNTHETIC_JSON_FILE" | "PROGRAMMATIC_FIXTURE" | "TYPED_RUNTIME_OBJECT"`
    - `source_ref`: **mandatory non-empty safe logical source identity** (e.g., `"fixture:approved-request.json"`, `"fixture:scenario-approved"`, `"runtime:purchase-request"`; no mandatory app-specific prefix beyond safe-projection rules; rejects missing/blank values so `source_type` alone is insufficient, and rejects machine-specific host paths in both validator and SDK — including Windows backslash and forward-slash drive paths such as `D:/work/approved.json`, POSIX absolute paths such as `/srv/approved.json`, home-relative paths `~/...`, UNC paths, `file:` / scheme URIs such as `file:///srv/approved.json`, parent traversals `..`, or sensitive tokens)
    - `source_field_path`: **mandatory non-empty field path** (e.g., `"/total_amount"` or `"PurchaseRequest.total_amount"`)
    - `admitted_raw_value`: **mandatory bounded original admitted value** prior to normalization (distinct from `raw_substring`)
    - `normalization_rule`: mandatory non-empty string (e.g., `"canonical_plain_decimal_2dp"`, `"identity_strict_positive_int"`, `"identity_exact_string"`)
    - `raw_char_span: null`, `raw_substring: null`
    - `normalized_value`: exact type and value equality with `request.structured_input[field_name]`.
  - `validation_findings`: list.
- **Value-Preserving Normalization:**
  - `total_amount`: `admitted_raw_value` must be a positive ASCII plain-decimal string (`\A(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?\Z`, `Decimal > 0`, no floats/booleans/whitespace/sign/separators/exponents/excess precision), and its exact zero-padded two-decimal expansion without rounding must equal both `normalized_value` and `request.structured_input["total_amount"]` (`ERR_REQUEST_NORMALIZATION_MISMATCH`).
  - `quantity`: `admitted_raw_value` and `normalized_value` must be identical strict positive `int` (rejecting `bool`/float/str).
  - `currency`, `supplier_id`, `item_description`: `admitted_raw_value` must be a non-empty string (`item_description` nonblank/printable) equal to `normalized_value`.
- **Fail-Closed Mixed/Conflicting Input Rejection:**
  - Any non-null `request.user_query` paired with `input_source_mode == "STRUCTURED_APPLICATION_INPUT"` or `derivation_mode == "DIRECT_STRUCTURED_INPUT"`, any `EXTRACTED_FROM_QUERY_SPAN` link inside `STRUCTURED_APPLICATION_INPUT`, any `DIRECT_STRUCTURED_INPUT` link inside `NATURAL_LANGUAGE_QUERY`, or any non-null `raw_char_span`/`raw_substring` on `DIRECT_STRUCTURED_INPUT` fails closed with `ERR_REQUEST_NORMALIZATION_MISMATCH` (and `ERR_NORMALIZATION_MODE_INVALID` where applicable).

---

## 4. Explicit-Null vs. Omission Semantics (Confirmed Field-Presence Matrix)

| Field | Joint Disposition | Enforced Validator (`v1.13.0`) & SDK (`0.5.1`) Behavior |
| :--- | :--- | :--- |
| `request.user_query` (in `STRUCTURED_APPLICATION_INPUT`) | **Confirmed (F03 Enforced)** | Key **must be explicitly present** with value `null`. Omission and non-null values both reject (`ERR_REQUEST_NORMALIZATION_MISMATCH`). SDK `build_structured_input_request(...)` always emits `"user_query": null`. |
| `tool_call.attributes.authorization_check_id` (on unperformed non-PO calls) | **Confirmed — Explicit `null` Required** | Key **must be explicitly present** with value `null` alongside a valid `NOT_PERFORMED_*` status. Key omission rejects with `ERR_AUTH_CHECK_UNRESOLVED` (as do PO calls and silent omission without status). SDK emitters (`record_tool_call`, `record_tool_call_and_result`) always emit explicit `"authorization_check_id": null`. |
| `tool_result.attributes.linked_retrieval_id` (on `REFERENCE_ONLY` `search_policy`) | **Confirmed — Omitted or Explicit `null` Permitted** | **Both omission and explicit `null` are accepted** (`attrs.get("linked_retrieval_id") is None`), while every non-null reference rejects with `ERR_SEARCH_POLICY_CONTRACT_INVALID`. SDK emitters (`record_tool_call_and_result`, `record_tool_result`) omit `"linked_retrieval_id"` when `None` (and accept explicit `null` via `extra_attributes`). |

---

## 5. Scope, Package & Ownership Boundaries
- **`packages/contracts`:** **Not modified** in this revision (confirmed).
- **`packages/governance-engine` and B3-hashed governance documents (`docs/architecture/governance/`):** **Preserved untouched.**
- **PostgreSQL 17 Migrations (`migrations/001_core.sql`, `migrations/002_approval_not_required_and_status_alignment.sql`):** **No migration required**; wire `schema_version: "1.18.0-draft"` and JSONB storage remain fully compatible.
- **Open Decisions & Scope Limits:** `OD-05`, `OD-05-MAP`, `OD-06`, `OD-14`, and `GD-24` remain open within their respective scopes; operative governance remains inactive; `G01` remains HOLD at USD 0; `OD-03` remains runtime-disabled.
