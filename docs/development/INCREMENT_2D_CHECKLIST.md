# S2-01 Procurement Increment 2D implementation checklist

**2 January 2027 · Merged in [PR #69](https://github.com/trustops-dev/trustops-ai/pull/69) at `8beebfbb967ac49e4be212a8e10678c5c07bd8b6`.** The adapter and opt-in export are implemented for synthetic `STUB_CONTRACT_TEST`. Week 3 remains open. See the [handoff](HANDOFF.md) for reproduction and prior evidence.

**Baseline.** The Procurement Increment 2D task branch started from verified `origin/dev` and Gate 0 PASS at `163056cb61897fd759c245154cc87507704ef05c`. That commit contains PR #61 and the SDK from PR #63. The owner packet consists of the implementation prompt, final E01–E27 mapping, A01–A15 specification, module inventory, backlog, and deferred requirements register. [Gate 0 SDK merge](https://github.com/trustops-dev/trustops-ai/pull/63)

| Phase | Status | Evidence or dependency |
| --- | --- | --- |
| 1 · App alignment | Independently reviewed | Active money admission, scoped OD-02 calculation binding and approval justification are implemented. M3B-F01 passed focused re-review. |
| 2 · Observations and canonical mapping | Merged | `canonical_adapter.py` maps observed activity under [D1–D3, PR #66](../architecture/schemas/schema_v1_18_2_increment_2d_amendment.md) and [Option A, PR #67](../architecture/schemas/schema_v1_18_3_unknown_outcome_amendment.md). C06 scope is limited below. |
| 3 · Historical resolution | Verified with supplied history | `recovery_projection.py` projects read-only CROSS_RUN observations. Receipt alone cannot settle a PO. No redispatch. Durable authority remains unverified. |
| 4 · Opt-in JSONL | Merged | `offline.py` and `canonical_jsonl.py` check delivered content, dispatch count, effect and supporting records before publishing one envelope to a fresh destination. |
| 5 · Scenarios and acceptance | Scoped evidence | Five direct CLI scenarios have canonical evidence. Mission 3D replayed producer controls with limited wire coverage. Joint acceptance remains open. |
| 6 · Validation and handoff | Handed over | Nour sent five new traces to Malak, Mohab and Mohamed. Approved local access and live Trace Explorer inspection remain pending. |

## Historical checkpoints

The following review tasks, validator limitations and pending decisions describe their original candidates through the initial verification notes. [Current acceptance](#current-acceptance) supersedes those statuses.

## Mission 3A · approval justification

- [x] Verify the accepted Round 3 candidate and PR #66 baseline.
- [x] Require source-backed justification at approval invocation and retain distinct typed public argument and trusted calculation snapshots.
- [x] Verify the original approval binding, single submission, no PO redispatch and unchanged business identity.
- [x] Validate the 27 new controls and existing recovery suites on the locked installation.
- [x] Receive Mission 3B independent finding M3B-F01 (CHANGES REQUIRED).
- [x] Bind creating approval and observation to immutable source justification and pass the 30 new controls plus unchanged reviewer probes.
- [x] M3B-F01 passed independent re-review on the corrected candidate.
- [x] Canonical adapter subsequently merged in PR #69.
- [ ] Record formal app-origin acceptance.

## Round 3 local review handoff

- R2-01 covers replacement keys when prior mock activity survives only in retained origin records or contradictory witnesses.
- Test both stores under both constructors and preserve receipt-only, abort and honest missingness controls.
- Keep the unchanged original fixture receipt separate from the independently approved K2 replay.
- Record an independent disposition before marking application acceptance.

## Round 2 local checks

- [x] Retain mock-session ownership through index loss and interruption.
- [x] Reject incompatible settlement, ownership and approval evidence.
- [x] Isolate typed observations and require compatible local completion support.
- [x] Rerun the extended evidence and reconcile the legacy approval-fixture discrepancy.
- [ ] Obtain an independent disposition of the exact Round 2 overlay.

## Week 3 · Remediation Round 1

- [x] Verify both archives, preserve 16 files and confirm the previous 12 files and A13 evidence.
- [x] Reproduce the original 11 divergences, correct F01–F09 and rerun all 159 workflow executions and supplemental probes with no outstanding mismatches.
- [x] Exercise both constructors, partial source loss, port replacement, conflicting witnesses, strict approval continuity, safe mock admission and prior response support.
- [x] Run the 82 targeted regressions, 620 Procurement tests, full 3,040-test suite and both distribution checks.
- [ ] Obtain independent review of the archived candidate and address any remaining findings.
- [ ] Jointly ratify D1–D3 and verify the approved SDK profile before canonical implementation or formal acceptance.

### O01 · Tool port migration

The previous policy_pairing_valid method alone fails closed at SUPPLIER_CHECKED. Implement calculation_policy returning CalculationPolicy with the actual policy ID, KB, evidence reference and calculation version. Return the exact CalculationBasis from calculate_approval_level, including the request ID, admitted amount, currency, policy and supplier version. See MockTools and test_o01_old_port_and_current_pairing. An adapter without independent recovery evidence cannot confirm a terminal effect. Tests use record_mock_resolution after a real uncertain mock dispatch. The mock dispatch binding hook carries a session for either constructor.

Model proposals accept only the existing reviewed synthetic 2C or scenario forms. Source labels grant no permission. Custom deterministic JSON admission retains its existing scope. Per-session uniqueness and evidence preservation assume a bounded sequential source. Complete loss, restart recovery and concurrency are outside scope.

## Week 3 application verification · 14 December · historical

The Windows regression run passed 538 Procurement tests and 2,958 full tests with 12 subtests. One POSIX case skipped. See the [handoff](HANDOFF.md) for tooling, delivery, owner actions and the review archive. The previous validator diagnostics below remain historical evidence. G01, OD-03, the eleven Week 3 decisions and all deferred boundaries stand.

## Shared contract decision

E03 and E11–E13 require canonical tool calls for the actual non-PO operations. The consolidated implementation specification keeps non-PO pre-tool policy checks as separate Week 4 work. Validator 1.12.0 requires an existing, unreused policy check for every `tool_call`. For E03 it also requires a search result with a full match list and retrieval lineage. The current synthetic search returns a summary. The installed SDK accepted its own control and rejected the probe with the actual mock policy summary and missing read authorization. The structured-input probe also found that current request normalization requires core input fields to have query spans. [Pinned tool call validation](https://github.com/trustops-dev/trustops-ai/blob/163056cb61897fd759c245154cc87507704ef05c/packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py#L4391) · [Pinned normalization validation](https://github.com/trustops-dev/trustops-ai/blob/163056cb61897fd759c245154cc87507704ef05c/packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py#L2344)

Mohab owns the canonical representation and validator. Mohamed owns the policy-check semantics and Nour owns the Procurement mapping and application. Resume once those owners pin how existing non-PO operations, summary-only policy results and structured normalization provenance can be represented and validated in the approved synthetic scope.

## A13 corrective follow-up

The receipt-only path now reports `RECOVERY_PENDING`, leaves settlement unverified, and keeps ownership evidence for the read-only no-redispatch guard. Linked mock recovery retains the original ALLOW, call and result. A contradictory receipt cannot overwrite a previously confirmed settlement. The four focused A13 cases include the result-ID reservation boundary and the `CREATED` and initially unknown two-run controls. App-origin observations (archived as a13-observations.json) · Focused and full test receipts (archived as checks.json)

The [joint owner decision packet](INCREMENT_2D_OWNER_DECISIONS.md) keeps all three dispositions pending. Formal A13 still needs canonical app-origin evidence with the agreed Tier 1 and strict Tier 2 checks.

## Initial partial-candidate verification · historical

The rebuilt app passed 454 Procurement tests. The unit, contract and SDK smoke suite passed 2,874 tests and 12 subtests. Both runs skipped the Windows-inapplicable POSIX device/FIFO case. Ruff, five import contracts, lock validation, both Week 2 fixtures and all 113 schema regression cases passed. A clean wheel install matched all ten Python modules to the worktree and passed all five legacy scenarios. The pinned mypy and source distribution commands also failed on the clean Gate 0 baseline with the same dependency/backend errors.

A separate A13 probe ran an original successful write, then a distinct workflow with only its mock ledger receipt. The second workflow returned `SUCCEEDED` and emitted a confirmation despite absent call/result references. The total remained one write. This failed on the initial candidate and is superseded by the A13 correction above. Formal A01–A15 validation still requires the pending producer and resolver.

## Current acceptance

- [x] Verify current `origin/dev`, Gate 0 ancestry, the governing packet, and SDK and validator identities.
- [x] Verify active money admission, exact amount preservation, and the scoped OD-02 calculation checks.
- [x] Verify receipt-only denial, linked settlement preservation and no redispatch at the A13 app boundary.
- [x] Ratify the Week 3 non-PO call, summary policy result, and structured request representation.
- [x] Verify independent typed observations, one process-local consumption and read-only historical resolution.
- [x] Compare summary and source-backed review paths in isolation across five scenarios.
- [x] Rebuild with clean pinned tools and verify mypy, wheel and source installs.
- [x] Merge SDK-bound observations and delivery mapping with scoped serialization and redaction controls.
- [x] Verify five app-origin exports under `provisional_draft` with strict cross-run references off and on in both validators.
- [x] Record independent technical review of the R1 candidate.
- [x] Record Code Owner approval of `42a1277e258da9d9f1bd405de1bda91fcdc53705`.
- [ ] Record joint application and canonical acceptance against the original matrices.
- [ ] Mohab to confirm the approved local sign-in path.
- [ ] Malak to inspect the five traces in Trace Explorer and record results.

Mission 3D recorded 29 scoped passes across C01–C30. Owners subsequently accepted C06 for `COMPLETED` synthetic `REFERENCE_ONLY` results with explicit `UNAVAILABLE_IN_STUB_CONTRACT_TEST` availability and no retrieval, citation or context linkage claims. Genuine seven-key source-backed retrieval remains unverified. A01–A15 and T1–T7 have synthetic evidence with partial wire coverage. Recovery budget exhaustion was unobserved.

M3B-F01, M3C.4C-F01 and M3C.5-F01 passed focused independent re-review on their respective corrected candidates. For M3C.4B-F01, [OC-15](../architecture/governance/evidence-consistency-and-recovery.md) records joint Option A agreement. A normal return can be `COMPLETED` with effect `UNKNOWN`, leaving `RECOVERY_PENDING` at `PO_CREATION` without confirmation or redispatch. Nour, Mohab and Mohamed still need to record or identify formal joint closure. [GD-27](../architecture/governance/governance-contract.md) separately awaits interpretation review and timeout alignment.

The remaining Week 3 and later gate records retain their own acceptance requirements. G01 is HOLD at USD 0. OD-03 is runtime-disabled. Operative governance, durable recovery and persistent witnesses, cross-process atomic claims, GD-24, Increment 2E, RAG/dashboard wiring, API authentication, live providers, and isolated platform E2E are deferred.
