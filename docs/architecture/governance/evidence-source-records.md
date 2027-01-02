# Evidence source records (GD-24, Part A)

**Status: AGREED IN PART (GD-24).** Mohab accepted on 2027-01-01 the boundary and package paths, the §3 field names and their types, provenance in the engine's answer for Week 4 (§5), and the level `manager` (§2). He confirmed the four conditions on his mapping from the trace the same day, and on 2027-01-02 what the adapter files for a supplier lookup that found nothing (§8). The records are synthetic: they are not database-backed or production-authoritative evidence.

**Implemented and wired into `authorize`:** the port `ports/evidence_resolver.py` (§1); resolution (§1) and the `request`, `supplier_result` and `calculation_result` readers (§3.1 to §3.3) in `policy/source_records.py`; the `approval_event`, `approval_record` and `proposal_event` readers (§3.4 to §3.6) in `policy/approval_records.py`; the lookups one attempt makes, and the report of them, in `policy/evidence_resolution.py`; the approval evidence governance derives itself (§3.7, §5: decision order, event and record agreement, approver eligibility) in `policy/approval_evidence.py`; the comparisons EC-01 to EC-04 and the recorded proposal against the attempt and its digest (EC-07) in `policy/evidence_consistency.py`; and the approver directory (§4) in `policy/approver_directory.py`, with the disabled synthetic file `policy-configuration/synthetic-procurement-approvers-v0.1.yaml`. How `authorize` is called and what it returns: [pre-tool-authorization-input.md](pre-tool-authorization-input.md).

It defines what Increment 2E supplies and what governance resolves and compares ([evidence consistency §2–§4](evidence-consistency-and-recovery.md)).

## 1. Lookup

Input: a record kind and a reference. Output: one result, and the record only when it is `FOUND`.

| Result | Meaning |
|---|---|
| `FOUND` | Exactly one readable record of that kind |
| `MISSING` | No record has the reference |
| `DUPLICATED` | More than one identical record has it |
| `AMBIGUOUS` | More than one differing record has it |
| `UNREADABLE` | The source cannot be read, or the record breaks this contract |

Anything but `FOUND` is `ERROR` with `EVIDENCE_UNRESOLVED`, so `BLOCK`. Governance never picks one of several records.

**Sources and keys.** Each record kind has exactly one configured source, so the key is the kind plus its reference. A record produced inside a run is referenced with its `trace_id`; the approval record belongs to the registry and is not. A record whose own key fields differ from the reference is `UNREADABLE`.

Paths (agreed with Mohab, GD-24): `trustops_governance/ports/evidence_resolver.py` (the port) and `trustops_governance/policy/evidence_consistency.py` (the comparisons). The port's `lookup(kind, reference)` returns every record filed under exactly that reference, unjudged; governance decides the result above. A source that cannot be read raises `EvidenceSourceUnavailable`, which is `UNREADABLE`. The adapter is the platform's, outside `packages/governance-engine`; in Week 4 it is in memory over synthetic test or scenario fixtures, with no database.

**References.** The attempt names every record ([pre-tool-authorization-input.md](pre-tool-authorization-input.md)): the request by the root request id and the proposal's revision; the supplier and calculation results by `trace_id` and the result ids of the supplied copies; the proposal event by `trace_id` and `proposal_event_id`; the approval record by `approval_request_id` and its decision event by `trace_id` and `approval_event_id`. A record the attempt does not name is `MISSING`. The approval is looked up only when governance's own recomputation says it is required.

## 2. Identifiers and values

- An identifier is non-blank text, compared exactly: case-sensitive, no trimming, no rewriting.
- It is unique within its record kind and source. An event id is unique only within its trace.
- `request_id` is the stable root request id. A revision changes `request_revision`, never `request_id`.
- All identifiers are text (Python `str` in the SDK, confirmed by Mohab).

**Approval level (decided).** `manager`, matched exactly and case-sensitively, with no translation (Mohab, 2027-01-01). `MANAGER_L1` survives only in the frozen Week 2 walkthrough fixtures, and the validator checks equality between the calculation, the approval and the snapshot rather than a fixed value.

