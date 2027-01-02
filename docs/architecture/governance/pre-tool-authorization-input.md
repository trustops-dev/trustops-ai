# Pre-tool authorization — input and behaviour

**Status: PROPOSED by governance.** The field names and shape need Mohab's (platform) and Nour's (application) agreement. Nothing here is accepted yet.

## Call

`engine.authorize(check_input, configuration, ledger, resolver=..., approver_directory=...)` in `trustops_governance.policy.engine`. It is for `create_purchase_order` only.

`check_input` is the dictionary `engine.check` already takes (`proposal`, `stage`, `approval`, `supplier`) plus one block, `authorization`.

`resolver` implements the port `trustops_governance.ports.evidence_resolver.EvidenceResolver` (GD-24): `lookup(kind, reference)` returns every record of that kind filed under exactly that reference, unjudged, or raises `EvidenceSourceUnavailable` when the source cannot be read or a record cannot be built from it ([evidence source records §8](evidence-source-records.md)). The platform implements it; in Week 4 it is an in-memory adapter over synthetic fixtures, with no database. `approver_directory` is the directory file ([evidence source records §4](evidence-source-records.md)), loaded by the caller; it has its own acceptance record.

## What comes back

| Outcome | Meaning |
|---|---|
| An answer with `verdict` = `ALLOW` | `check_id`, `evaluated_at`, the policy results, `evidence_resolution` and the `authorization_snapshot`. The runtime still verifies currentness and consumes the dispatch claim once; the check never consumes it |
| An answer with `verdict` = `BLOCK` | Same fields. `verdict_basis` and `evidence_consistency_findings` say why |
| `InvalidCheckInput` or `ReplayConflict` raised | No verdict. Nothing may be dispatched. Any resolver failure other than `EvidenceSourceUnavailable` also gives no verdict |

**Source records (GD-24).** The supplier and approval values in `check_input` are claims. The check looks up the records the attempt names ([evidence source records §1 to §3](evidence-source-records.md)): the request (root request id and the proposal's revision), the supplier and calculation results (`trace_id` and the result ids in `supplier_record` and `calculation`), the proposal event (`trace_id` and `proposal_event_id`) and, only when governance's own recomputation says approval is required and `approval_record` is given, the approval record (`approval_request_id`) and its decision event (`approval_event_id`). The policies judge those records, never the claims; each claim is compared with its record (EC-01 to EC-04, EC-07). Governance derives the decision order, event and record agreement and approver eligibility itself. A lookup that does not find exactly one readable record blocks: the policy that needs it is `ERROR` `EVIDENCE_UNRESOLVED`, and the finding `EVIDENCE_UNRESOLVED` is raised. An approval without a decision event is judged from its registry record alone: an undecided one fails on its status, a granted one is unresolved.

**`evidence_resolution`.** For each lookup: `record_kind`, `reference`, `resolution` (`FOUND`, `MISSING`, `DUPLICATED`, `AMBIGUOUS`, `UNREADABLE`), the diagnostic code of [evidence source records §6](evidence-source-records.md), a `detail`, and the found record's `provenance` (`source_id`, `record_version`, `synthetic`). Plus `approval_diagnostic` (`APPROVER_UNREGISTERED`, `APPROVER_LEVEL_NOT_HELD`, `APPROVER_DIRECTORY_UNUSABLE` or the unresolved record's code). It is in the engine's answer only: the trace has no agreed place for it until the coordinated `evidence_resolution_provenance` field on `policy_check` (Mohab, with `ONLINE_PRE_TOOL` and S3-03).

**What an `ALLOW` does not show.** The records are synthetic, so `trusted_source_verified` is always `false` ([evidence source records §5](evidence-source-records.md)). `currentness_verified` means that the supplied record versions match each other and the resolved records; it does not prove that the revision is still the latest one (OD-12). An identifier that is given must not be blank. Quantities and decision sequences are at least 1, and amounts are plain decimal text.

**Replay.** The key is `trace_id`, `proposal_id`, `attempt_id`. The same key with the same input, configuration and approver directory returns the original answer, without looking the records up again. The same key with anything changed raises `ReplayConflict`, so the caller must resend identical input. The ledger is in memory and is lost on restart; a stored one is S3-03.

## The `authorization` block

