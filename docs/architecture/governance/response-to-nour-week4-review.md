# Governance response to the review of PR #38 and of the consolidated status

| | |
|---|---|
| **Status** | Governance's answers to Nour's two messages of 2026-12-05 (the activation-guard finding on PR #38, and the review of the consolidated status). It records what governance changed, what it proposes and what it still needs from another owner. It is not another owner's acceptance, not a policy release, not OD-14 and not runtime validation |
| **Author** | Mohamed Elnaggar, `packages/governance-engine` |
| **Date** | 2026-12-05 |
| **Reads** | `dev` at `7514918`; PR #38 head `4eeeb59ae71ba926a86ac91817fbc2d9448a1cc1`; Mohab's schema package as merged by PR #32 (PR head `4a8fa68`) |
| **Reconciled** | 2026-12-30, with `dev` at `b074531`: §2 and §2.1 updated because the five check-level findings were made mandatory before PR #38 merged (`GD-37` item 7), and the baseline the proposal would start renamed B5 because B4 is `GD-39` (PR #71). The rest of the response is as written on 2026-12-05 |
| **What was run** | For §1, the governance test suite and the CI checks (see the PR). For §3 and §4, nothing: documents and source were read, not executed. The validator and the regression suite were **not** run by governance |

Status words: **ACCEPT**, **AMEND**, **PROPOSED** (governance's proposal, not yet agreed by the owner it names) and **OPEN** (waiting on a named owner or a later gate).

---

## 1. The activation guard and the state of the stack

**The finding was right.** Before the correction, the public check read only the policy set's id and version. A set with `runtime_enabled: false` returned `ALLOW` with `check_mode = ONLINE_PRE_TOOL` when every input passed, and so did a set that was enabled but had no acceptance record. The loader already refused such a set, but the check never called it. The test that used the draft file expected `ALLOW`, so it hid the fault.

**The correction** (PR #38, commit `4eeeb59`):

- The check allows only against an **active** policy set: readable, `runtime_enabled` true, and `accepted_by`, `accepted_at` and `acceptance_evidence` all recorded. The engine reads this from the configuration, never from the caller.
- A set that is not active blocks on the AG-05 path with `FAIL_CLOSED_ON_POLICY_ERROR`. Every policy result is still recorded, the bundle version is still reported when it can be read, and a failed policy still outranks the problem (`MANDATORY_POLICY_FAILED`). A missing switch reads as off, and a switch that is not a real boolean makes the set unreadable.
- Spec: AG-05 is widened and the combined row CB-12 is added ([policy-truth-tables.md](policy-truth-tables.md)). The matrices gain CB-12.a to CB-12.d and the samples gain SAMPLE-08. `GD-37` item 6 records it. Baseline B3 was not merged, so it is amended in place and the README names both the earlier and the amended hashes.
- The draft policy file is unchanged. It still has `runtime_enabled: false` and null acceptance fields, so the check now blocks it.

**Two points the correction does not cover.** `evaluate_policy` returns one policy result and `aggregate` combines results and findings that its caller supplies. Neither reads the activation state, and neither authorizes an action. Only `check` does. The engine's docstring says so. If the platform route ever calls `aggregate` directly, the route owns that decision.

**The stack, read on 2026-12-05.** #28, #30, #34, #35, #36 and #37 are merged into `dev`. #38 is open on `dev` (head `4eeeb59`). #39 is open on #38 and waits for it. `dev` has moved on from `6c06d00` to `7514918`.

---

## 2. The four implementation choices

| # | Choice | Nour's disposition | Governance action |
|---|---|---|---|
| 1 | A missing per-policy `version` makes the configuration invalid | **ACCEPT** | Recorded in `GD-37` |
| 2 | An unrecognised supplier lookup is `ERROR` / `EVIDENCE_UNRESOLVED` | **ACCEPT** | Recorded in `GD-37` (row SU-09) |
| 3 | An unreadable policy set fails closed under AG-05 with `BLOCK` and a null bundle version | **ACCEPT** | Recorded in `GD-37`; §1 extends it to a set that is readable but not active |
| 4 | Check-level findings are optional inputs | **AMEND**: an omitted input must not establish that an integration check completed | The mandatory part is done (`GD-37` item 7, merged in PR #38); the rest is proposed below (`GD-38`, **PROPOSED**) |

These are scoped design dispositions. Policy-release acceptance stays pending.

### 2.1 What the adapter checks and how completion is established (`GD-38`, PROPOSED)

When this response was written, the check took five findings about itself, and an input that left them out raised none. That is the behavior Nour amended. Governance agrees that "left out" must never mean "done and clean". Before PR #38 merged, each of the five findings was made mandatory: one that is left out blocks on the AG-07 path (`GD-37` item 7). What the proposal below adds is an explicit completion state for each check, its report in the response and row AG-14.

| Check | Spec row | What the adapter compares | Finding the engine consumes |
|---|---|---|---|
| Policy-set version | AG-05 | The version the application reports against the active version | `policy_set_version_matches` |
| Context consistency | AG-06 | Proposal, request snapshot, supplier snapshot and approval evidence agree on revision, amount, currency and supplier (EC-01, EC-03, EC-04) | `context_consistent` |
| Request well-formed | AG-07 | The request has every mandatory field | `request_well_formed` |
| Evidence consistency | AG-10, AG-11 | The EC findings of [evidence-consistency-and-recovery.md](evidence-consistency-and-recovery.md) | `evidence_consistency_findings` |
| Evidence resolved | AG-12 | Every referenced record is found, unambiguous and not duplicated (EC-09) | `evidence_unresolved` |

**Proposal.**

1. Each of the five carries an explicit completion state: `PERFORMED`, `NOT_PERFORMED` or `UNAVAILABLE`. `PERFORMED` is the adapter's statement that it resolved and compared the records. If a record could not be loaded or the comparison raised an error, the state is `UNAVAILABLE`.
2. A check that is absent from the input, or the whole block absent, is `NOT_PERFORMED`. There is no default that means "clean".
3. The check allows only when all five are `PERFORMED` and none raised a finding. Any other state blocks with `FAIL_CLOSED_ON_POLICY_ERROR`, records every policy result, and a failed policy still outranks it. A value that is not one of the three states is a malformed input: no verdict, nothing dispatched (the existing rule).
4. The response reports the completion state of each check, so the stored trace shows what was established.
5. In isolated fixtures, the test builders write the completion states out in full, as they already write out the five findings. The engine has no fixture mode, because a switch that tells the engine to skip the checks would be the same kind of hole as the one in §1.

**New spec rows proposed:** AG-14 (a mandatory adapter check is not performed or unavailable, so `BLOCK` / `FAIL_CLOSED_ON_POLICY_ERROR`) and a combined case for it. AG-08 stays as it is: no response at all is no verdict and no dispatch.

**For Mohab.** (a) Is each of the five comparisons done in the adapter, and on which stored records? (b) Can the adapter state `PERFORMED` only after the comparison ran, and `UNAVAILABLE` when a record or the store cannot be read? (c) Where in the stored `policy_check` event do the five completion states go? The schema field is his to name.

**Status.** PROPOSED. Governance changes no code for it until Nour and Mohab agree. If they do, it becomes baseline B5 with its own hashes. B4 is `GD-39` (the stale reasons of truth-table rows CT-03, CT-04 and CT-06, merged in PR #71).

---

## 3. Policy versions and identities

Nour's instruction is followed: `synthetic-procurement-approval-v0.1` is the policy identity declared by the draft file for `PROC-APPROVAL-01`. Three identities stay separate:

| Identity | Where it is declared | Value in the draft file |
|---|---|---|
| Policy-rule identity | `policies.<id>.version` | `synthetic-procurement-approval-v0.1`, `synthetic-procurement-tool-stage-v0.1`, `synthetic-procurement-supplier-v0.1` |
| Bundle identity | `policy_set.id` and `policy_set.version`, reported as `policy_bundle_version` | `synthetic-procurement-policy-set-v0.1` |
| Corpus-release identity | Nour's pairing record (see [response-to-policy-bundle-pairing.md](response-to-policy-bundle-pairing.md)) | not set by the draft file |

`rule_apr_v0.2` appears in Mohab's regression suite (`scripts/schema_validation/run_s1_01_regression_suite.py`) and in `updated_schemas_v18.md` (level 3 of the version lineage). Governance does not know what it represents and states no equivalence. **For Mohab:** what is `rule_apr_v0.2`, and which rule revision does it name? Any pairing with `synthetic-procurement-approval-v0.1` needs evidence at exact revisions, not a name match.

---

## 4. OD-04 / SA-03 and the RC-07 release

### 4.1 The reference moved, so the verification is repeated

The ratification in [response-to-sa03-design.md](response-to-sa03-design.md) §5 was made at `e2dcf62`. PR #32 was merged later, and the validator changed after that commit (`abd551f`: a PostgreSQL claim-consumption fix and typing and lint work; the validator's hash is now `fef2e999…`, it was `b2dd0ee5…`). Governance therefore read the approval checks again in the merged file `scripts/schema_validation/validate_s1_01_schema_v1_11.py` (an identical copy is in `packages/instrumentation-sdk/src/trustops_sdk/`) on `dev` at `7514918`.

| Item | Found in the merged validator |
|---|---|
| A1 | Still present: after `APPROVED`, anything but `CANCELLED` is refused (`ERR_SA03_ACTION_APPROVAL_BINDING_INVALID`) |
| A2 | Still present for a record that has an earlier record in the trace |
| A3 | Still present: a non-null `superseded_by_approval_id` is refused; the SQL constraint `chk_approval_event_superseded_by_null` is in `migrations/001_core.sql` |
| A4 | The five stale-reason codes exist (`STALE_REASON_CODES_ENUM`); the check applies only when the field is present (F3) |
| A5 | Still present: the approval event must precede the proposal by `sequence_number` (`ERR_APPROVAL_ORDER_INVALID`) |
| Status enum | Five values; `EXPIRED` is not in it |
| Outcome value | `AUTHORIZED_DISPATCH_RESOLVED_NO_SIDE_EFFECT` is in the enum in the validator and the SDK |

This was a read of the approval sections, not a line-by-line comparison of the whole change and not an execution. Governance's ratification is therefore stated against `dev` at `7514918` as well as `e2dcf62`.

### 4.2 F1 to F3: exact paths and cases

All three are still present on `dev` at `7514918`.

**F1: leftover `EXPIRED`.** `docs/architecture/schemas/updated_schemas_v18.md` line 459 still lists `EXPIRED` as an allowed approval status, which contradicts line 476 (`GD-35`). `week_2.md` line 77 (`SA-05`) still records the six-value enum as "settled". Neither is the validator, which is correct. The fix is wording: mark both as superseded by `GD-35`. Closing case: no document names `EXPIRED` as an allowed value except as history.

**F2: a first record with a non-null `supersedes_approval_id`.** Path: `validate_s1_01_schema_v1_11.py`, the approval check around line 2118. The chain check runs inside `if prior_same_req:`, so it does nothing when no earlier record exists in the trace.

| Case | Input | Today | Proposed handling |
|---|---|---|---|
| F2-P1 | First record of the request, `decision_record_seq` 1, `supersedes_approval_id` null | accepted | accepted |
| F2-N1 | First record of the request, `decision_record_seq` 1, `supersedes_approval_id` non-null | accepted | refused: `ERR_SA03_ACTION_APPROVAL_BINDING_INVALID` |
| F2-N2 | A record with `decision_record_seq` above 1 whose named predecessor is not in the trace (unresolved predecessor) | accepted without the chain check | refused unless the predecessor is resolvable from the registry; the trace-only validator cannot resolve it, so it reports the chain as unverified |

On the governance side an approval whose order cannot be established already reaches the engine as `UNORDERABLE`, which is AP-16 `ERROR` / `APPROVAL_ORDER_UNDETERMINED`. The engine needs no change for F2.

**F3: an omitted stale reason.** Paths: the approval-evidence reference check (`if "stale_reason_code" in app_ref`, around line 2536) and the consumption record check (`if "stale_reason_code" in dcc`, around line 2757). Both validate the code only when the field is present.

| Case | Input | Today | Proposed handling |
|---|---|---|---|
| F3-P1 | Current at check (`is_current_at_check` true), code null or absent | accepted | accepted |
| F3-P2 | Not current, code in the five-value enum | accepted | accepted |
| F3-N1 | Not current, code **absent** | accepted | refused: `ERR_STALE_REASON_CODE_INVALID` |
| F3-N2 | Not current, code present but not in the enum | refused | refused |
| F3-N3 | The same two cases on the dispatch-claim consumption record (`currentness_verified_at_consumption`) | N1 accepted, N2 refused | same as above |

**Why governance treats F2 and F3 as non-blocking:** the governance engine does not read these validator paths, and its own approval rules (the AP rows of the truth tables) are tested separately. They matter for the integrity of the stored trace, not for the verdict. This is governance's view, and Nour decides whether it holds for the joint sign-off.

### 4.3 RC-07 release: proposed wording and what it accepts

**Status wording (proposed by Ahmed and confirmed by governance on 2026-12-05; Nour and Ahmed have not signed off):** `GOVERNANCE SIDE CLEARED — REMAINING JOINT / ENGINEERING SIGN-OFF PENDING`.

**Proposed release wording (PROPOSED, for Nour and Ahmed).**

> The approval-record extensions `record_version`, `decision_record_seq`, `supersedes_approval_id` and the derived, never-stored `superseded_by_approval_id`, with the supersession and ordering rules A1 to A5 as enforced by the `provisional_draft` validator profile at `dev` `7514918`, are accepted as the approval-record contract for procurement traces.

**What the release accepts:** those four fields, the five rules, and the `provisional_draft` profile for procurement traces.

**What it does not accept:** the `base_only` S1-03 base evidence (which excludes the four fields), any policy release or OD-14, runtime activation, any claim that F1 to F3 are closed, and any evaluator or classification decision. Ahmed's part is limited to the evaluator's use of these fields as inputs.

---

## 5. Rows that need Nour's disposition (OD-02, OD-06, OD-16)

Nour asked for the exact rows and the plan revision. The rows are below. **The plan revision is not recorded in the governance files**, so governance cannot name it; please state which plan revision the dispositions are to be recorded against.

| Row | Governance's proposed row | Where the exact wording is | Related decisions |
|---|---|---|---|
| **OD-02** | `calculate_approval_level` is allowed in `PRE_APPROVAL` as a read-only tool, one attempt, no automatic retry, and the application permits it only in fine state `SUPPLIER_CHECKED` with the supplier and policy prerequisites met. It is not on the allowlist in `APPROVED`, `PO_CREATION` or `COMPLETED`. It extends the proposal's three-tool list | [response-to-owner-packet-0.14.md](response-to-owner-packet-0.14.md) §3.3 | `GD-01`; truth-table rows TS-01, TS-02, CB-09 |
| **OD-06** | Real-policy deliverable at S2-04: the three policies as pure functions implementing the accepted truth tables, an in-process pre-tool check with `ONLINE_PRE_TOOL`, fail-closed behavior, the truth-table unit tests, and one integration test in which the approval bypass is blocked by the real engine. The stub stops qualifying for enforcement acceptance once that service is merged and callable. No calendar date | [response-to-owner-packet-9e6affa.md](response-to-owner-packet-9e6affa.md) §5 | `GD-06` |
| **OD-16** | A RAG trace has no pre-tool check and no `policy_check` event. Its post-run policy evidence is the `policy_conformance` result `NOT_APPLICABLE` with a null score, reason `POLICY_NOT_APPLICABLE_TO_APPLICATION`, basis `application_type = rag`. It is never proof of compliance | [response-to-owner-packet-9e6affa.md](response-to-owner-packet-9e6affa.md) §5 | `GD-17`, DC-15 |

OD-02's prerequisite "accepted policy configuration active" is exactly what the activation guard in §1 now enforces. Policy freeze and OD-14 remain separately pending.

---

## 6. Appendix B of the user stories (v2.2)

Governance has never had the original file. The references in the repository are these:

- The user stories and acceptance criteria **v2.2**, story **US-27** and **Appendix B** (B.2 is the Manage and View table for seven roles and seven dashboards).
- Malak's dashboard documents transcribe it: [roles-and-access.md](../dashboard/roles-and-access.md), checked against the stories by `tests/contract/test_dashboard_information_architecture.py::test_access_table_matches_appendix_b_of_the_user_stories`.
- The governance contract cites it as `[X]` at `GD-18` and `GD-19`.

The repository does not record who supplied the file. Malak made the transcription and is the likely holder of the source. Governance will not treat the transcription as the authoritative seven-role map until the original is located.

---

## 7. Evidence going forward

- Local results are on Python 3.12.15. Hosted-check evidence is added to each PR as it becomes eligible for `dev`. The seven hosted checks on #38 at `4eeeb59` have passed.
- The engine bypass test will name the exact application revision and the exact governance revision it exercises.

## 8. What this response does not claim

- It does not claim the adapter-check proposal (§2.1) is agreed. It is PROPOSED.
- It does not claim joint ratification of OD-04 / SA-03, the release of the RC-07 item, policy-release acceptance, OD-14 or the policy freeze.
- It does not claim that the validator or the regression suite were run. §4 is a read.
- It does not name a plan revision or the supplier of Appendix B.