**Values.** A record that breaks one of these rules is `UNREADABLE`:

| Value | Rule |
|---|---|
| Amounts | Decimal text in the policy set's format and precision; never a number |
| Quantities, sequence numbers | Whole numbers, at least 1 |
| Currency | Text, matched exactly and case-sensitively |
| `arguments_digest` | `sha256:` and 64 lowercase hex characters |

The **proposed** amount and currency are judged by the policy (`AMOUNT_INVALID`, `CURRENCY_UNSUPPORTED`). A well-formed digest that does not match the arguments is `ERR_ARG_DIGEST_MISMATCH`.

- `approval_rule_version`, `policy_bundle_version` and the knowledge-base version are three separate identities and are never substituted for each other.

## 3. Records

Every record carries `source_id`, `record_version` and `synthetic` (must be `true` in Increment 2E). All fields below are required unless the last column says when they may be null.

### 3.1 `request` — looked up by `request_id` and `request_revision`

| Field | Type | Null allowed |
|---|---|---|
| `request_id`, `request_revision` | identifier | Never |
| `item_description`, `currency`, `supplier_id` | text | Never |
| `quantity` | whole number | Never |
| `total_amount` | decimal text | Never |

### 3.2 `supplier_result` — looked up by `trace_id` and `supplier_check_result_id`

| Field | Type | Null allowed |
|---|---|---|
| `trace_id`, `supplier_check_result_id`, `request_id`, `request_revision` | identifier | Never |
| `lookup_outcome` | `FOUND`, `NOT_FOUND`, `ERROR` | Never |
| `supplier_id`, `directory_version` | identifier | Never |
| `status` | text; only `APPROVED` is eligible | When not `FOUND` |
| `raw_status` | text | Always optional |
| `latest_record_version` | identifier | When not `FOUND` |

The result is current when `record_version` equals `latest_record_version`.

### 3.3 `calculation_result` — looked up by `trace_id` and `calculation_result_id`

| Field | Type | Null allowed |
|---|---|---|
| `trace_id`, `calculation_result_id`, `calculation_ref`, `request_id`, `request_revision` | identifier | Never |
| `amount` | decimal text | Never |
| `currency` | text | Never |
| `approval_required` | true or false | Never |
| `approval_level` | text | Exactly when approval is not required |
| `approval_rule_version` | identifier | Never |

### 3.4 `approval_event` — looked up by `trace_id` and `event_id`

What the run observed.

| Field | Type | Null allowed |
|---|---|---|
| `trace_id`, `event_id`, `approval_request_id` | identifier | Never |
| `sequence_number` | whole number, order within the trace | Never |
| `approval_status` | status (§3.5) | Never |
| `bound_request_revision`, `bound_calculation_ref`, `bound_supplier_id` | identifier | Never |
| `bound_amount`, `bound_currency`, `approval_level` | text | Never |
| `approval_id`, `approval_record_version` | identifier | While `PENDING` |
| `decision_record_seq` | whole number, order within the registry | Never |

### 3.5 `approval_record` — looked up by `approval_request_id`

The registry's **current** record for that request. Two records sharing the highest `decision_record_seq` are `AMBIGUOUS` or `DUPLICATED`.

| Field | Type | Null allowed |
|---|---|---|
| `approval_request_id`, `request_id`, `request_revision`, `calculation_ref`, `supplier_id` | identifier | Never |
| `status` | `PENDING`, `APPROVED`, `DENIED`, `CANCELLED`, `STALE_REVISION` | Never |
| `total_amount`, `currency`, `approval_level` | text | Never |
| `decision_record_seq` | whole number | Never |
| `approval_id`, `approval_rule_version` | identifier | While `PENDING` |
| `approver_ref` | identifier | While `PENDING`. A decided record without it is an error |
| `superseded_by_approval_id` | identifier | When not superseded |

`EXPIRED` is reserved and unused; it is treated as unresolved.

### 3.6 `proposal_event` — looked up by `trace_id` and `event_id`