"On the hook" says whether `check_purchase_order(request, policy, supplier, calculation, approval)` on `dev` at `d318e41` receives the value today.

| Field | On the hook | Compared with |
|---|---|---|
| `trace_id`, `proposal_id`, `attempt_id` | No (the workflow creates a proposal id but does not pass it) | Replay key |
| `validation_id` | No | Recorded |
| `proposal_event_id` | No | The recorded proposal governance looks up (GD-24); it must be the attempt and carry an honest digest (EC-07) |
| `root_request_id` | Yes (`request.request_id`) | The order's `request_id` and the claim id |
| `request_snapshot`: `request_revision`, `item_description`, `quantity`, `total_amount`, `currency`, `supplier_id` | Yes | The proposal's revision and the order's arguments (EC-04) |
| `validated_arguments`, `arguments_digest` | No (the hook gets the request, not the order's arguments) | The proposal, the request and each other |
| `checked_source_state_revision`, `resulting_dispatch_state_revision`, `checked_app_state` | No | The two revisions must differ. At stage `APPROVED` the state must be `APPROVED` |
| `operation_mode` | No | Must be `CREATE_PO` |
| `policy_id` | Yes | Must be present |
| `policy_id_resolution_status` | No | Must be `RESOLVED_FROM_POLICY_SEARCH` |
| `supplier_record`: `record_version` | Yes | The latest observed version |
| `supplier_record`: `supplier_check_result_id`, `raw_supplier_status`, `directory_version`, `latest_observed_record_version` | No | Recorded; latest version compared |
| `calculation`: `calculation_ref`, `request_revision`, `approval_required`, `approval_level` | Yes | The proposal's revision, governance's own recomputation, the approval |
| `calculation`: `calculation_result_id`, `basis` | No | `basis.amount` and `basis.amount_currency` against the proposal |
| `approval_record`: `approval_request_id`, `bound_calculation_ref`, `record_version`, `decision_record_seq` | Yes | The calculation and the latest observed values |
| `approval_record`: `approval_event_id`, `approval_id`, `approval_submission_result_id`, `latest_observed_*` | No | A granted approval needs its event and approval id |
| `approval_record`: `policy_version` | **No** | The active approval rule version (V02). Without it a granted approval blocks |
| `dispatch_claim`: `dispatch_claim_id`, `already_consumed` | No | `dclaim_<root_request_id>`; must not be consumed |

The `approval` evidence block still takes `decided`, `event_agrees_with_record` and `approver_level_satisfies_required`, but `authorize` no longer uses them: governance derives all three from the source records. The block's status and binding are compared with the approval record (EC-03).

## Questions

| For | Question |
|---|---|
| Mohab | Accept the block and its names, or amend them? Who supplies `latest_observed_*` and `already_consumed`? |
| Mohab | The approval record needs `policy_version`. Will it carry the approval rule version? |
| Mohab | The schema text says the snapshot has 19 keys; the validator requires 20 (`policy_id_resolution_status` is the extra one). Which is right? |
| Nour | Which increment after 2D can pass the values marked "No" to the gate hook? The agreed Week 3 scope of 2D excludes operative governance, and this does not change it |
| Nour | Can a request revision ever get a new `request_id`? The engine requires the order's `request_id` to equal the root request id. **Answered (Nour, 2027-01-01): no.** Revisions of the same logical request keep the root request id, and the revision is carried separately; a new root request id is used only for a genuinely new request. This is what the engine requires. Nour adds revision, replay and identity-binding regression tests in the integration increment |
| Nour | The workflow labels its checks `STUB_CONTRACT_TEST`. It needs `ONLINE_PRE_TOOL` when the real engine is the gate |

## Tests

`tests/contract/test_procurement_gate_real_engine.py` plugs the engine into the application's gate hook and plays the platform adapter: it files the application's own records as synthetic source records. The values marked "No" are placeholders there, so it proves the gate's behaviour and is not canonical runtime evidence. It also shows adapter condition (c) of GD-24: the application's calculation reports `policy-bundle-v1`, and filed as the approval rule version it blocks (`POLICY_VERSION_MISMATCH`). `tests/unit/governance_engine/test_evidence_wiring.py` runs the negative records of [evidence source records §7.2](evidence-source-records.md) through `authorize`.
