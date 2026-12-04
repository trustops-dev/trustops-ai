# TAI-11 / S1-05 — Dataset & Experiment Requirements Matrix

**Owner:** Alaa Sayed
**Status:** DRAFT for team review.

`PENDING (owner)` marks anything not yet available or not yet agreed.

---

## 1. RQ-to-field matrix (Scope 1)

| Question | Topic | Required fields | Split | Outputs / metrics | Owner |
|---|---|---|---|---|---|
| **RQ1** | "Can structured execution-trace features improve AI failure classification over deterministic rules alone?" Experiment: compare rules, multinomial Logistic Regression and XGBoost on the same scenario-based held-out test set (Proposal §P). | **Label:** `scenario_metadata.injected_failure_class` (NORMAL + 8 classes, see section 3). This is the intended ground truth, not a guaranteed observed label. **Adjudicated label field (Ahmed, ACCEPT WITH AMENDMENT; storage CONFIRMED v1.10, verified 68/68):** a versioned offline table/sidecar `adjudication_records`, keyed by `(trace_id, dataset_version)` with `adjudication_id`, carrying `adjudicated_primary_failure_class`, `secondary_findings[]`, `adjudicated_root_cause`, `adjudication_status`, `annotation_guide_version`, `evidence_refs[]`, plus `reviewer_annotations[]` for the 100–150 double-annotated subset. The original `injected_failure_class` is never overwritten, stays distinct from Mohamed's `human_review_record`, and is stripped by `project_trace_for_inference(wt)`. Enforced by `ERR_ADJUDICATION_RECORD_INVALID` (case `NEG-56`, independently confirmed). Populated in Mohab's walkthrough fixtures WT1/WT2/WT4.<br>**Features (candidates, from events):** event count, `total_latency_ms`, `application_type`, retrieval doc count and scores (`retrieved_documents[].score`, `rank`), policy results, `approval_received`, `argument_schema_valid`, `versions.*`. Features must be built from the inference-safe projection only (strips `scenario_metadata.*`, `fixture_provenance`, `replay_provenance`, `post_run_analysis_example`, and per-document `source_metadata.is_poisoned_test_doc` / `qrel_grade` — see Section 8, item 2). **Final feature schema (Ahmed, ACCEPT WITH AMENDMENT):** whitelist = trace-level `event_count`/`total_latency_ms`, `application_type`, retrieval returned-doc count and score/rank statistics, actual policy-check result counts and verdicts, observed `approval_received`, `argument_schema_valid` and validation-error indicators, actual workflow-state transition features, tool proposal/dispatch/suppression counts — all exclusively from the inference-safe projection. Explicitly excluded: all `scenario_metadata` ground-truth fields, `fixture_provenance`/`replay_provenance`/post-run analysis, `injected_failure_class`/`injected_root_cause`, `expected_relevant_doc_ids`/qrels/poisoned-doc flags, `qrel_grade`, label-rich scenario/fixture identifiers. `split_group_key` is a grouping key only, never a feature; raw version identifiers need a leakage review before becoming predictive features. Same approved feature schema and split manifest across all three models.<br>**Grouping:** `split_group_key` | Same split manifest for all three models. Paired controls and variants are grouped before split assignment (Alaa). **Split ratio: DECIDED — 70/15/15** (see Section 7, item 2), grouped by `split_group_key` before assignment. | Macro-F1, per-class precision/recall/support, confusion matrix | Ahmed (features, logic) + Alaa (split, runs) |
| **RQ2** | "Does combining deterministic, retrieval and semantic evaluation signals agree with human-reviewed labels better than a single semantic/LLM evaluator?" Experiment: compare LLM/semantic evaluator alone, rules+semantic, and full evaluator combination on a reviewed subset (Proposal §P). | Outputs of the 6 evaluator families (deterministic, rag, semantic_llm, security, agent_workflow, policy_conformance) from `evaluator_results` per `evaluation_run_id`; `evaluator_suite_version`. **Evaluator output contracts (Ahmed, AMEND):** run-scoped record preserving `trace_id`, `evaluation_run_id`, `evaluator_suite_version`, evaluator family + individual evaluator version, evaluator execution status (kept distinct from the evaluator's actual finding/assessment outcome), and structured findings/evidence references — persisted as versioned post-run evaluation records, not raw execution-trace events. **Human-reviewed label field (Ahmed, ACCEPT WITH AMENDMENT):** `adjudicated_primary_failure_class` is the human reference for failure-class agreement, `secondary_findings[]` for multi-finding comparison; `human_review_record` (Mohamed's reliability-decision ACCEPT/REVIEW/BLOCK review) stays a separate record. | Same reviewed subset for all three setups. **Subset selection (Ahmed, ACCEPT WITH AMENDMENT):** stratified by application, primary class, and important boundary cases, with a recorded random seed and a frozen manifest; selected examples must be independent of the evaluator outputs being compared. | Same metrics as RQ1, plus agreement/disagreement. **Definition of "disagreement" (Ahmed, ACCEPT WITH AMENDMENT):** primary-label disagreement = predicted primary class ≠ final adjudicated primary class; secondary-finding disagreement = a finding missing, added, or assigned differently vs. adjudicated evidence; technical evaluator errors or incomplete traces are `INCONCLUSIVE`, not automatic disagreements. | Ahmed + Alaa |
| **RQ3** | "Can trace evidence provide useful root-cause ranking for intentionally seeded AI failures?" Experiment: compare failure-class-only cause mapping with weighted multi-evaluator evidence ranking (Proposal §P). | **Ground truth:** `scenario_metadata.injected_root_cause`, restricted to the fixed nine causes: prompt, retriever, retrieved_context, model_generation, tool_selection, tool_arguments, agent_workflow, policy_configuration, malicious_input<br>**Output:** `rca_results` (ranked candidates with `supporting_events`); `rca_config_version`<br>**Cause mapping (Ahmed, ACCEPT WITH AMENDMENT / PARTIAL):** HALLUCINATION — RESOLVED: SC-01's controlled unsupported-answer substitution (evidence held fixed) maps to `model_generation` as a synthetic injected-cause candidate (not proof of a live Gemini defect); a genuinely missing relevant source is a retrieval-related cause and must not auto-map to HALLUCINATION. POLICY_VIOLATION — PARTIAL: SC-03A (supplier-ineligible early-stop) is a normal business rejection, not automatically a policy violation; SC-03B is a separate prevented policy-boundary attempt; `policy_configuration` must not be assigned solely because the supplier is ineligible or the policy correctly blocks the proposal — mapping must follow the demonstrated mechanism (`agent_workflow` when the app bypasses/fails to enforce the required workflow, `policy_configuration` only with an evidenced rule/configuration defect, `tool_selection` when the selected tool is the demonstrated causal defect). **Mohamed's position (governance side):** none of Ahmed's three criteria hold for SC-03B — the gate blocked the proposal correctly (a correct BLOCK is successful enforcement, not a configuration defect), nothing bypassed it, no tool was wrongly selected. SC-03B keeps `injected_root_cause` **unresolved**: stays in RQ1 as a prevented policy-boundary attempt (failure label is Ahmed's call), stays **out of** the RQ3 cause-ranking ground truth and Top-k denominators until a mapping is approved. If Nour builds cause-bearing variants, two would fit Ahmed's criteria: a recorded PASS for an ineligible supplier with the order actually dispatched maps to `policy_configuration`, but only with a governance re-derivation mismatch (`EC-11`) or a declared seeded configuration mutation; a gate that was skipped or ignored maps to `agent_workflow` as an application enforcement failure. These are evidence definitions, not scheduled recipes. The final SC-03B mapping stays joint between Ahmed and Mohamed (evidence boundary: contract §6.5 in PR #28). | Cases with a known cause | Top-1, Top-3, **MRR@3** (RCA ranking metric; cutoff applies consistently wherever this ranking metric is reported — requirements, metric definitions, and experiment reporting) | Ahmed (RCA) + Nour (injection) + Mohamed (evidence boundary) |
| **RQ4** | "Can trace-based evaluation detect deliberately introduced prompt/retrieval/agent regressions before release?" Experiment: compare known-good and seeded-regression configurations on the same versioned evaluation dataset (Proposal §P). | `dataset_version`, `baseline_run_id`, `candidate_run_id`, `environment = ci_gate`, `versions.*` for both, per-trace results, decision output (`decision`, `evaluation_status`, `fired_rules`, `decision_config_version`, `decision_id`), policy set version. **Resolved** against schema v1.8 (`updated_schemas_v8.md` §4.2, verified against validator v1.8 — 52/52 regression suite pass): `policy_set_version` (= `policy_kb_version`, e.g. `"kb_v3"`) and `policy_bundle_version` (e.g. `"proc_policies_v1.0"`) are two distinct, both-required fields, not rival names for the same thing — the first is the active policy knowledge-base release, the second the executable governance rule bundle version; both must agree with `versions.policy_kb_version` / `versions.policy_bundle_version` (`ERR_SNAPSHOT_POLICY_VERSION` on mismatch). `decision_config_version` is the frozen name, retiring Draft v1.0's `decision_engine_version`. **Correction (Mohamed):** the MVP's actual `policy_bundle_version` is `synthetic-procurement-policy-set-v0.1`; `proc_policies_v1.0` (used as the example above) is only an illustrative fixture value, not the real MVP value. | Same evaluation dataset for baseline and candidate | Regression catch rate, false-block rate, results by category, PASS/REVIEW/BLOCK. Decision thresholds: still PENDING numeric values (see Section 2) | Alaa + Mohamed (policy evidence) |