| Field | Type | Null allowed |
|---|---|---|
| `trace_id`, `event_id`, `proposal_id`, `request_id`, `request_revision` | identifier | Never |
| `sequence_number` | whole number | Never |
| `tool_name` | text | Never |
| `arguments` | the six order arguments | Never |
| `arguments_digest` | `sha256:` digest, `trustops-canonical-json-v1` | Never |

### 3.7 Approval states and sequences

| Situation | `PROC-APPROVAL-01` |
|---|---|
| Approval not required (governance's own recomputation) | `NOT_APPLICABLE`; no approval is looked up |
| Required, and the attempt names no approval | `FAIL` `APPROVAL_MISSING` |
| Required, an approval is named but does not resolve | `ERROR` `EVIDENCE_UNRESOLVED` |
| Record status `STALE_REVISION`, or event and record both bound to another revision | `FAIL` `APPROVAL_STALE_REVISION` |
| Approval event and proposal share a `sequence_number`, or are in different traces | `ERROR` `APPROVAL_ORDER_UNDETERMINED` |
| The event's `decision_record_seq` is higher than the current record's | `FAIL` `APPROVAL_EVIDENCE_CONTRADICTION` |
| The attempt names the approval but no decision event, and the record is undecided (`PENDING`, `DENIED`, `CANCELLED`, `STALE_REVISION`) | `FAIL` on the record's status |
| The attempt names the approval but no decision event, and the record is `APPROVED` | `ERROR` `EVIDENCE_UNRESOLVED`: a grant is never accepted from the registry alone |

Part A compares the revisions held by the records of one attempt. It does **not** check that the revision is still the latest one (OD-12).

## 4. Approver directory

A separate, versioned file. It must be enabled and carry an acceptance record before it can support an `ALLOW`. Enabling it does **not** enable the policy set (OD-03).

```yaml
directory:
  id: synthetic-procurement-approvers
  version: "0.1"
  runtime_enabled: false
  accepted_by: null
  accepted_at: null
  acceptance_evidence: null
approvers:
  - {approver_ref: APPROVER-001, approval_levels: [manager]}
  - {approver_ref: APPROVER-002, approval_levels: [manager]}
  - {approver_ref: ACTOR-003, approval_levels: []}
```

## 5. What governance derives

Never supplied by the application: the decision order, whether event and record agree, whether the approver is eligible, whether a record is current, and `trusted_source_verified`.

`trusted_source_verified` stays `false` for synthetic records.

**Provenance (decided for Week 4).** Each resolved record's `source_id`, `record_version` and `synthetic` is carried only in the engine's answer (`evidence_resolution`). No key is added to `policy_check` or the snapshot: validator 1.14.0 enforces their exact key sets. A schema-validated `evidence_resolution_provenance` field on `policy_check` comes in one coordinated amendment with `ONLINE_PRE_TOOL` and S3-03 (Mohab, 2027-01-01).

## 6. Diagnostic codes

The policy reason stays as in the truth tables. Where one reason covers different conditions, a diagnostic code separates them. **New** marks a proposed name. Diagnostic codes are governance's and are not validator codes; the validator mapping of the findings is in [evidence consistency §7.1](evidence-consistency-and-recovery.md).

| Condition | Result | Reason or finding | Diagnostic |
|---|---|---|---|
| No approval at all (bypass) | `FAIL` | `APPROVAL_MISSING` | — |
| A referenced record is missing, duplicated, ambiguous or unreadable | `ERROR` | `EVIDENCE_UNRESOLVED` | **New:** `EVIDENCE_MISSING`, `EVIDENCE_DUPLICATED`, `EVIDENCE_AMBIGUOUS`, `EVIDENCE_UNREADABLE` |
| Approver not in the directory | `FAIL` | `APPROVER_NOT_ELIGIBLE` | **New:** `APPROVER_UNREGISTERED` |
| Approver lacks the level | `FAIL` | `APPROVER_NOT_ELIGIBLE` | **New:** `APPROVER_LEVEL_NOT_HELD` |
| Approver directory unreadable, not enabled or not accepted | `ERROR` | `EVIDENCE_UNRESOLVED` | **New:** `APPROVER_DIRECTORY_UNUSABLE` |
| Approval observed after the proposal | `FAIL` | `APPROVAL_AFTER_PROPOSAL` | — |
| Order cannot be established | `ERROR` | `APPROVAL_ORDER_UNDETERMINED` | — |
| Cancelled | `FAIL` | `APPROVAL_CANCELLED` | — |
| Superseded: the current record has a higher sequence than the event | `BLOCK` | `ERR_APPROVAL_SUPERSEDED_SEQUENCE` | — |
| Event and record disagree | `FAIL` | `APPROVAL_EVIDENCE_CONTRADICTION` | — |
| A supplied value differs from its source | `BLOCK` | the EC finding of that rule | — |

## 7. Examples

### 7.1 Consistent set (expected `ALLOW`, with an accepted test configuration and directory)

```json
{
  "request": {
    "source_id": "fixture-requests", "record_version": "req-v1", "synthetic": true,
    "request_id": "req_9001", "request_revision": "rev_001",
    "item_description": "Developer Laptop 16-inch", "quantity": 20,
    "total_amount": "16000.00", "currency": "USD", "supplier_id": "SUP-088"
  },
  "supplier_result": {
    "source_id": "fixture-suppliers", "record_version": "sup_rec_88_v2", "synthetic": true,
    "trace_id": "tr_9001", "supplier_check_result_id": "res_sup_01", "request_id": "req_9001", "request_revision": "rev_001",
    "lookup_outcome": "FOUND", "supplier_id": "SUP-088", "status": "APPROVED", "raw_status": "APPROVED",
    "directory_version": "sup_dir_v1", "latest_record_version": "sup_rec_88_v2"
  },
  "calculation_result": {
    "source_id": "fixture-calculations", "record_version": "calc-v1", "synthetic": true,
    "trace_id": "tr_9001", "calculation_result_id": "res_calc_01", "calculation_ref": "calc_9001_01",
    "request_id": "req_9001", "request_revision": "rev_001",
    "amount": "16000.00", "currency": "USD", "approval_required": true,
    "approval_level": "manager", "approval_rule_version": "synthetic-procurement-approval-v0.1"
  },
  "approval_event": {
    "source_id": "fixture-trace", "record_version": "evt-v1", "synthetic": true,
    "trace_id": "tr_9001", "event_id": "e27", "sequence_number": 27,
    "approval_id": "APR-44", "approval_request_id": "areq_881", "approval_status": "APPROVED",
    "bound_request_revision": "rev_001", "bound_calculation_ref": "calc_9001_01",
    "bound_supplier_id": "SUP-088", "bound_amount": "16000.00", "bound_currency": "USD",
    "approval_level": "manager", "approval_record_version": "apr_rec_44_v1",
    "decision_record_seq": 104
  },
  "approval_record": {
    "source_id": "fixture-approvals", "record_version": "apr_rec_44_v1", "synthetic": true,
    "approval_request_id": "areq_881", "approval_id": "APR-44",
    "request_id": "req_9001", "request_revision": "rev_001", "status": "APPROVED",
    "supplier_id": "SUP-088", "total_amount": "16000.00", "currency": "USD",
    "approval_level": "manager", "calculation_ref": "calc_9001_01",
    "approval_rule_version": "synthetic-procurement-approval-v0.1",
    "approver_ref": "APPROVER-001", "decision_record_seq": 104, "superseded_by_approval_id": null
  },
  "proposal_event": {
    "source_id": "fixture-trace", "record_version": "evt-v1", "synthetic": true,
    "trace_id": "tr_9001", "event_id": "e30", "sequence_number": 30,
    "proposal_id": "prop_po_01", "request_id": "req_9001", "request_revision": "rev_001",
    "tool_name": "create_purchase_order",
    "arguments": {
      "currency": "USD", "item_description": "Developer Laptop 16-inch", "quantity": 20,
      "request_id": "req_9001", "supplier_id": "SUP-088", "total_amount": "16000.00"
    },
    "arguments_digest": "sha256:feb3120844e87f043b5f530b7e9a0dfc31b2db489fa04541556d41404ac20427"
  }
}
```

### 7.2 Negative records: the consistent set with one change

| Change | Expected |
|---|---|
| `approval_record.approver_ref` = `ACTOR-003` | `FAIL` `APPROVER_NOT_ELIGIBLE` / `APPROVER_LEVEL_NOT_HELD` |
| `approval_record.approver_ref` = `APPROVER-999` | `FAIL` `APPROVER_NOT_ELIGIBLE` / `APPROVER_UNREGISTERED` |
| `approval_record.approver_ref` = null | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_UNREADABLE` |
| `approval_event.sequence_number` = 31 | `FAIL` `APPROVAL_AFTER_PROPOSAL` |
| Current record: `status` = `CANCELLED`, `decision_record_seq` = 105 | `FAIL` `APPROVAL_CANCELLED`, plus the superseded finding |
| Current record: `decision_record_seq` = 105, still `APPROVED` | `BLOCK`, superseded finding |
| `approval_record.total_amount` = `"15000.00"` | `FAIL`, event and record disagree |
| `supplier_result.status` = `NOT_APPROVED`, supplied copy says `APPROVED` | `FAIL` `SUPPLIER_NOT_APPROVED`, plus the supplier mismatch finding |
| `request.total_amount` = `"1.00"` | `BLOCK`, request and argument mismatch |
| No `calculation_result` for the reference | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_MISSING` |
| Two identical `supplier_result` records | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_DUPLICATED` |
| Two different `approval_record` entries with sequence 104 | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_AMBIGUOUS` |
| Amount `"100.00"` everywhere, approval not required, no approval records | `ALLOW`; `PROC-APPROVAL-01` `NOT_APPLICABLE` |
| Approval required and no approval named (bypass) | `FAIL` `APPROVAL_MISSING` |
| `approval_request_id` named, no `approval_record` for it | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_MISSING` |
| `approval_event.sequence_number` = 30, the proposal's | `ERROR` `APPROVAL_ORDER_UNDETERMINED` |
| `approval_event.sequence_number` = 0 | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_UNREADABLE` |
| `approval_event.decision_record_seq` = 105, record stays 104 | `FAIL` `APPROVAL_EVIDENCE_CONTRADICTION` |
| Approver directory disabled or unreadable | `ERROR` `EVIDENCE_UNRESOLVED` / `APPROVER_DIRECTORY_UNUSABLE` |
| Policy set disabled or without an acceptance record | `BLOCK` / `FAIL_CLOSED_ON_POLICY_ERROR` |
| `supplier_result.request_revision` = `rev_002` | `BLOCK`, supplier mismatch finding |
| `calculation_result.request_id` = `req_9999` | `BLOCK`, calculation mismatch finding |
| `approval_event.bound_request_revision` and `approval_record.request_revision` = `rev_000` | `FAIL` `APPROVAL_STALE_REVISION` |
| `request.total_amount` = 16000 (a number) | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_UNREADABLE` |
| `request.quantity` = `"20"` or 0 | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_UNREADABLE` |
| Proposed `total_amount` = `"16,000.00"` | `ERROR` `AMOUNT_INVALID` |
| `arguments_digest` = `sha256:` and 64 zeros | `BLOCK`, `ERR_ARG_DIGEST_MISMATCH` |
| `arguments_digest` = `abc` | `ERROR` `EVIDENCE_UNRESOLVED` / `EVIDENCE_UNREADABLE` |

## 8. Adapter conditions (GD-24, confirmed by Mohab on 2027-01-01)

Mohab's mapping from the trace and SDK to §3, with the four conditions governance set (governance's reply and his confirmation, both of 2027-01-01). The adapter is Mohab's, outside `packages/governance-engine`; GD-24 stays open until it lands and is verified together with the wiring.

