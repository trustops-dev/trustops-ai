# Team-lead plan decisions — six decision groups

**Prepared 2026-11-09 by Nour; authority corrected 2026-11-14. Status refreshed 2026-11-29: TEAM LEAD IDENTIFIED; PUBLICATION EVIDENCE UPDATED; SIX FINAL ROW-LEVEL PLAN DECISIONS STILL PENDING IN THIS REGISTER.** This packet routes the plan-impacting portions of OD-02, OD-06, OD-08, OD-16, GD-26/OD-09 and Malak's proposed UI schedule. Specialist dispositions remain separate from Nour's team-level plan decisions; the attached HTML proposal is not an approved plan.

## 1. Authority finding

| Source inspected | What it establishes | What it does not establish |
|---|---|---|
| TrustOps proposal v1.1, exact file SHA-256 `8477f21210c1ba142c7a85a59ccc1fb38eb7d991da1b012f8443812538c3f36c` | Six named subsystem owners and their workstream RACI; cover says “Prepared for: Prof. Dr. Noha Yehia.” | No RACI row or approval delegation for amendments to the 16-week sprint plan. “Prepared for” does not confer schedule-change authority. |
| Original sprint plan HTML, SHA-256 `6bbfc2eeeeedb473ad7052c0973feda04ea7cab1b5892456057320a5bf154bd1` | Sprint tasks, owners, dependencies and gates. | No named final plan approver or change-control signature. |
| UI plan snapshots dated 2026-11-07, SHA-256 `cca78edca35d450b743412a0985936a70478307ebe9426fdfc7b73ae216fbefb` and `5af1d891132436a39b566337fb753aaff0c97975c5f8c50544ba38536b4586dc` | Proposed Sprint 3–6 UI amendments and owner claims. | No signed approval. These historical snapshots describe uncommitted work and 134 tests. Later publication and test-count evidence is recorded in the 29 November refresh below. |
| Current owner decisions/governance draft | Explicitly require a “plan owner” for OD-02/06/08/16 and the GD-26 extension. | No personal name or delegated authority. |

**Current finding:** The source audit above establishes only what those documents say. Nour directly confirmed on 2026-11-14 that he is the development team lead and there is no separate plan approver in the team's process. Nour owns decisions on amendments to the team's internal 16-week working plan. The proposal's academic recipient is not an additional approval gate. This role confirmation identifies the decision owner; it does **not** record acceptance of any of the six proposed changes or establish academic/institutional approval. Record each later decision against an exact plan revision.

**Alaa follow-up recorded 2026-11-16:** Her messages again describe the original “unnamed plan approver” gap. The team-lead authority finding immediately above already resolves that identification question for the internal plan; it does not satisfy the separate OD-08 capacity/schedule or GD-26 row-level decisions. See [the scoped follow-up](reviews/alaa-four-followups-2026-11-16.md).

| Authority field | Current value |
|---|---|
| Team plan decision owner | **Nour El-Rouby, development team lead** |
| Authority basis and scope | Nour's direct role/process confirmation; team's internal working-plan changes only |
| Confirmation date / reference | 2026-11-14; user confirmation in this review conversation |
| Decision evidence | Nour's dated, explicit ACCEPT/AMEND/DECLINE for each decision ID, tied to exact plan revision and affected task IDs |

### Decision ownership

Nour obtains scoped technical input from the owners named below, then records his own plan decisions. No request to identify or contact a separate approver is needed for this internal plan. Ownership does not resolve technical questions or substitute for reviewers' scoped evidence.

## 2. Review-ready plan questions