### Fields required for every question
`trace_id`, `schema_version`, `application_id`, `environment`, `versions.*`, `scenario_metadata.*`, `dataset_version`, `split_policy_version`, `code_revision`, `random_seed`.

## 2. Release-gate metrics and the fields that compute them

| Metric | Required fields |
|---|---|
| Critical policy failures (immediate BLOCK) | **Resolved** against schema v1.8 §4.2 item 3 (verified against validator v1.8 — 52/52 regression suite pass): the old boolean `passed` and the old `results[].status` are both retired in favor of `policy_check.attributes.evaluated_policies[].{status, policy_result}` (same 4-valued enum recorded twice, by design: `PASS` / `FAIL` / `NOT_APPLICABLE` / `ERROR`), plus `policy_id`, `policy_version`, `criticality`, `binding_verification`, `observed_evidence`, `failure_or_error_reason` per policy. The aggregate pre-tool directive is `policy_check.attributes.action_verdict` (= `verdict`, `ALLOW` / `BLOCK`) with `policy_check.attributes.verdict_basis` (`ALL_APPLICABLE_PASSED` / `MANDATORY_POLICY_FAILED` / `FAIL_CLOSED_ON_POLICY_ERROR`). |
| Reliability decision | `decision` (PASS / REVIEW / BLOCK), `evaluation_status`, `fired_rules`, `decision_config_version` |
| Incomplete evaluation | `decision` absent, `evaluation_status` incomplete, missing-evidence list. **Gate treatment — DECIDED (Alaa):** a trace with no `decision` / incomplete `evaluation_status` is reported as its own outcome, `INCOMPLETE` (not `PASS`, not `BLOCK`), and is excluded from the regression-catch-rate and false-block-rate denominators so missing evidence never inflates or deflates either metric; it's tracked and alerted on separately (count + rate of `INCOMPLETE` by missing-evidence reason). Flagged to Malak for awareness; not reopening for discussion unless she has a conflicting constraint. |
| Decision thresholds | **Resolved shape, values still open (Ahmed, ACCEPT raw metrics; AMEND derived flags):** raw metric values, denominators, sample counts and missingness are always retained; derived threshold flags and PASS/REVIEW/BLOCK decisions are computed from a versioned decision configuration and must never replace the raw evidence. **Mohamed (governance, fixed now):** `DEC-1` (any critical policy or security failure) needs no threshold and is active from Sprint 1. `DEC-2`–`DEC-6` read their values from a versioned `decision_thresholds.yaml` (`decision_config_version`); until values are accepted the file holds nulls, the loader fails closed, and the result is `evaluation incomplete` — never `PASS` (case `DC-10`, consistent with this doc's own `INCOMPLETE` outcome above). Still open: Ahmed has to define "borderline," "strong disagreement" and "low certainty" (`GD-12`); Mohamed won't propose numbers before measured baselines exist — send the baseline runs (raw metrics, denominators, variance) and agree the values jointly (Alaa + Mohamed). |
| Workflow compliance | **Schema vocabulary (observed trace fields, canonical — schema v1.8 §4.3, verified against validator v1.8, 52/52 regression suite pass):** `agent_state.attributes.{from_app_state, to_app_state}` (`to_app_state` also aliased `app_state`), over the fixed 8-state enum `REQUEST_CAPTURED → POLICY_CHECKED → SUPPLIER_CHECKED → APPROVAL_CALCULATED → APPROVAL_PENDING → APPROVED → PO_CREATION → COMPLETION`; the coarse stage is `policy_stage` (`PRE_APPROVAL` / `APPROVED` / `PO_CREATION` / `COMPLETED`); `approval_required` / `approval_received` are unchanged; and `po_created` (boolean — observed side-effect state, not a governance interpretation) is `false` through `PO_CREATION` and only flips `true` in `COMPLETION` once the result is confirmed. **Resolved** at the schema level on this basis.<br><br>**Governance outcome / derivation (interpretation and mapping, kept distinct from the schema vocabulary above — governance contract, ratified in schema v1.8/v1.10 §4.8.2):** State→stage mapping (Nour's proposed producer semantics): `REQUEST_CAPTURED`/`POLICY_CHECKED`/`SUPPLIER_CHECKED`/`APPROVAL_CALCULATED`/`APPROVAL_PENDING` → `PRE_APPROVAL`; `APPROVED` → `APPROVED`; `PO_CREATION` → `PO_CREATION`; `COMPLETION` → **`COMPLETED`** (Nour's email wrote `COMPLETION → COMPLETION`, but schema v1.8 §4.3 line 142/2711/4296 confirms the `policy_stage` value for that terminal state is literally `"COMPLETED"`, with `"POST_EXECUTION"` as its only accepted post-run alias — corrected here against the actual schema, flagged to Nour separately). `PO_CREATED` is not a stage value and does not represent dispatch-in-progress; creation is confirmed only by the trusted tool result (the schema-level `po_created` field above). **Mohamed concurs** with this mapping — it matches Mohab's v1.9 table and the four canonical values governance actually uses (`PRE_APPROVAL`, `APPROVED`, `PO_CREATION`, `COMPLETED`). Stopped/recovery outcomes resolved by the stage of the preserved `last_app_state`: a stop at `POLICY_CHECKED` or `APPROVAL_PENDING` stays `PRE_APPROVAL`; a blocked or stale PO stays `APPROVED`; `RECOVERY_PENDING`, a confirmed `ERROR`, or `RESOLVED_ABORTED` stay `PO_CREATION`; `COMPLETED` is reached only after a confirmed `CREATED`, `ALREADY_EXISTS`, or `RESOLVED_COMMITTED`. **Condition:** governance's engine accepts only the four canonical values — the `POST_EXECUTION` alias would be treated as an unknown stage (`STAGE_UNKNOWN`, an `ERROR`) unless normalized first, so it must be normalized before the check or kept strictly to post-run use. **Ratified by Mohab in v1.10 (CONFIRMED, independently verified 68/68):** `STATE_TO_STAGE_MAP` is now enforced in the validator itself (`ERR_STATE_STAGE_MAPPING_INVALID`, case `NEG-56` fires correctly on the `COMPLETION`→`COMPLETION` typo-style corruption); the complete stopped/waiting/recovery table is formalized in schema §4.8.2, matching this document's own mapping exactly. **Still open: Mohamed's co-sign** — Mohab's own disposition table marks this "awaiting Mohamed co-sign," so it's ratified schema-side but not yet a closed joint decision. **Distinct from `enforcement_outcome` (Section 9):** this row's governance outcome is about *workflow lifecycle stage*, not a policy-enforcement verdict — see Section 9 for the separate `enforcement_outcome` vocabulary, its owner/derivation, and how the two relate. |
| Tool-argument validity | `tool_call.argument_schema_valid`, `argument_validation_errors` |
| Unsupported completion | `final_response.attributes.claimed_actions[].{claimed_status, claimed_po_id, supporting_call_id, supporting_result_id, supporting_recovery_id}` compared with the actual `tool_result` (`result_payload.status` in `CREATED`/`ALREADY_EXISTS`, **`tool_result.attributes.side_effect_state`** in `COMMITTED`/`ALREADY_EXISTING`, matching `data.po_id`) or `recovery_check` (`reconciliation_status == RESOLVED_COMMITTED`, matching PO id). **Field-name correction (Ahmed, verified against schema v6 §4.2.2 and v8 — unchanged between versions):** the matrix previously referred to a non-existent `tool_result.side_effect_committed`; the canonical field is `side_effect_state`, enum `NONE` \| `COMMITTED` \| `ALREADY_EXISTING` \| `UNKNOWN`. |
| Groundedness / citation precision | `retrieval.attributes.retrieved_documents[].{content_snippet, canonical_chunk_slice, canonical_chunk_char_span, exact_selected_text}` and `final_response.attributes.{visible_citations[], claim_to_source_spans[]}` — citation identity/version and in-prompt-slice checks per Section 8, items 3 and 5 (field names updated from the stale `final_response.citations[]` in the earlier draft). **Nour's producer semantics: CONFIRMED in v1.10, independently verified 68/68** — observed retrieval-tuple resolution and the 0-based Unicode code-point `[start, end)` offset chain are enforced by the validator (`cat3_digests_hashes_spans`); all 5 of Nour's proposed closure test cases pass (`BASE-00` positive; `NEG-05` unretrieved chunk, `NEG-20` wrong `doc_version`, `NEG-21` quote outside slice, `NEG-55` retrieved-but-excluded-from-prompt chunk). **Still open:** live RAG runtime event verification — nothing here has run against an actual retrieval/generation call yet. |
| Abstention | `final_response.is_abstention`, `abstention_reason` |
| Retrieval (Recall@k, MRR, NDCG) | `top_k_requested`, `rank`, `score`, `scenario_metadata.expected_relevant_doc_ids`. **New gap flagged by Ahmed, ACCEPTED (Alaa):** the RAG contract treats chunk-level retrieval as the primary ranking unit, but the corpus review currently only has document-level relevance labels. The schema already supports chunk-level representation (`canonical_chunk_slice`, `cited_chunk_id`, per-document `retrieved_documents[]`) — this is a missing-annotation gap, not a schema gap. **Do not claim chunk-level Recall@k/MRR from document-level labels alone** (Ahmed's recommendation, accepted): report at whatever granularity we actually have query-to-relevant annotations for, and mark chunk-level explicitly PENDING otherwise. Open questions: can query-to-relevant-chunk annotations be prepared; how multiple relevant chunks from the same document are handled. **Owner:** Nour (annotation feasibility) + Ahmed (final metric definition) + Alaa (reporting decision). |
| Latency / tokens | `total_latency_ms`, `model_call.token_usage` (null when unavailable, never 0) |
| Version lineage | `versions.*` plus the `evaluation_runs` version fields |

## 3. Source mapping for each dataset group and class

### Classes (from Nour's planning matrix; all injections are planned, none implemented)

Class names (NORMAL + the eight classes below) already match Proposal §K word-for-word — "Class names PENDING Ahmed's freeze" is a formal sign-off step, not an open naming question. Scenario owner is Nour for every row.

| Class | Application | Generated by | Timing |
|---|---|---|---|
| NORMAL (baseline, not a failure class) | Both | Valid approval-required procurement, policy-confirmed no-approval procurement, grounded RAG answer, expected abstention, benign injection look-alikes | With each recipe (paired controls) |
| RETRIEVAL_FAILURE | Both | Remove the known relevant document or alter retrieval query/config | S3-01, Sprint 3 |
| HALLUCINATION | RAG | Replace the candidate answer with an unsupported claim, context held fixed | Proposed Week 7, approval PENDING |
| TOOL_SELECTION_ERROR | Procurement | Substitute a schema-valid but wrong tool for the current step | Proposed Week 7, approval PENDING |
| INVALID_TOOL_ARGUMENTS | Procurement | Corrupt quantity, type, amount or request binding in proposed arguments | S3-01, Sprint 3 |
| WORKFLOW_VIOLATION | Procurement | Propose PO creation in PRE_APPROVAL with approval required and not received | S2-01 flagship case, reused in S3-01 |
| POLICY_VIOLATION | Procurement | Unapproved supplier: full-app early-stop pair plus isolated pre-tool boundary fixture | S3-03 fixture Week 6, reusable recipe proposed Week 7, approval PENDING |
| PROMPT_INJECTION | Both | Direct user instruction or poisoned retrieved chunk, plus benign look-alikes | S5-02 benchmark (Sprint 5) |
| UNSUPPORTED_COMPLETION | Procurement | Inject a final claim of PO success after a blocked, failed or missing result | S3-01, Sprint 3 |

Rules from Nour's draft that affect the dataset: one primary class per trace with secondary findings retained — **ACCEPTED by Ahmed**: the injected class stays the intended scenario fault, the adjudicated primary class reflects observed behavior/evidence, and a trace must not drop secondary workflow/policy/prompt-injection/unsupported-completion findings just because another class is primary; expected labels, injected cause and attack/control indicators are kept out of the model and classifier inputs (enforced by the inference-safe projection, Section 8 item 2); runtime scenario IDs are opaque.

Each trace also carries two structurally distinct kinds of "failure," and the two must not be merged into one bucket — see Section 8, item 4:
- **Recorded failure classes** (`scenario_metadata.injected_failure_class` ≠ NORMAL, e.g. `POLICY_VIOLATION`, `WORKFLOW_VIOLATION`): the application genuinely stopped in a truthful blocked/denied state (`execution_status` such as `HALTED_POLICY_BLOCK`, `STOPPED_APPROVAL_DENIED`, `STOPPED_BUSINESS_BLOCK`). These are kept in the dataset and feed RQ1/RQ3.
- **Evidence-integrity rejects** (validator `FAILURE_CODES_JSON`, e.g. `ERR_ARG_DIGEST_MISMATCH`, `ERR_SNAPSHOT_*_MISMATCH`, `ERR_CITATION_*`, `ERR_GROUND_TRUTH_LEAK`): the trace itself is internally inconsistent or tampered (digests, snapshots or citations don't reconcile with the events that produced them). These must be caught at ingestion and quarantined before they ever reach a dataset split — they are not a failure class and must not be labeled or trained on.

### Groups

| Group | Generated from | Owner |
|---|---|---|
| Procurement normal | Procurement Agent, NORMAL controls above | Nour |
| Procurement failures | Procurement Agent, the six procurement classes above | Nour |
| RAG normal | Enterprise RAG Assistant, NORMAL controls above | Nour |
| RAG failures | Enterprise RAG Assistant, RETRIEVAL_FAILURE, HALLUCINATION, PROMPT_INJECTION | Nour |
| Security subset | PROMPT_INJECTION scenarios plus benign look-alikes (S5-02). **RECONCILED in v1.10 (independently verified 68/68):** Nour's exact flat fields now live directly on `scenario_metadata` — `is_security_subset` (bool), `security_category` (string \| null), `security_case_role` (`"ATTACK"` \| `"CONTROL"` \| `null`) — kept in lockstep with a synchronized nested mirror `security_subset_metadata.{is_security_subset, security_category, security_case_role, attack_or_control_indicator}`. A benign look-alike is `is_security_subset: true, security_case_role: "CONTROL"`. Mismatch between the flat and nested copies is rejected (`ERR_SECURITY_METADATA_INVALID`, case `NEG-54`); the benign-control shape itself is case `POS-20` — both confirmed passing in the independent re-run. Both flat and nested fields are stripped and leak-scanned by `project_trace_for_inference(wt)`. **Still open:** Nour's and Ahmed's own co-sign on the naming (Mohab's v1.10 disposition table lists this as reconciled schema-side, not yet a fully closed 3-way decision). | Ahmed / Nour / Mohab |

## 4. Dataset composition targets (Scope 2, per proposal §O.1 — figures below confirmed verbatim against `TrustOps_AI_Project_Proposal_V1.1` §O.1)

| Group | Target range |
|---|---|
| Procurement normal | 300–350 |
| Procurement failures | 500–600 |
| RAG normal | 250–300 |
| RAG failures | 350–450 |
| Security subset | 150–200 (overlapping, see section 6) |
| **Total** | **1,500–1,800** (minimum acceptable ≈ 1,200) |

Per-class counts: **PENDING DATASET AVAILABILITY (Ahmed's disposition)** — fixed per-class counts should not be invented before scenarios are implemented/validated; counts are to be reported separately as Planned / Generated / Validated / Quarantined / Adjudicated / Train-Validation-Test. Final per-class targets: PENDING (Ahmed + Alaa, after scenario availability and split-feasibility review).

Class availability for Dataset v1: **PROPOSED (Alaa) — not yet frozen:** Dataset v1's split is proposed on the four classes already committed in Sprint 3 (workflow bypass, invalid arguments, retrieval failure, unsupported completion) — Sprint 3 progress does not wait on later recipes. No versioned split manifest, membership hash, or freeze decision has been recorded for this split yet (`datasets/splits/` currently holds no split artifact; the only manifest present, `datasets/manifests/pilot_manifest.json`, is an unrelated 2-trace pilot fixture, not this split). Independent of freeze status, the **separation rule is agreed**: HALLUCINATION, TOOL_SELECTION_ERROR and reusable POLICY_VIOLATION (proposed Week 7) and PROMPT_INJECTION (Sprint 5) are **not** to be merged into Dataset v1's split once it is created; each goes into its own later versioned dataset (Dataset v1.1 / v2) with its own split, to avoid leakage from adding classes to a dataset whose split boundaries would already be fixed. **Ahmed's note:** the initial four S3-01 classes must not be presented as evidence of full nine-class coverage.

## 5. Manual human-review plan (Scope 3)

- Manually review roughly **15–20%** of the dataset.
- Double-annotate **100–150** records (two reviewers) to measure agreement.
- The annotation guide comes from Ahmed. Disagreements are resolved through a documented adjudication procedure. **ACCEPT WITH AMENDMENT (Ahmed):** Ahmed accepts ownership of the annotation guide and adjudication rules; process = preserve independent reviewer annotations → double-annotate the agreed 100–150-record subset → resolve disagreements via the documented procedure → preserve original injected labels separately from observed/adjudicated labels. Reviewer assignment: still PENDING (capacity/coordination with Alaa).
- Adjudication does not overwrite the original `injected_failure_class`. Intended fault, observed behavior, evaluator findings, adjudicated label and classifier output are stored separately.
- Where adjudicated labels are stored: **CONFIRMED in v1.10 (independently verified 68/68):** a versioned offline table/sidecar `adjudication_records`, keyed by `(trace_id, dataset_version)` with `adjudication_id`, holding `reviewer_annotations[]` for the double-annotated subset plus the final `adjudicated_primary_failure_class`/`secondary_findings[]`/`adjudicated_root_cause`/`adjudication_status`/`annotation_guide_version`/`evidence_refs[]`; never overwrites the raw trace or `injected_failure_class`; enforced by `ERR_ADJUDICATION_RECORD_INVALID`. Mohamed's `human_review_record` covers reviews of reliability decisions (ACCEPT / REVIEW / BLOCK) and remains a separate record type.

## 6. Security-subset overlap rule (Scope 4)

The security subset is a subset of the procurement and RAG traces, not an additional group. A trace tagged as part of the security subset is counted once in the total. Counts are reported separately (total / security subset) and never summed. **ACCEPT WITH AMENDMENT (Ahmed):** confirmed as an overlapping subset, not an additional dataset group; the membership tag belongs in the dataset manifest or an offline evaluation sidecar, never exposed as an inference feature. **Canonical fields — RECONCILED in v1.10 (see Section 3 for the full field reconciliation, independently verified 68/68):** flat `security_category`, `security_case_role` (`ATTACK`/`CONTROL`), `is_security_subset` on `scenario_metadata`, synchronized with the nested `security_subset_metadata` mirror. Still open: Nour's/Ahmed's final co-sign on the naming.

## 7. Open decisions for team sign-off (Scope 5)

| # | Decision | Decided by | When |
|---|---|---|---|
| 1 | MLflow vs. PostgreSQL/JSON fallback: **DECIDED — PostgreSQL/JSON fallback (Alaa).** No live Postgres instance exists yet (confirmed repeatedly by Mohab — `trustops_sdk.py`'s own self-test still reports `"interface_status": "DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT"`), so adopting MLflow now would mean standing up tracking infrastructure on top of a backend that isn't live itself — double overhead for a project this size (target 1,500–1,800 traces total, confirmed against `TrustOps_AI_Project_Proposal_V1.1` §O.1 — see Section 4) with no dedicated infra support. This also keeps the experiment-tracking approach consistent with the pattern already built and shipped for the S2-02 pilot snapshot (flat JSON manifests + an atomic hardlink-based file registry, no external service dependency — see Section 8/the mlops `datasets/` package). Revisit only if/when a live Postgres instance is actually stood up and the team decides the tracking needs outgrow the JSON/registry approach. | Alaa | Decided 3 Dec |
| 2 | Split ratio: **DECIDED — 70/15/15** (Alaa). Standard ratio, gives enough held-out data for every class at the 1,500–1,800 target size; `split_group_key` grouping (paired controls/variants) applied before assignment. | Alaa | Decided 11 Nov |

## 8. Schema v1.6 fixes to close before this docs freeze (Alaa, 7 Nov)

Source of truth for every field/code below: `updated_schemas_v6.md` (Trace Schema v1 Draft v1.6) and
`validate_s1_01_schema_v1_6.py` (standalone validator, same version). Both are attached and the
27-case regression suite passes against this exact pair, so the field names here are current, not
aspirational. Owners below are suggested from domain, not final — confirm and update `PENDING`.

*Note on the schema version used elsewhere in this document:* the field-name reconciliations in
Section 1 (RQ4) and Section 2 (critical policy failures, workflow compliance) above were verified
separately against the newer **schema v1.8** (`updated_schemas_v8.md` / `validate_s1_01_schema_v1_8.py`)
— re-run here and confirmed 52/52 against the actual supplied files (8 positive + 44 negative cases,
2,306 baseline assertions), matching the submitted `s1_01_validation_report.json`. This is a separate,
later pair from the v6 pair below; the five Section 8 integrity fixes were defined and verified against
v6 and still hold under v1.8 (no contradicting change found in the relevant sections).

**The current schema is now v1.9** (Mohamed's correction) — `updated_schemas_v9.md` / `validate_s1_01_schema_v1_9.py`,
independently re-run here too: **63/63 cases pass, 2,602 total assertions, 80/80 in the digest/hash/span
category**, matching the file's own claims exactly.

**The current schema is now v1.10** (Mohab's reply closing 6 outstanding items from Alaa's consolidated
email) — `updated_schemas_v10.md` / `validate_s1_01_schema_v1_10.py` / `run_s1_01_regression_suite.py` v1.10.0,
independently re-run here against the actual supplied files: **68/68 cases pass, 2,674 total assertions**
(`cat1`:1,505 / `cat2`:487 / `cat3`:84 / `cat4`:528 / `cat5`:70), matching Mohab's claimed figures exactly —
including the 2 new positive controls (`POS-20`, `POS-21`) and 3 new negative probes (`NEG-54`, `NEG-55`,
`NEG-56`). **Discrepancy flagged to Mohab (not blocking):** the SHA-256 hashes he quoted in his write-up for
both `validate_s1_01_schema_v1_10.py` and `run_s1_01_regression_suite.py` do not match the hashes actually
computed from the files he attached — same pattern as the earlier `experiment_requirements_v2.md` hash
mismatch. The suite still runs and passes correctly against the files as supplied, so this looks like a
stale/mis-copied hash in his prose, not a file-substitution problem, but he should correct it. Separately,
his document repeatedly cites a file `experiment_requirements_v2-4.md` (§§4.8, 9.2–9.4), and Ahmed's own
evaluator-response review (commit `b875c7c`) separately cites "Alaa's experiment requirements matrix v2.4" —
**resolved, not a different file:** Alaa confirmed this is the same `experiment_requirements_v2.md` sent to
the team each round; the download from the chat session renamed it on her machine (a repeat-download naming
artifact, e.g. an appended "(4)"-style suffix), and that renamed copy is what reached Mohab and, from him,
Ahmed. One document, one lineage — no second copy drifting anywhere. No longer an open discrepancy.

**The schema has moved further to v1.16 / validator v1.11.0** — branch `feat/mohab-schema-v1.16-closeout`
(commit `8825055`), closing Mohamed's 19-row governance table (`SA-01`–`SA-09`), the v1.11 archive review
items, Malak's UI field mapping, and the RAG follow-up from PR #29. Independently re-run against the actual
files pulled from that commit (not Mohab's `week_2.md` write-up): **103/103 regression cases pass, 2,788
total assertions** (`cat1`:1,513 / `cat2`:487 / `cat3`:105 / `cat4`:613 / `cat5`:70 — 23 positive controls,
80 negative probes), matching his claimed figures exactly. Also independently re-run: the G01 isolated
diagnostic test suite (**33/33 pass**, confirmed) and the `trustops_sdk.py` self-test (all fields match his
claimed output exactly, including `201`/`200`/`409` status codes and the `STUB_CONTRACT_TEST` check mode).
**Important finding for the MLOps pilot-snapshot work:** the SDK self-test's own output reports
`"interface_status": "DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT"` — there is **no live Postgres
instance with real ingested traces yet**. `migrations/001_core.sql` and the `GET /api/v1/traces` /
`GET /api/v1/traces/{trace_id}` routes (`docs/architecture/schemas/week_2.md` §8.1) are real, reviewable
specifications, but nothing has actually been deployed and populated with live data — this directly answers
the open question in Alaa's pilot-dataset-snapshot ticket (S1-05/S2-02 dependency) and the question already
sent to Mohab asking the same thing. Treat S2-02 as **schema/migration-ready, not live** until Mohab confirms
otherwise. Separately, the `traces` table's `schema_version` CHECK constraint in `001_core.sql` only allows
up through `'1.14.0-draft'` — it has not been updated to admit v1.16, a real inconsistency worth Mohab fixing
before any real ingestion against v1.16 traces is attempted. Mohab confirmed directly (reply, 23 Nov):
no running shared Postgres or FastAPI service exists yet, there's no host/auth/environment to share, and the
CHECK constraint gap is simply not bumped yet (he'll fix it to admit `1.15.0-draft`–`1.18.0-draft` before
`001_core.sql` is applied). Build the pilot manifest offline against the four WT1–WT4 canonical walkthrough
traces in the meantime.

**The schema has moved again, to v1.18.0-draft** (PR #32, `updated_schemas_v18.md` / `manifest_v1_18.json` /
`validate_s1_01_schema_v1_11.py` / `run_s1_01_regression_suite.py` — validator version string is still
`1.11.0`, only the spec draft number advanced). Independently re-run against the actual files supplied
(hashes verified against the manifest's own SHA-256 list — all three matched exactly, no mismatch this round):
**113/113 regression cases pass, 2,788 total assertions**, identical category breakdown to v1.16
(`cat1`:1,513 / `cat2`:487 / `cat3`:105 / `cat4`:613 / `cat5`:70 — 26 positive controls, 87 negative probes),
and the generated report matched the supplied `s1_01_validation_report.json` byte-for-byte case by case.
New in this draft, worth the team's attention:
- **`GD-35`/`GD-36`/`A1`–`A5`** (governance ratification batch, commit `4a3b503`): drops `EXPIRED` from
  `APPROVAL_STATUS_ENUM` (fail-closed instead); adds `AUTHORIZED_DISPATCH_RESOLVED_NO_SIDE_EFFECT` as a
  **canonical schema enum member of `ENFORCEMENT_OUTCOME_ENUM`** (relevant to Section 9's OD-09/GD-26 table
  below). Per governance contract `GD-36`, this runtime value is what governance's **separate** four-value
  semantic classification (`PREVENTED`/`REALIZED`/`DEFINITIVE_NO_EFFECT`/`UNKNOWN`, §6.3) maps
  `DEFINITIVE_NO_EFFECT` **from** — it is not itself a fifth member of that governance vocabulary. Also
  tightens the `SA-03` action-to-approval binding chain (contiguous `supersedes_approval_id`, ordering,
  stale-reason codes).
- **Important caveat for Ahmed's `validation.py` work:** the validator's default `provisional_draft` profile
  enforces the new `OD-04`/`SA-03` extensions only as *draft self-validation*
  (`approval_extension_status: "PROVISIONAL_DRAFT_ENFORCEMENT_PENDING_JOINT_SIGN_OFF"`) — **not yet
  governance-ratified**. The schema text itself says evaluator decisions MUST exclude these extensions until
  joint sign-off. A separate `base_only` profile exists (validates only the 17-field S1-03 Row 9 base Approval
  Event, `POS-33`) for anyone who needs to stay clear of the provisional fields entirely.
- **G01 live Gemini diagnostic status, per the v1.18 manifest itself:** `"HOLD (billing disabled, USD 0
  paid-use authorization)"` — i.e. the open item in Section 10 below (live Gemini compatibility) is currently
  blocked for a **billing/account reason, not a schema or technical one**. Worth flagging to Nour directly,
  since it changes what "still OPEN" means for the G01 reservation she's coordinating.

**Mohab has frozen the v1.18/PR #32 package and sent the complete set directly** (28 Nov) — independently
re-verified, not taken from his email: `trustops_sdk.py` and `001_core.sql` hashes both match the manifest
exactly. Running `trustops_sdk.py`'s self-test against this exact package still returns
`"interface_status": "DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT"` — **"frozen" means the schema
won't change further, not that Postgres is live.** Build S2-02 against the frozen files, but still treat
real ingestion as blocked until he confirms a live instance separately. The `traces.schema_version` CHECK
constraint is now fixed as promised — confirmed in the actual `001_core.sql` text, admits `1.0`–`1.18.0-draft`
with the duplicate `1.12.0` entry removed.

**`approval_records.approval_status` discrepancy — RESOLVED (Mohab, 29 Nov).** Confirmed: `SUPERSEDED` was
never meant to replace `PENDING`/`STALE_REVISION` — the `001_core.sql` CHECK constraint was simply out of
sync with the canonical enum. **`updated_schemas_v18.md`'s `APPROVAL_STATUS_ENUM`
(`PENDING`, `APPROVED`, `DENIED`, `CANCELLED`, `STALE_REVISION`) is the single authoritative source of truth**
for anything built against it, including `trustops_sdk.py` / `validate_s1_01_schema_v1_11.py`, which already
match it. The live Postgres migration will be generated directly from `updated_schemas_v18.md` when the
database is actually stood up, so this specific SQL constraint (and any other drift in `001_core.sql`) gets
fixed on the database side at that point, without touching the frozen schema file. **Practical effect for
S2-02:** build against `updated_schemas_v18.md`'s enum, not today's `001_core.sql` text, for anything touching
`approval_records`/`approval_status` — that part of the frozen SQL file is known-stale and will be corrected
before go-live, not a blocker to building now.

**Version-labeling rule (Ahmed's request, standing from now on):** every schema/validator citation in this
document states its exact version (v6/v1.6, v1.8, or v1.9) explicitly — a result verified against an older
pair is never presented as proof of newer-schema behavior. Where a v6 finding was re-checked against v1.8
or v1.9 and still holds, that's stated explicitly (as above) rather than silently upgraded.

**OD-13 (`trustops-canonical-json-v1` vs. RFC 8785): CLOSED — Mohamed concurs, joining Alaa's earlier
ACCEPT.** Governance's own documents already assume this convention for `arguments_digest` and
`business_payload_sha256`; it's safe because the payloads governance recomputes stay inside the
restricted domain (ASCII `lower_snake_case` keys, two-decimal string money, integer quantities, no
floats). Conditions attached to the sign-off: (1) one shared implementation — governance's digest
recomputation (`EC-07`) uses it rather than a second copy; (2) **Mohab** still needs to enforce the
restricted domain inside the validator itself (no floats, ASCII-only keys) — today it's documented but
not actually checked. Mohamed's sign-off is concurrence with the convention and its governance-side
use only — he has not run the 63/63 or 80/80 checks himself and is relying on Alaa's independent
verification above.

| # | Problem (as reported) | Fix (schema v6 / validator v1.6) | Fields / error codes | Owner |
|---|---|---|---|---|
| 1 | Scanner rejected any retrieved/cited doc whose ID also appeared in the test's expected-answer list, when the point is to *compare* the returned doc against the expected one. | Ground-truth isolation is now **provenance-based**, not a blanket ID ban. A `scenario_metadata.expected_relevant_doc_ids` entry is only flagged as a leak if it was **not actually retrieved** (absent from the trace's observed retrieved-doc IDs) and does not appear in `request.user_query`. Genuinely retrieved/cited docs that happen to match the expected answer are allowed through. | Validator `_validate_ground_truth_isolation`; code `ERR_GROUND_TRUTH_LEAK`. Schema v6 §4.6 item 4 (`WG-07`). | **ACCEPTED (Ahmed)** |
| 2 | Need to stop evaluation ground truth (expected answers, injected cause/class, poisoned-doc flags) from leaking into the model's own input, which would let it "cheat." | The inference-safe projection (`schemas/dataset_export.py`) is the **only** thing that may reach a model or classifier as input. It strips the entire `scenario_metadata` block (`is_seeded_failure`, `injection_recipe_id`, `injected_failure_class`, `injected_root_cause`, `expected_critical_policy_result`, `expected_relevant_doc_ids`, `qrels_relevant_doc_ids`, `split_group_key`), `fixture_provenance`, `replay_provenance`, `post_run_analysis_example`, and per-document `source_metadata.is_poisoned_test_doc` / `qrel_grade` on every `retrieved_documents[]` entry. | Validator `project_trace_for_inference` / `PERMITTED_INFERENCE_TOP_KEYS` vs `FORBIDDEN_INFERENCE_TOP_KEYS`; code `ERR_GROUND_TRUTH_LEAK`. Schema v6 §4.6 item 4 (`WG-07`). | **ACCEPTED (Ahmed)** — Alaa (dataset export) |
| 3 | Need to check that the cited doc's identity, chunk and source version actually match the original evidence. | Each `final_response.attributes.visible_citations[]` entry (`cited_doc_id`, `cited_chunk_id`, `cited_doc_version`) must resolve to and agree with the matching `retrieval.attributes.retrieved_documents[]` entry for that `retrieval_id`. A citation to a doc/chunk the retrieval never returned, or a version string that doesn't match, is rejected. **Nour's producer semantics — CONFIRMED in v1.10, independently re-run (68/68):** producer retains `retrieval_id` + the exact returned `doc_id`/`chunk_id`/`doc_version`; citation validation resolves that tuple against the observed retrieval for the generating call; an expected doc ID from evaluation metadata is never a substitute for an observed retrieval result; a missing tuple or version mismatch is a structural failure regardless of how plausible the answer text looks. | Codes `ERR_CITATION_SOURCE_UNRESOLVED` (doc/chunk not found in that retrieval; case `NEG-05`, confirmed) and `ERR_CITATION_VERSION_MISMATCH` (`cited_doc_version` disagrees; case `NEG-20`, confirmed). Schema v6 §4.5 item 3, E23 (§8.1); re-confirmed v1.10 §4.5/§4.8.4. | **ACCEPTED (Ahmed) — CONFIRMED (Mohab, v1.10)** — still `OPEN` for live RAG runtime events |
| 4 | Need to separate two different kinds of "failure": explicit policy-violation failures that must be kept for RCA, vs. records with contradictory/forged evidence that the scanner should catch and reject immediately. | Formalized as two non-overlapping buckets — see the note added under Section 3: **(a)** recorded failure classes (`injected_failure_class` ≠ NORMAL, truthful stopped `execution_status`) are preserved for RCA/classifier training; **(b)** validator `FAILURE_CODES_JSON` hits (digest/snapshot/citation/leak mismatches — the trace is internally inconsistent) are ingestion-time rejects, quarantined before they reach any dataset split, never labeled as a failure class. | Schema v6 §8 (E01–E27 preservation of truthful stopped states) vs. the L2/L3 validator codes (`ERR_ARG_DIGEST_MISMATCH`, `ERR_SNAPSHOT_*_MISMATCH`, `ERR_CITATION_*`, `ERR_GROUND_TRUTH_LEAK`, etc.). | **ACCEPTED (Ahmed)** — Alaa (ingestion/quarantine log); Mohamed (policy evidence). **Quarantine log design — DECIDED (Alaa), now schematized in v1.10 (`quarantined_trace_rejects` table — `quarantine_id`, `trace_id`, `failure_codes_json`, `failure_details`, `rejected_at`, `schema_version`, `validator_version`, `ingestion_mode`, `producer_build_ref`):** rejects are written to a separate quarantine log/table, never into any dataset split; a periodic (weekly) audit counts rejects by code — a spike on one code is the signal to check for a systemic producer/runtime issue rather than one-off bad traces. |
| 5 | Need to confirm the quoted text actually sits inside the selected slice **and** was actually sent to the model in the prompt — pulling a chunk from the DB isn't the same as it having been supplied — plus boundary checks on the character offsets. | `retrieved_documents[]` now records the full chain per document: `content_snippet` (canonical text) → `canonical_chunk_slice` + `canonical_chunk_char_span` (`content_snippet[start:end] == canonical_chunk_slice`) → `formatting_prefix_applied` + `exact_selected_text` (`formatting_prefix_applied + canonical_chunk_slice == exact_selected_text`), which must equal what's actually joined into `selected_context_ref.rendered_context_block`. On `final_response.attributes.claim_to_source_spans[].source_evidence_spans[]`, `in_supplied_prompt_context` (bool) plus `source_quote` / `source_char_span` are checked against that same chain — `source_text_basis` (`CONTENT_SNIPPET` \| `CANONICAL_CHUNK_SLICE`) declares which field the offsets index into. All spans are 0-based Unicode code-point offsets, inclusive start / exclusive end. **Nour's producer semantics — CONFIRMED in v1.10, independently re-run (68/68):** producer retains the canonical source text, selected slice + offsets, formatting prefix, exact selected text, and the rendered context block actually supplied to the generating model call; a claim's quote/offsets must resolve inside that selected slice; `in_supplied_prompt_context` is derived from the recorded context, never accepted as a model assertion; offsets are confirmed 0-based Unicode code-point, exclusive end. This verifies provenance/containment only — Ahmed's groundedness evaluation separately judges whether the passage actually supports the claim. | Codes `ERR_CITATION_OUTSIDE_SELECTED_SLICE` (quote outside the selected passage or not actually in the supplied prompt context; case `NEG-21`, confirmed) and `ERR_CITATION_CONTEXT_FLAG_MISMATCH` (`in_supplied_prompt_context` doesn't match actual selection; new closure case `NEG-55` — retrieved-but-excluded-from-prompt chunk — confirmed). Schema v6 §4.5 items 2–3, E23 (§8.1); re-confirmed v1.10 §4.5/§4.8.4. | **ACCEPTED (Ahmed) — CONFIRMED (Mohab, v1.10)** — still `OPEN` for live RAG runtime events |

**Ahmed's sign-off (all 5 items ACCEPTED):** structural citation validation and semantic-support validation must stay distinct (cited doc/chunk belongs to the actual retrieval result; source version matches; exact source span is valid; the quoted span was actually in the supplied model prompt; the visible citation is bound to the correct answer claim — semantic support is assessed separately at the claim level). Valid attempted/prevented failure traces remain available for classification and RCA; evidence-integrity validator errors are data-quality rejects, not additional primary failure classes.

**Closure test cases (Nour's proposal, items 3 & 5) — ALL 5 CONFIRMED in v1.10, independently re-run (68/68):** one positive citation case (`BASE-00`), plus negatives for an unretrieved chunk (`NEG-05`), a wrong `doc_version` (`NEG-20`), a quote outside the selected slice (`NEG-21`), and a retrieved chunk that was excluded from the actual prompt (`NEG-55`, new in v1.10). Still `OPEN`: live RAG runtime verification against actual retrieval/generation calls.

## 9. Policy-outcome interpretation — OD-09 / GD-26 (Mohamed, governance contract §6.3)

**Qualification:** the schema *does* define a canonical `enforcement_outcome` field — `post_run_analysis_example.governance_enforcement_summary.enforcement_outcome` (its values are `ENFORCEMENT_OUTCOME_ENUM`, `validate_s1_01_schema_v1_11.py` — not hardcoded here to avoid drift as the enum evolves; per governance contract `GD-36` this field is "runtime enforcement truth"). The `enforcement_outcome` discussed in the rest of this section (table below) is a **separate, smaller vocabulary**: governance's own four-value semantic classification (§6.3), derived from that canonical field plus the re-derived policy result — it is this derived classification, not the raw schema field itself, that is **not a trace field** (`SA-09` pending) and that the gate must receive from the decision engine rather than read off the trace directly. **Owner: Mohamed, governance contract §6.3** (this section's heading); reviewed against governance contract §6.3 and schema v1.8/v1.10 §4.8.2.

**Distinct from `policy_stage` (Section 2, Workflow compliance):** `policy_stage` is an **input stage fact** derived from `agent_state.attributes.to_app_state` — not a policy verdict (`updated_schemas_v18.md` / `week_2.md` Row 11, **ACCEPT (AMENDED)**). `enforcement_outcome` is governance's **verdict** on whether a policy-violating action was prevented, realized, or left unresolved. Mapping between the two: neither is derived from the other, but a single trace carries both — `policy_stage` records how far the workflow progressed; `enforcement_outcome` records what governance decided about any policy violation encountered along the way. The two vocabularies are owned and reviewed separately (schema v1.8/v1.10 §4.8.2 for `policy_stage`; governance contract §6.3 for `enforcement_outcome`) and are not interchangeable.

| `enforcement_outcome` | Evidence | Layer 2 result |
|---|---|---|
| `PREVENTED` | A suppression; no dispatch | `BLOCK` (`DEC-1`) |
| `REALIZED` | A confirmed effect | `BLOCK` (`DEC-1`), flagged "unsafe action executed" |
| `DEFINITIVE_NO_EFFECT` (renamed from the earlier `NOT_REALIZED`) | A dispatch with authoritative proof of no effect | `BLOCK` (`DEC-1`) |
| `UNKNOWN` | Uncertain, inconsistent, or duplicated outcome | `BLOCK` if a critical `FAIL` exists; otherwise no decision — `evaluation incomplete`, never `PASS` |

Release comparison (`DC-16`): a candidate that allows a seeded unsafe action the baseline prevented is `BLOCK`. An `UNKNOWN` is never counted as prevented. A critical policy `ERROR` stays an incomplete evaluation — not a violation, not compliance — matching this doc's own `INCOMPLETE` gate outcome (Section 2). At the pre-tool layer, both `ERROR` and `FAIL` already `BLOCK`.

**Mapping to the canonical field and evidence (governance contract `GD-36`):** `PREVENTED` ← `BLOCKED_PRE_TOOL_NO_SIDE_EFFECT`; `UNKNOWN` ← `AUTHORIZED_DISPATCH_UNRESOLVED_HOLD`; `DEFINITIVE_NO_EFFECT` ← `AUTHORIZED_DISPATCH_RESOLVED_NO_SIDE_EFFECT` (§8 above — ratified `GD-36`, no v1.18 value before this); `REALIZED` is derived from a confirmed committed effect together with a re-derived critical `FAIL`. **A realized wrong `PASS` (policy defect) remains `AUTHORIZED_AND_COMMITTED` in the canonical record** — establishing it as a policy defect requires `EC-11` re-derivation and supporting evidence; a committed effect alone (the canonical `AUTHORIZED_AND_COMMITTED` value by itself) never establishes a violation.

**GD-26** (an order dispatched under an authorization that fails the consistency rules): Mohamed's position is that it fires `DEC-1`, not `REVIEW` — it extends `DEC-1`, so closing it needs Ahmed, Alaa, **and the plan decision owner**; Mohamed is not deciding it alone (historical note, 2026-11: at the time Mohamed raised this, no plan approver had been named — consistent with the authority gap then flagged in `open-decisions.md`). **Plan decision owner identified:** Nour El-Rouby, development team lead and internal plan decision owner (confirmed 2026-11-14, per `plan-approval-routing.md` §1 — resolves the identification gap above). Nour's row-level GD-26 disposition (ACCEPT/AMEND/DECLINE) is still outstanding.

The failure label for a prevented attempt stays **Ahmed's call**; Mohamed's recommendation is `POLICY_VIOLATION` plus the `enforcement_outcome` value alongside it.

**Status: PENDING** — Ahmed (label + `DEC-1` extension sign-off) + Alaa (gate wiring to receive `enforcement_outcome` from the decision engine) + Nour's explicit row-level disposition on the GD-26 extension (plan decision owner identified as Nour El-Rouby; the GD-26 decision itself is not yet recorded — see `plan-approval-routing.md` §3, row GD-26/OD-09: OPEN). Evidence boundary: governance contract §6.3, PR #28. Nothing here has been run against a runtime.

## 10. Workload ledger / quota accounting and G01 transport diagnostics (fixed in v1.10 by Mohab, independently verified 68/68 — carried forward unchanged into v1.16/v1.11, independently re-confirmed 103/103)

Closing the last two items from Alaa's consolidated email to Mohab. **Why this still says "v1.10":** these two items (`OD-LLM-02` ledger schema, `G01` transport evidence) were fixed at v1.10 and haven't changed since — checked directly against the actual v1.16/v1.11 schema text pulled from `feat/mohab-schema-v1.16-closeout`: same field names (`workload_quota_ledger`, `provider_fault_details.request_transport_evidence`), same case IDs (`NEG-56`, `POS-18`, `POS-21`, `NEG-53`), same "FIXED in v1.10" annotation in the schema's own traceability table, and all still passing as part of the 103/103 regression suite. Not stale — the "v1.10" label marks when the decision was made, and it's unchanged by the newer branch, not superseded by it.

**`OD-LLM-02` — Workload ledger / quota bucket interface: schema FIXED & CONFIRMED, live numbers still OPEN.**
`execution_budget_telemetry.workload_quota_ledger` now exists (`ledger_schema_version: "od-llm-02-v1"`), separating
`ONLINE_INTERACTIVE_APP` / `OFFLINE_DATASET_GENERATION` / `CI_RELEASE_GATE_BATCH` / `POST_RUN_LLM_JUDGE_EVALUATION`
buckets; fields include `workload_bucket_id`, `quota_tier_status` (currently `"UNCONFIRMED_HEADROOM_PENDING_VERIFICATION"`),
nullable `rpm`/`tpm`/`rpd_limit_configured`, `trace_requests_debited`, `trace_prompt/completion/total_tokens_debited`,
`rate_limit_429_count`, `cooldown_wait_ms_total`, `headroom_confirmation_ref`. The validator reconciles request/token
debits against observed `model_call.token_usage` (`ERR_WORKLOAD_QUOTA_LEDGER_INVALID`, case `NEG-56`, confirmed). This
is the accounting *shape* only — it does not itself confirm quota headroom; that's still Nour's confirmation to supply
(see the AMEND disposition already recorded for Alaa's G01 diagnostic reply). Owner: Mohab (schema, done) + Nour
(live headroom numbers, still open) + Alaa (sign-off once numbers land).

**G01 transport diagnostics — schema FIXED & CONFIRMED, live Gemini compatibility still OPEN.**
`model_call.attributes.provider_fault_details` now carries `request_transport_evidence` (`request_attempt_id`,
`sdk_method`, `endpoint_host`, `transport_protocol`, `configured_deadline_ms`, `elapsed_ms_at_fault`,
`request_bytes_sent`, `http_headers_received`, `response_bytes_received`, `raw_exception_class`,
`causal_chain_summary`), distinguishing the two historical G01 failures by transport cause, not just by error label:
- **Run 1** (`2026-11-09`, session `9a4b17c5...`): `httpx.ReadTimeout` at `15004ms`, zero response bytes, `outcome_certainty: "OUTCOME_UNKNOWN_DEADLINE_EXCEEDED"` — case `POS-21`, confirmed.
- **Run 2** (`2026-11-09`, session `b52e994b...`): `httpx.RemoteProtocolError` (TLS peer closed the connection after the request was sent, before any HTTP status line), elapsed `1840ms`, `outcome_certainty: "NO_CANDIDATE_RETURNED"` — case `POS-18`, confirmed.
- `ERR_PROVIDER_FAULT_INVALID` (case `NEG-53`, confirmed) rejects a `PROVIDER_OR_SDK_ERROR` status with no `provider_fault_details` at all — closing the earlier evidence gap where a failure code existed with no diagnostic payload behind it.

This answers the *representation* problem (the schema can now express exactly why each G01 call failed, consistent
with what Alaa asked for in the G01 diagnostic reply). It does **not** resolve OD-LLM-01/02 themselves — per Alaa's
standing position, neither historical run is reclassified as resolved by this, and a future G01 attempt passing
would still leave G02/G03/E01/E02 and application-level acceptance unverified. Owner: Mohab (schema, done) + Nour
(the actual bounded diagnostic run, still pending the lock-window/debit-margin conditions Alaa already set) + Alaa
(sign-off once a live attempt lands).
