# Pre-tool authorization — input and behaviour

**Status: PROPOSED by governance.** The field names and shape need Mohab's (platform) and Nour's (application) agreement. Nothing here is accepted yet.

## Call

`engine.authorize(check_input, configuration, ledger)` in `trustops_governance.policy.engine`. It is for `create_purchase_order` only.

`check_input` is the dictionary `engine.check` already takes (`proposal`, `stage`, `approval`, `supplier`) plus one block, `authorization`.

## What comes back

| Outcome | Meaning |
|---|---|
| An answer with `verdict` = `ALLOW` | `check_id`, `evaluated_at`, the policy results and the `authorization_snapshot`. The runtime still verifies currentness and consumes the dispatch claim once; the check never consumes it |
| An answer with `verdict` = `BLOCK` | Same fields. `verdict_basis` and `evidence_consistency_findings` say why |
| `InvalidCheckInput` or `ReplayConflict` raised | No verdict. Nothing may be dispatched |

**What an `ALLOW` does not show.** The check compares the values the caller supplies and reads no source record. `trusted_source_verified` is therefore always `false`, and `currentness_verified` means only that the supplied record versions match. An identifier that is given must not be blank. Quantities and decision sequences are at least 1, and amounts are plain decimal text.

**Replay.** The key is `trace_id`, `proposal_id`, `attempt_id`. The same key with the same input and configuration returns the original answer. The same key with anything changed raises `ReplayConflict`, so the caller must resend identical input. The ledger is in memory and is lost on restart; a stored one is S3-03.

## The `authorization` block

"On the hook" says whether `check_purchase_order(request, policy, supplier, calculation, approval)` on `dev` at `d318e41` receives the value today.

| Field | On the hook | Compared with |
|---|---|---|
| `trace_id`, `proposal_id`, `attempt_id` | No (the workflow creates a proposal id but does not pass it) | Replay key |
| `validation_id` | No | Recorded |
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

The `approval` evidence block also needs `decided`, `event_agrees_with_record` and `approver_level_satisfies_required`. None of the three is on the hook today.

## Questions

| For | Question |
|---|---|
| Mohab | Accept the block and its names, or amend them? Who supplies `latest_observed_*` and `already_consumed`? |
| Mohab | The approval record needs `policy_version`. Will it carry the approval rule version? |
| Mohab | The schema text says the snapshot has 19 keys; the validator requires 20 (`policy_id_resolution_status` is the extra one). Which is right? |
| Nour | Which increment after 2D can pass the values marked "No" to the gate hook? The agreed Week 3 scope of 2D excludes operative governance, and this does not change it |
| Nour | Can a request revision ever get a new `request_id`? The engine requires the order's `request_id` to equal the root request id |
| Nour | The workflow labels its checks `STUB_CONTRACT_TEST`. It needs `ONLINE_PRE_TOOL` when the real engine is the gate |

## Tests

`tests/contract/test_procurement_gate_real_engine.py` plugs the engine into the application's gate hook. The values marked "No" are placeholders there, so it proves the gate's behaviour and is not canonical runtime evidence.