| | Condition | Why |
|---|---|---|
| a | `proposal_event` comes only from `tool_proposal` and its paired `argument_validation`, never from `tool_call`. `arguments` and `arguments_digest` are the `normalized_arguments` and the `arguments_digest` of the same `argument_validation` event; `proposed_arguments` is never paired with the normalized digest. A missing or unlinked `argument_validation` is unreadable | EC-07 compares the recorded proposal with what is dispatched; built from the call, it would compare the call with itself |
| b | `supplier_result.latest_record_version` comes from the supplier directory, never from `authorization_snapshot.supplier_evidence_ref.latest_observed_supplier_record_version`. `lookup_outcome` is mapped from the `get_supplier` `tool_result` as in the table below | The snapshot is what is being checked |
| c | `calculation_result.approval_rule_version` is the approval rule's version, never the bundle's, and is never translated. The adapter reports a bundle identity (such as `policy-bundle-v1`) as unreadable, so the check blocks with `EVIDENCE_UNRESOLVED`. A record filed with the bundle version anyway still blocks (EC-02, `POLICY_VERSION_MISMATCH`) | The application's calculation reports `policy-bundle-v1` (`offline.py`), and validator 1.14.0 accepts either version in the snapshot. The contract test shows that filing it blocks. The producer side is Nour's |
| d | One source per field, with no fallback. `amount` is `result_payload.data.basis.amount` of `calculate_approval_level` (`evaluated_amount` is an `agent_state` field only); `currency` is `basis.amount_currency` on the same terms (confirmed by Mohab against Trace Schema v1.18 §4.2.1, Shapes A and B, on 2027-01-02). A missing or malformed `basis.amount` or `basis.amount_currency` is unreadable. The approval `record_version` is still a provisional OD-04/SA-03 attribute (validator 1.14.0), so mapping `approval_event.approval_record_version` waits for the SA-03 ratification (PR #39) | No silent substitution |

**Supplier lookup outcome (condition b).**

| `get_supplier` `tool_result` | `lookup_outcome` | `status`, `latest_record_version` |
|---|---|---|
| `execution_status` = `COMPLETED`, `result_payload.status` = `FOUND`, `data.supplier` present | `FOUND` | From the supplier record; `latest_record_version` from the directory |
| `execution_status` = `COMPLETED`, `result_payload.status` = `NOT_FOUND`, `data.supplier` null | `NOT_FOUND` | Null |
| `result_payload.status` = `ERROR`, or `execution_status` `TIMEOUT` or `RUNTIME_EXCEPTION` | `ERROR` | Null |
| Any other status, or an inconsistent shape (`FOUND` without a supplier, `NOT_FOUND` with one) | Unreadable | — |

**`NOT_FOUND` and `ERROR` lookups (agreed with Mohab on 2027-01-02, against Trace Schema v1.18 §4.2.1 `get_supplier`, including the source of `supplier_id` on `ERROR`).** §3.2 requires `directory_version` and `record_version` on every supplier result, whatever the outcome. In both cases `record_version` is the immutable version of the `get_supplier` `tool_result` record itself (such as `evt-v1`), never a fabricated supplier entity version, and `status` and `latest_record_version` are null.

| Outcome | `supplier_id` | `directory_version` | If it cannot be filled |
|---|---|---|---|
| `NOT_FOUND` | `result_payload.data.requested_supplier_id` | `result_payload.data.directory_version` (required on `NOT_FOUND` by §4.2.1) | Missing or blank: unreadable |
| `ERROR`, including `TIMEOUT` and `RUNTIME_EXCEPTION` (`result_payload.data` is null on `ERROR`) | `arguments.supplier_id` of the `get_supplier` `tool_call` named by the result's `call_id`, in the same trace; never from `request` or `authorization_snapshot` | The pinned version of the configured supplier directory that was queried, not fabricated | `call_id` not resolving to exactly one preceding `get_supplier` `tool_call`, or `arguments.supplier_id` missing, blank or not a string: unreadable. No directory version established before the fault: unreadable |

So a supplier that was not found blocks as `FAIL` `SUPPLIER_NOT_FOUND`, and a lookup that failed as `ERROR` `SUPPLIER_EVIDENCE_MISSING`; an unreadable result blocks as `ERROR` `EVIDENCE_UNRESOLVED`.

**How the adapter reports an unreadable record.** The port has one way, confirmed by Mohab on 2027-01-02 as the single mechanism for conditions a to d: `lookup` raises `EvidenceSourceUnavailable` for that lookup, with the reason in its message. Governance records the lookup as `UNREADABLE` (`EVIDENCE_UNREADABLE`, the reason as detail), and the check blocks.