| Decision | Technical/proposal owner review first | Exact plan-level proposal to ACCEPT / AMEND / DECLINE | Plan approval evidence required |
|---|---|---|---|
| **OD-02 / GD-01** | Mohamed: governance permission and stage allowlist; Mohab: canonical tool/check representation; Nour: state fit. Mohamed's scoped email accepts the narrower read-only `calculate_approval_level` row, but does not approve a change to the proposal's tool listing. | Permit the read-only calculation in `PRE_APPROVAL` only from `SUPPLIER_CHECKED` with policy/supplier prerequisites; keep PO dispatch restricted. Confirm the corresponding scope/list/allowlist amendment without adding purchasing write authority. | Exact approved wording and affected plan/proposal row; no-prerequisite-skipping test; recorded reviewer dispositions and plan-authority acceptance. |
| **OD-06 / GD-06** | Mohamed: real-policy deliverable and stub limits; Mohab: interface/deployment; Nour: application enforcement fit. | S2-01 uses a labelled `STUB_CONTRACT_TEST`; S2-04 delivers the agreed minimum real in-process policy functions/service; Sprint 3 handles persistence and seeded end-to-end integration. State precisely when the stub ceases to qualify, preserving the Week-4 gate. | Accepted S2-01/S2-04/S3-03 task text, tests, dependencies and capacity; named plan decision. Mohamed's prior AMEND is input, not approval. |
| **OD-08** | Ahmed conditionally accepts technical sequence against `9e6affa`; Alaa accepts grouping/split-freeze principle; Mohamed: SC-03 real-policy fixture; Mohab: schema/provenance; Nour: recipes, capacity and plan decision. See [Ahmed review](reviews/ahmed-9e6affa-evaluator-response.md). | Add SC-01 HALLUCINATION and SC-02 TOOL_SELECTION_ERROR replay recipes, plus reusable SC-03 supplier POLICY_VIOLATION control, in Week 7 via explicit S4-06 scope/dependency amendment; integrate evidence/classifier/RCA as supported in Week 8. Preserve S2 vertical slice, S3-01 four-case gate, S3-03 supplier handoff and S5 benchmark scope. | Approved S4-06 scope, work-item dependency split, capacity, dates and S3-03 fixture identity; dataset/split impact review and named plan decision. See [scenario schedule](failure-planning-matrix.md#proposed-implementation-schedule--od-08). |
| **OD-16 / GD-17** | Mohamed: governance applicability (scoped ACCEPT reported); Nour: RAG app fit; Mohab: canonical `NOT_APPLICABLE`; Ahmed/Alaa: consumer mapping. | Confirm that Procurement pre-tool policies do not run for RAG and RAG displays `NOT_APPLICABLE`, distinct from `PASS` and `ERROR`. No purchasing tool or new RAG policy is added. | Exact scope clarification, representative RAG evidence/consumer mapping and named plan acceptance if it changes the approved plan. Governance acceptance alone does not ratify scope. |
| **GD-26 / OD-09** | Ahmed accepts evaluator-side DEC-1 interpretation and outcome distinctions; Mohamed supplies governance position. Jointly reconcile higher-tier workflow/policy precedence, EC-11, Mohab canonical event/storage and Alaa dataset/gate mapping before Nour decides the plan. [Ahmed review](reviews/ahmed-9e6affa-evaluator-response.md). | Decide whether the proposed DEC-1/GD-26 extension changes the approved gate scope and task dependencies. Retain independent labels and never infer a realized effect from a policy `FAIL` alone; no numeric threshold is proposed. | First receive a versioned rule/mapping with paired cases and affected card(s); then record an explicit plan-authority disposition on the scope extension and dataset/gate timing. Until then, this item is **NOT READY FOR FINAL APPROVAL**. |
| **Malak UI schedule amendment** | Malak: published UI branch and fixture evidence; exact proposed plan revision and capacity review; Mohab/Mohamed/Nour/Ahmed/Alaa: affected backend, governance, app, evaluation and dataset interfaces. | Review the attached proposal for 12 new Track F tasks (S3-08–10, S4-09–12, S5-08–11, S6-08) and 12 amended existing cards. The proposal changes task count 58→70, subtasks 295→355 and Malak's count 16→28, while claiming unchanged Week-4/12/16 gates and Sprint 1–2. Evaluate capacity, overlapping screens, backend dependencies, ideal-person-day estimates and whether unsized work should remain unsized. | Approved/revised task list, owners, dependency DAG, effort convention, capacity and gate impact; Malak's published branch and validation evidence (recorded below), fixture inventory and an explicit plan decision against the exact proposed HTML revision. The historical 134-test and 11-fixture figures have no reproduced revision and cannot be used as the current baseline. UI fixture verification is not schedule approval. See [Malak review](reviews/malak-479cab0-ui-response.md). |

## 3. Routing sequence and response register

1. **Nour:** maintain the exact original/current/proposed plan revisions and the six row-level proposals. His team-lead authority for internal plan decisions is recorded above.
2. **Technical owners:** return their scoped ACCEPT/AMEND/DECLINE responses and evidence for each row above. Mohab/Mohamed/ Ahmed/Alaa/Malak do not approve another owner's plan scope by answering only their specialist question.
3. **Nour as team lead:** record a separate row-level ACCEPT/AMEND/DECLINE on OD-02, OD-06, OD-08, OD-16, GD-26 and the UI task amendments when the required evidence is available; identify affected task IDs, dates, dependencies, capacity/effort convention, accepted/rejected portions and the authoritative revised plan file/hash. A partial response leaves other rows open.
4. **Nour as document owner:** update only accepted task references and decision status; record dissent/amendments, regenerate manifest and rerun affected offline checks. No new sprint task or release gate is in force merely because it is drafted here.

### Team-lead row-level decision prompt

For each row, Nour records ACCEPT, AMEND with exact replacement wording, or DECLINE; affected task IDs, dependencies, weeks, capacity and gate impact; the evidence reviewed; the resulting authoritative plan file/revision and date. GD-26 requires Ahmed/Mohamed/Alaa's versioned outcome mapping first. The UI implementation is now published with hosted validation. The UI schedule amendment still requires the exact proposed plan revision, task sizing and dependency/capacity review before Nour's disposition. A response to one row does not decide the others.

| Item | Specialist response | Nour's plan decision | Plan revision / evidence | Current disposition |
|---|---|---|---|---|
| OD-02 | Mohamed narrower row ACCEPT reported; Mohab/interface pending | Pending | None | OPEN — TECHNICAL REVIEW AND TEAM-LEAD DECISION |
| OD-06 | Mohamed AMEND reported; interface/capacity pending | Pending | None | OPEN — TECHNICAL REVIEW AND TEAM-LEAD DECISION |
| OD-08 | Alaa grouping principle ACCEPT; Ahmed conditional technical sequencing ACCEPT against `9e6affa`; Mohamed/Mohab fixture and capacity pending | Pending | None | OPEN — TECHNICAL REVIEW AND TEAM-LEAD DECISION |
| OD-16 | Mohamed governance-local ACCEPT reported; canonical/consumer fit pending | Pending | None | OPEN — TECHNICAL REVIEW AND TEAM-LEAD DECISION |
| GD-26 / OD-09 | Ahmed evaluator-side DEC-1 interpretation ACCEPT; Mohamed governance position supplied; workflow/policy precedence, EC-11, Mohab evidence and Alaa gate mapping pending | Pending | None | OPEN — TECHNICAL MAPPING THEN TEAM-LEAD DECISION |
| Malak UI amendment | Published UI PR #1 at `e91cc317a76c97e7637c4530a85fe3f703cc73e4`; hosted validation passed; 254 tests across 9 files reported and consistent with the accepted v8 local result | Pending | Proposed plan only; see current evidence below | OPEN — EXACT PLAN REVISION, CAPACITY REVIEW AND TEAM-LEAD DECISION |

**Decision record shape:** `decision_owner=Nour El-Rouby`, `role=development team lead`, `authority_reference=user confirmation 2026-11-14`, `decision_id`, `ACCEPT|AMEND|DECLINE`, `exact_plan_file_sha256`, `affected_task_ids`, `accepted_wording_or_replacement`, `capacity_and_gate_impact`, `decision_date`, `evidence_link`. Leave absent decisions explicitly pending; no inferred consent from role ownership or specialist replies.

## 4. Team-lead decision draft — 2026-11-14

The [six-row decision draft](team-lead-plan-decision-draft.md) gives Nour concrete recommended dispositions and replacement plan wording: narrow OD-02; reconcile the S2-01/S2-04 real-policy gate for OD-06; add scoped Week-7/8 recipe work under OD-08; treat OD-16 as a no-new-task clarification; hold GD-26's gate extension until the joint outcome mapping; and hold Malak's 12-task schedule package until a committed, sized and reconciled revision exists. **These are recommendations, not Nour's recorded decisions.** The response register above remains pending, and the original HTML plan remains the baseline until Nour decides and records an exact revised plan.

## 5. Current evidence refresh · 29 November 2026

### Publication and validation

- Nour's [owner packet PR #27](https://github.com/trustops-dev/trustops-ai/pull/27) merged at `129588a0c3140284199446a72ac542e8bf03e203`, from head `0e0e276fcd556c26f28b1494c4f25ace3abe8099`.
- Nour's [application PR #29](https://github.com/trustops-dev/trustops-ai/pull/29) merged at `1ac3da85336b1a48bc1ac6e642bd8792f22e22ac`, from head `c92823cb3ceb6f41c6e2d1d6b0a79cc763ee18b9`. Offline application completion and historical fixture results are recorded in [the Week 2 closeout](week2-application-closeout.md).
- Malak's [UI PR #1](https://github.com/malaksayed22/UI_trial1/pull/1) is open and ready for review, based on UI repository `main` at `791265ac4cae12d7676b09b7355af7ab752306a6`. Its head is `e91cc317a76c97e7637c4530a85fe3f703cc73e4`, directly following accepted v8 `83a8a706dbac756f1bf7c200b2c3f69cb4e556a1`. The new commit adds only `.github/workflows/ui-validation.yml`.
- The [UI validation run](https://github.com/malaksayed22/UI_trial1/actions/runs/46249986617) succeeded at that head. Dependency installation, tests, TypeScript and ESLint steps passed. Malak reports 254 tests in 9 files; Nour previously reproduced that count locally at the unchanged v8 application revision. This refresh verifies the hosted step conclusions without extracting its test-count log or rerunning the UI suite.

### Historical counts and remaining UI dependencies

Malak's correspondence distinguishes 63 tests at UI base `791265a`, 137 on an earlier uncommitted working tree, 173 at `575676e`, 185 at `557f82a`, 209 at `9905e5a`, 231 at `76f81ff`, 239 at `f41d9a0`, 248 at `042b358`, and 254 at `83a8a70`. The published CI addition at `e91cc31` preserves the v8 application/test files. The 134-test and 11-fixture figures in the historical plan attachments remain unreproduced and are retired from current status reporting. Malak reports 13 traces: 10 with stored detail and 3 summary-only. These are owner-reported inventory figures, not a new fixture audit in this refresh.

Supplier canonical field mapping, provisional cancelled-approval linking and Malak's S1-07 closeout remain open. The UI repository base `791265a` and Nour's owner-packet commit `479cab0` identify separate repositories. UI implementation acceptance and its passing workflow do not determine the proposed 12-task schedule amendment.

### Decision status

The refresh reconciles evidence and publication. No new ACCEPT, AMEND or DECLINE for the six final plan rows is inferred from the instruction to update these records. OD-02, OD-06, OD-08, OD-16, GD-26/OD-09 and the UI schedule remain pending in this register until Nour records the exact disposition and its applicable plan revision. Historical specialist replies and provisional recommendations remain attributable to their original revisions. Current supplier/approval mappings, the joint outcome mapping and the proposed UI plan must be reviewed in their own scopes before any corresponding final decision.
