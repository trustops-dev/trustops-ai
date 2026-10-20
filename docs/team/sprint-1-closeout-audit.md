# Sprint 1 closeout audit (S1-07)

| | |
|---|---|
| **Task** | [TAI-13 · S1-07 Sprint 1 Closeout: Completion Verification & Gap Audit](https://trustopus.atlassian.net/browse/TAI-13) |
| **Auditor** | Malak Sayed |
| **Date** | 2026-10-20 |
| **Audited state** | `dev` at commit `59767ba` (all merged Sprint 1 work), plus the closed taxonomy PR #15 |
| **Scope** | Verification only. No contract was edited. Each gap is routed to its owner. |

## 1. Result

**Sprint 1 does not meet its Definition of Done. Recommendation: NO-GO for declaring the contracts frozen. CONDITIONAL GO for Sprint 2, limited to the work listed in [section 7](#7-go--no-go-recommendation).**

| Question | Answer |
|---|---|
| Are all six contracts written? | **5 of 6.** The failure taxonomy (S1-03) is not on `dev`. |
| Does every contract have the sign-offs its own TESTS section names? | **No. 0 of 6.** |
| Do the hand-validated fixtures pass? | **RAG fixture: passes, with notes. Procurement fixtures: do not pass** (5 written rules broken). |
| Does each of the 8 failure classes have an app, mechanism and owner? | **Yes, all 8.** Three have no approved schedule. |
| Are the four named decisions closed? | **2 of 4.** Provider and orchestration are chosen. MLflow-vs-fallback and split ratio are open. |
| Gaps found | **17:** 2 Critical, 7 High, 5 Medium, 3 Low ([section 6](#6-gap-list)). |

All six Jira tasks (TAI-7 to TAI-12) show **Done**. The evidence below does not support that for any of them under its own TESTS section.

## 2. Sprint 1 Definition-of-Done checklist

The checklist is each task's **TESTS** section and **Report back with** line, read from Jira. Required sign-offs are the people those sections name.

Legend: **Met** · **Partly** (written, but a TESTS item is missing) · **Not met**.

| Contract | Written | Required reviewers (from its TESTS) | Reviews found | Other TESTS items | Status |
|---|---|---|---|---|---|
| **S1-01** App behavior (TAI-7, Nour) | Yes, 12 docs, PR #11 | Ahmed, Mohab, Mohamed, Alaa, written | **0 of 4.** The sign-off table in [handoffs.md](../architecture/reference-applications/handoffs.md#sign-off-record-template) is all PENDING. [acceptance.md](../architecture/reference-applications/acceptance.md) says BLOCKED. PR #11 was approved by Malak only. | Coverage check (8 classes): met. Hand-walk of the state machine against the S1-02 schema: not recorded. | **Partly** |
| **S1-02** Trace schema (TAI-8, Mohab) | Yes, PR #16 | None named | PR approved by Nour | Fixture walkthrough: **fails for procurement** ([section 3](#3-trace-fixture-validation)). Field-group coverage: met. Decision log: met (10 gaps, no recorded answers). | **Partly** |
| **S1-03** Taxonomy and evaluators (TAI-9, Ahmed) | **No.** Only on closed PR #15 | Peer review against the taxonomy checklist | **None.** PR #15 was never reviewed and was closed. | Self-audit (no evaluator output used as its own label): met in the PR text. Checklist items missing, see G-01. | **Not met** |
| **S1-04** Governance (TAI-10, Mohamed) | Yes, PR #14 | All five teammates acknowledge | **0 of 5.** The contract's own header says no teammate has reviewed it. PR approved by Nour. | Traceability, structural separation, non-overwrite: all met ([contract §3, §7.1](../architecture/governance/governance-contract.md), [decision-flow.md](../architecture/governance/decision-flow.md)). | **Partly** |
| **S1-05** Dataset and experiments (TAI-11, Alaa) | Yes, PR #18 | None named | PR approved by Nour | Source mapping: met. Completeness: partly, many fields are PENDING ([G-14](#6-gap-list)). Open decisions flagged: met. | **Partly** |
| **S1-06** Dashboard UX (TAI-12, Malak) | Yes, PR #17 | Nour, Ahmed, Mohab, Mohamed, Alaa acknowledge | **0 of 5.** The [owner packet](../architecture/dashboard/owner-review-packet.md) is prepared and not sent. PR approved by Nour. | Coverage check: met (17 contract tests pass). Paper walkthrough: met ([paper-walkthroughs.md](../architecture/dashboard/paper-walkthroughs.md)). | **Partly** |

How to read "reviews found": a PR approval is a code review, not the written sign-off the TESTS sections ask for. It is listed so the record is complete. Three PRs (#14, #16, #18) had a review requested from Malak that was still open when they were merged, so Malak's review is also outstanding on all three (S1-04, S1-02, S1-05).

## 3. Trace fixture validation

**What was checked.** The three fixtures in [Trace Schema v1 §7](<../architecture/schemas/Week 1 Execution Deliverable Trace Schema v1 (Draft) & Interface Boundaries.md>): `tr_proc_101` (procurement success), `tr_proc_102` (approval bypass), `tr_rag_210` (RAG failure). The task requires one procurement and one RAG fixture. All three were checked.

**How.** Every rule written in the schema's §3 (envelope, event header), §4 (per-event attributes) and §8 (the ten gap resolutions) was applied to each fixture field by field: required keys, enums, ID links, ordering, timestamps, and cross-event consistency (for example, a blocked proposal has no tool call, and the verdict matches the per-policy results). There is no machine-readable schema to run (`packages/contracts` only has an empty `__init__.py`), so the rules are Malak's reading of the document. The checking script was a throwaway and is not committed, because this task makes no code changes.

### Verdict

| Fixture | Structure, enums, IDs, ordering, cross-references | Rules from §4 and §8 | Verdict |
|---|---|---|---|
| `tr_rag_210` (RAG) | Pass | Pass | **Passes**, with findings F-7, F-8, F-9 |
| `tr_proc_101` (procurement success) | Pass | **5 rules broken** (F-1 to F-4) | **Does not pass** |
| `tr_proc_102` (procurement bypass) | Pass | **4 rules broken** (F-2, F-3, F-5, F-6) | **Does not pass** |

What passes in all three: required keys, enum values, unique event IDs, 1..N sequence numbers, parent links, `total_latency_ms` equal to completed minus started, ranks 1-based and contiguous, scores non-increasing, policy verdict consistent with its per-policy results, `violation_reason` only when a policy failed, `side_effect_committed` true only for a successful purchase order, no fabricated zero token counts. The bypass fixture correctly shows a blocked proposal with no tool call, a BLOCKED result with no side effect, and a false completion claim kept separate.

### Findings

| ID | Fixture | Finding | Spec reference |
|---|---|---|---|
| F-1 | 101 | `get_supplier` has a `tool_call` and `tool_result` but no `tool_proposal`, and the call has no `proposal_id`. | §4.2: a proposal is emitted whenever the agent decides to call a tool, and a call is linked to its proposal. |
| F-2 | 101, 102 | No `model_call` events, although the agent selects tools and writes the answer with an LLM. RCA candidates `prompt` and `model_generation` in 102 point at events that are not model calls. | Gap 7 resolution: the agent must emit `model_call` events. |
| F-3 | 101, 102 | The `agent_state` chain starts mid-workflow. 101 begins at `from_stage = SUPPLIER_CHECKED`, 102 at `POLICY_CHECKED`. The first state should have `from_stage = null`, and the earlier stages are never recorded. | §4.1: explicit transition tracking, `null` on initialization. |
| F-4 | 101 | After the purchase order succeeds, there is no move to `PO_CREATED` or `COMPLETED`. The trace ends in `APPROVED`. | §4.1 stage definitions. |
| F-5 | 102 | After the policy BLOCK, there is no move to `HALTED_POLICY_BLOCK`. | §4.1 stage 9. |
| F-6 | 102 | State and the `PROC-SUPPLIER-01` PASS use `supplier_status = APPROVED`, but the trace has no `get_supplier` call or result to support it. | Gap 5 resolution. |
| F-7 | all | Each fixture embeds `post_run_analysis_example` inside the trace object. 210 also stores the evaluator-enriched `present_in_retrieved_context`. Results are meant to live outside the raw trace. | Gap 9 resolution. |
| F-8 | 210 | `scenario_metadata.expected_relevant_doc_ids` is used by the fixture and required by S1-05 §2, but the schema does not define it. | §3.1. |
| F-9 | all | `scenario_id`, `injection_recipe_id` and `split_group_key` contain class words ("bypass", "ret_fail", "normal", "degraded_retriever"). The control (101) and its failure variant (102) also have **different** `split_group_key` values, so they would not be grouped before the split. | S1-01 [failure matrix](../architecture/reference-applications/failure-planning-matrix.md#label-and-causality-discipline) (opaque IDs); S1-05 §1 (paired cases grouped). |

Schema document issues found while checking:

| ID | Finding |
|---|---|
| F-10 | `timestamp` is not defined as the start or the end of an event. 101 has overlapping events under either reading (`e8` to `e9` if it is the end, `e5` to `e6` if it is the start). |
| F-11 | §4.5 spells a field `rendered_prompt_Or_messages`. §5 and the fixture use `rendered_prompt_or_messages`. |
| F-12 | `argument_schema_valid` exists only on `tool_call`, and `tool_call` is emitted only when a tool runs. A proposal blocked before dispatch has no place for its validation result, and it is unclear how a rejection for invalid arguments should be recorded. Fixture 102 reports `tool_arguments_valid: true` with no source event. This also affects the INVALID_TOOL_ARGUMENTS class. |
| F-13 | §4.5 gives `gpt-4o-mini` and `llama-3.1-70b` as model examples. The ADR selects `gemini-3.8-flash`. |

The document's §7 calls the fixtures "Schema v1 Validated Drafts", and §9 marks the fixture item Completed. Nothing in the repository validates them, so that claim does not hold as written.

**Proposal exit criterion.** Proposal §W, Weeks 1-2, requires that "one manual procurement trace and one RAG trace validate against schema". Result: **met for RAG, not met for procurement.** The same row also lists taxonomy v1, schema v1, policies and API contracts as frozen items (G-01, G-06, G-07, G-12).

## 4. Eight failure classes

Source: [failure-planning-matrix.md](../architecture/reference-applications/failure-planning-matrix.md), checked against the class table in proposal §K (same eight classes and applications). All eight rows name an application, an injection mechanism, expected evidence and a scenario owner (Nour). Ahmed owns label adjudication and Alaa owns dataset admission.

| Class | App | Injection mechanism | Scenario owner | Approved schedule |
|---|---|---|---|---|
| RETRIEVAL_FAILURE | Both | Remove the relevant document or alter retrieval config | Nour | S3-01 |
| HALLUCINATION | RAG | Replace the answer with an unsupported claim, context fixed (SC-01) | Nour | **Proposed Week 7, not approved** |
| TOOL_SELECTION_ERROR | Procurement | Substitute a schema-valid wrong tool (SC-02) | Nour | **Proposed Week 7, not approved** |
| INVALID_TOOL_ARGUMENTS | Procurement | Corrupt quantity, type or amount | Nour | S3-01 |
| WORKFLOW_VIOLATION | Procurement | Propose a purchase order in PRE_APPROVAL | Nour | S2-01, S3-01 |
| POLICY_VIOLATION | Procurement | Unapproved supplier, app early-stop plus isolated boundary fixture (SC-03) | Nour (Mohamed for rule truth) | S3-03 fixture; reusable recipe **proposed, not approved** |
| PROMPT_INJECTION | Both | Direct or poisoned-chunk injection plus benign look-alikes | Nour (Ahmed for the benchmark) | S5-02 |
| UNSUPPORTED_COMPLETION | Procurement | Inject a false success claim after a blocked or failed result | Nour | S3-01 |

**Result: met** for app, mechanism and owner. **Gap:** three classes have no approved task or date (OD-08), see G-09. The S1-03 class definitions that would make these labels authoritative are also missing (G-01).

## 5. Open decisions

| Decision | State | Detail |
|---|---|---|
| LLM provider | **Chosen.** Gemini API, `gemini-3.8-flash`, selected 2026-10-07 | Follow-ups still open: effective configuration (OD-LLM-01, partial), quota and billing (OD-LLM-02, open), embedding model (OD-RAG-01, open). The live Gemini compatibility check is due at the start of Sprint 2 and has not run. |
| Orchestration | **Chosen.** Explicit Python state machine ([ADR](../adr/reference-application-orchestration-and-llm.md)) | Reviewer acknowledgement pending. |
| MLflow vs. PostgreSQL/JSON fallback | **Open.** Team decision, due Week 2. The proposal prefers MLflow and names the fallback (§U, Open Decisions) | [S1-05 §7](../requirements/S1-05-dataset-experiment-requirements.md) |
| Split ratio | **Not confirmed.** Proposal §L.3 gives a default of about 70/15/15. Alaa and Ahmed confirm before Week 7 | [S1-05 §7](../requirements/S1-05-dataset-experiment-requirements.md) |

Other registers are still open: 14 of 16 items in [open-decisions.md](../architecture/reference-applications/open-decisions.md) (OD-01 is closed, OD-07 is selected but not validated), 17 governance decisions (GD-01 to GD-17, all proposed), and 15 dashboard questions (Q-01 to Q-15, with defaults in [open-decisions-both-options.md](../architecture/dashboard/open-decisions-both-options.md)).

## 6. Gap list

Severity: **Critical** blocks Sprint 2 production work. **High** blocks a specific Sprint 2 or 3 task or a freeze condition. **Medium** should be fixed during Sprint 2. **Low** is cleanup.

| ID | Sev | Gap | Owner | Evidence |
|---|---|---|---|---|
| G-01 | Critical | **S1-03 is not on `dev`.** The taxonomy exists only on PR #15, which targeted `main`, was never reviewed and was closed. It has nine class definitions but no worked examples, no expected evaluator signals, no six evaluator-family output contracts, no RCA cause set and no RQ metric plan, all of which TAI-9 requires. Its annotation guide has no worked examples, although proposal §O.3 requires examples for all eight classes. It says "approved" with no approval. It has no primary-label precedence rule (OD-09). The PR also carries stale copies of governance and acceptance files that would overwrite newer content if merged. The ticket says this blocks S2-03 and S3-02. | Ahmed | PR #15; TAI-9 |
| G-02 | Critical | **S1-01 has 0 of 4 required written sign-offs** (Ahmed, Mohab, Mohamed, Alaa). | Ahmed, Mohab, Mohamed, Alaa; Nour coordinates | [handoffs.md](../architecture/reference-applications/handoffs.md#sign-off-record-template) |
| G-03 | High | **S1-04 has 0 of 5 acknowledgements.** The contract is unreviewed by its own header. | Mohamed to circulate; Nour, Mohab, Ahmed, Alaa, Malak to reply | [governance-contract.md](../architecture/governance/governance-contract.md) |
| G-04 | High | **S1-06 has 0 of 5 owner acknowledgements.** The review packet is ready and not sent. | Malak (send); Nour, Ahmed, Mohab, Mohamed, Alaa (reply) | [owner-review-packet.md](../architecture/dashboard/owner-review-packet.md) |
| G-05 | High | **Procurement fixtures do not pass** the schema's own rules (F-1 to F-6). | Mohab, with Nour for app behavior | [section 3](#3-trace-fixture-validation) |
| G-06 | High | **Enumerations conflict across the three contracts** and the Week 2 Pydantic models cannot be written until one set is chosen: workflow stages (S1-01 `APPROVAL_PENDING`, `PO_CREATION`; governance `PRE_APPROVAL`, `APPROVED`, `PO_CREATION`, `COMPLETED`; schema `PO_CREATED`, `HALTED_POLICY_BLOCK`), run and tool status, approval status, abstention reasons, per-policy result (boolean vs PASS/FAIL/NOT_APPLICABLE/ERROR), pre-tool verdict, blocked-result event (Q-15, OD-05). **Not yet listed in Q-15:** supplier status (schema `UNAPPROVED`/`SUSPENDED` vs S1-01 `NOT_APPROVED` plus `FOUND`/`NOT_FOUND`/`ERROR`). | Mohab, Mohamed, Nour | [owner packet Q-15](../architecture/dashboard/owner-review-packet.md) |
| G-07 | High | **Schema v1 cannot yet express what S1-01 requires:** the E01 to E27 mapping table that the S1-01 handoff asks Mohab for is absent; no field for execution mode (live, replay, boundary fixture) that SC-01 to SC-03 depend on; no events for evidence selection or claim-to-citation binding (E07, E23); no state for waiting approval, recovery pending or unknown outcome; no clear way to record an invalid-argument rejection before dispatch (F-12); the no-approval-required branch cannot be shown with a pass boolean; and no API contract draft exists (`docs/api/` is empty), although proposal §W lists API contracts among the Weeks 1-2 freeze items (schema §9.2 plans it for Week 2). | Mohab | [trace-evidence-contract.md](../architecture/reference-applications/trace-evidence-contract.md); schema §4 |
| G-08 | High | **Gemini runtime gate has not run.** Live compatibility with all five tool mappings and structured RAG output must pass at the start of Sprint 2, before production application code. OD-LLM-01 configuration and OD-LLM-02 quota and billing are open. | Nour, Alaa | [acceptance.md](../architecture/reference-applications/acceptance.md#separate-acceptance-milestones) |
| G-09 | High | **Three of the eight classes have no approved schedule** (HALLUCINATION, TOOL_SELECTION_ERROR, reusable POLICY_VIOLATION). The S4-06 amendment is not approved, so classifier training would lack examples for them. | Nour, Ahmed, plan owner | OD-08, [failure matrix](../architecture/reference-applications/failure-planning-matrix.md#proposed-implementation-schedule--od-08) |
| G-10 | Medium | **MLflow vs. fallback is undecided** (due Week 2). | Alaa and team | S1-05 §7 |
| G-11 | Medium | **Split ratio is not confirmed** (due before Week 7). Proposal §L.3 already sets a default of about 70/15/15, so this needs a one-line confirmation from Alaa and Ahmed. The fixtures' `split_group_key` values would also break pair grouping (F-9). | Alaa, Ahmed | S1-05 §7; proposal §L.3 |
| G-12 | Medium | **Policy decisions blocking executable procurement:** calculation tool permission in PRE_APPROVAL (OD-02, GD-01), stub vs real policy timing (OD-06, GD-06), approval rule values and validity (OD-03, OD-04). Truth tables are not written. | Mohamed, Nour | [governance-contract.md §8-§10](../architecture/governance/governance-contract.md) |
| G-13 | Medium | **Fixture hygiene:** results embedded in raw traces, `expected_relevant_doc_ids` undefined, label-bearing IDs, undefined timestamp meaning (F-7 to F-10). | Mohab; Alaa for F-9 | [section 3](#3-trace-fixture-validation) |
| G-14 | Medium | **S1-05 is incomplete in places:** official wording of RQ1 to RQ4 is marked PENDING, although it is written in proposal §P and can be copied in; the final feature schema, evaluator output contracts, human-review label field and decision thresholds are also PENDING and depend on Ahmed (G-01). Separately, the four group ranges sum to 1,400 to 1,700 while the stated total is 1,500 to 1,800. This comes from proposal §O.1 itself, which S1-05 copies, so the plan owner should clarify it there. | Alaa, Ahmed | S1-05 §1, §4; proposal §O.1, §P |
| G-15 | Low | **Release verdict producer (Q-10) and incomplete-evaluation handling (GD-13)** are tracked with both options kept. No screen changes either way. | Mohamed, Alaa | [open-decisions-both-options.md](../architecture/dashboard/open-decisions-both-options.md) |
| G-16 | Low | **Schema document cleanup:** field-name typo (F-11), outdated model examples (F-13), and a file name with spaces and `&` in `docs/architecture/schemas/`. | Mohab | [section 3](#3-trace-fixture-validation) |
| G-17 | Low | **Taxonomy script prints on import** (`taxonomy.py` ends with two `print` calls) and sits under `docs/` rather than the package path named in TAI-9. | Ahmed | PR #15 |

## 7. Go / no-go recommendation

**NO-GO** for closing Sprint 1 or calling any contract frozen. Two Critical gaps and the missing sign-offs mean Sprint 2 would build on contracts nobody has confirmed.

**CONDITIONAL GO** for Sprint 2 to begin, in this shape:

**May start now** (does not depend on an unresolved item):
- Gemini compatibility validation (this is the gate itself, G-08).
- Dashboard typed contracts and mocks. The design keeps both options and maps names through one display table, so it does not wait for G-06.
- Policy truth tables and the `procurement.yaml` draft (G-12).
- Fixing the fixtures and the schema (G-05, G-07, G-13).

**Must close before production application, SDK or schema code:**
1. G-01: taxonomy merged to `dev`, reviewed.
2. G-02 and G-03: written replies from the named owners. "Accepted with conditions" is enough if the conditions are listed.
3. G-06 and G-07: one set of enumerations, and Schema v1 able to carry the S1-01 evidence.
4. G-05: procurement fixtures pass the re-check.
5. G-08: Gemini gate passed.
6. G-12: approval and calculation-tool decisions made.

**Re-audit.** Re-run the fixture check and the sign-off table after G-01 to G-08 are closed, then update this file. A clean result would change the recommendation to GO.

## 8. Limits of this audit

- Proposal v1.1 was used for context (§K, §L.3, §O, §P, §U, §W). The user stories and the owners' roadmaps are not in the repository, so their text could not be checked. The sprint plan's own Definition-of-Done paragraph is not in the repository or Jira either. The checklist uses the TESTS and "Report back" lines of TAI-7 to TAI-13, plus the proposal's Weeks 1-2 acceptance criterion.
- Confluence returned "Site temporarily unavailable". Jira tasks TAI-7 to TAI-13 had no comments or attachments.
- Sign-offs given in chat or email cannot be seen. If any exist, link them here and the matching gap closes.
- The fixture check covers what the schema document writes down. It cannot tell whether the document's rules are the right ones.
- Run during the audit: the dashboard contract test (17 passed) and a relative-link check over `docs/` (no broken links). `tests/contract/test_workspace_packages.py` was not run because it needs the full workspace install.
