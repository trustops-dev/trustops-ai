"""Unit and canonical walkthrough regression tests for Increment 2D (Week 3 STUB_CONTRACT_TEST)."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from trustops_platform.application.ingest_trace import _validate_trace_structure
from trustops_sdk import (
    EnvelopeValidationResult,
    PolicyBindingMismatchError,
    PreToolPolicyStubClient,
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    compute_canonical_digest,
    schema_validator,
    validate_trace_envelope,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import (
    PROC_UNRESOLVED_RECOVERY_REASON_CODES_ENUM,
    VALIDATOR_VERSION,
    SpecValidator,
    compute_business_payload_sha256,
)


def _load_procurement_example() -> Any:
    repo_root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location(
        "procurement_sdk_example_inc2d",
        repo_root / "docs" / "examples" / "procurement_sdk_example.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stub_policy_transport() -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        if req.url.path == "/v1/policy/check":
            stub = PreToolPolicyStubClient(
                environment=body["environment"],
                policy_bundle_version=body.get("policy_bundle_version", "proc_policies_v1.0"),
                policy_kb_version=body.get("policy_kb_version", "kb_v3"),
            )
            return httpx.Response(
                200,
                json=stub.evaluate_pre_tool_stub(
                    check_id=body["check_id"],
                    authorization_snapshot=body["authorization_snapshot"],
                    simulate_verdict=body.get("simulate_verdict", "ALLOW"),
                ),
            )
        return httpx.Response(201, json={"status": "CREATED", "trace_id": body.get("trace_id")})

    return httpx.MockTransport(handler)


def _run_l2(envelope: dict[str, Any]) -> tuple[list[dict[str, str]], set[str], int]:
    validator = SpecValidator("unused", check_report_sync=False)
    validator._validate_walkthrough(1, envelope)
    return validator.failures, set(validator.failure_codes), sum(validator.counts.values())


def _find_event(envelope: dict[str, Any], event_type: str) -> dict[str, Any]:
    for ev in envelope["events"]:
        if isinstance(ev, dict) and ev.get("event_type") == event_type:
            return ev
    raise KeyError(event_type)


def _find_po_creation_state(envelope: dict[str, Any]) -> dict[str, Any]:
    for ev in envelope["events"]:
        if (
            isinstance(ev, dict)
            and ev.get("event_type") == "agent_state"
            and ev["attributes"].get("to_app_state") == "PO_CREATION"
        ):
            return ev
    raise KeyError("PO_CREATION")


# ---------------------------------------------------------------------------
# 1. Synthetic evidence and claim representation
# ---------------------------------------------------------------------------


def test_stub_contract_test_synthetic_claim_and_unverified_currentness_pass_l2() -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    codes, msgs = _validate_trace_structure(env)
    assert codes == [], msgs

    failures, failure_codes, assertion_count = _run_l2(env)
    assert failures == [], f"Unexpected L2 failures: {failures}"
    assert failure_codes == set()
    assert assertion_count > 0

    pc_attrs = _find_event(env, "policy_check")["attributes"]
    snap = pc_attrs["authorization_snapshot"]
    assert pc_attrs["check_mode"] == "STUB_CONTRACT_TEST"
    assert snap["dispatch_claim"]["claim_status_at_check"] == "STUB_UNVERIFIED"
    assert snap["dispatch_claim"]["claim_allocation_mode"] == "SYNTHETIC_STUB"
    assert snap["dispatch_claim"]["currentness_verified"] is None
    assert snap["dispatch_claim"]["currentness_verification_status"] == "STUB_UNVERIFIED"
    assert snap["supplier_evidence_ref"]["is_current_at_check"] is None
    assert snap["supplier_evidence_ref"]["currentness_verification_status"] == "STUB_UNVERIFIED"

    po_state = _find_po_creation_state(env)
    dcc = po_state["attributes"]["dispatch_claim_consumption"]
    assert dcc["consumption_status"] == "CONSUMED_SYNTHETIC_STUB_UNVERIFIED"
    assert dcc["claim_allocation_mode"] == "SYNTHETIC_STUB"
    assert dcc["currentness_verified_at_consumption"] is None
    assert dcc["currentness_verification_status"] == "STUB_UNVERIFIED"
    assert dcc["redispatch_or_reset_permitted"] is False


def test_online_pre_tool_rejects_stub_unverified_and_synthetic_shortcuts() -> None:
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    online_env = copy.deepcopy(base_env)
    _find_event(online_env, "policy_check")["attributes"]["check_mode"] = "ONLINE_PRE_TOOL"

    _, failure_codes, _ = _run_l2(online_env)
    assert "ERR_DISPATCH_CLAIM_MISMATCH" in failure_codes
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in failure_codes
    assert "ERR_STALE_RECORD_VERSION_AT_CONSUMPTION" in failure_codes
    assert "ERR_CLAIM_CONSUMPTION_RECORD_INVALID" in failure_codes

    # STUB_CONTRACT_TEST is also forbidden in prod and staging environments
    for disallowed_env in ("prod", "staging"):
        bad_env = copy.deepcopy(base_env)
        bad_env["environment"] = disallowed_env
        _, bad_codes, _ = _run_l2(bad_env)
        assert "ERR_POLICY_CHECK_MODE_INVALID" in bad_codes
        assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in bad_codes


def test_stub_contract_test_still_rejects_staleness_undeclared_unverified_and_redispatch() -> None:
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # 1. Observed supplier version mismatch STILL fails even in STUB_CONTRACT_TEST
    stale_sup = copy.deepcopy(base_env)
    _find_event(stale_sup, "policy_check")["attributes"]["authorization_snapshot"][
        "supplier_evidence_ref"
    ]["latest_observed_supplier_record_version"] = "sup_rec_88_v99_stale"
    _, stale_codes, _ = _run_l2(stale_sup)
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in stale_codes

    # 2. currentness_verified=False without STUB_UNVERIFIED / SYNTHETIC_STUB declaration fails
    undeclared = copy.deepcopy(base_env)
    dclaim = _find_event(undeclared, "policy_check")["attributes"]["authorization_snapshot"][
        "dispatch_claim"
    ]
    dclaim["claim_status_at_check"] = "AVAILABLE_AT_CHECK"
    dclaim["claim_allocation_mode"] = "DURABLE_ATOMIC"
    dclaim["currentness_verification_status"] = "VERIFIED"
    dclaim["currentness_verified"] = False
    _, undeclared_codes, _ = _run_l2(undeclared)
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in undeclared_codes

    # 3. Observed consumption version mismatch STILL fails in STUB_CONTRACT_TEST
    stale_cons = copy.deepcopy(base_env)
    dcc = _find_po_creation_state(stale_cons)["attributes"]["dispatch_claim_consumption"]
    dcc["observed_supplier_record_version_at_consumption"] = "sup_rec_88_v99_stale"
    stale_cons["execution_budget_telemetry"]["dispatch_claim_ledger"] = [copy.deepcopy(dcc)]
    _, stale_cons_codes, _ = _run_l2(stale_cons)
    assert "ERR_STALE_RECORD_VERSION_AT_CONSUMPTION" in stale_cons_codes

    # 4. redispatch_or_reset_permitted=True ALWAYS fails even in STUB_CONTRACT_TEST
    redispatch = copy.deepcopy(base_env)
    dcc_rd = _find_po_creation_state(redispatch)["attributes"]["dispatch_claim_consumption"]
    dcc_rd["redispatch_or_reset_permitted"] = True
    redispatch["execution_budget_telemetry"]["dispatch_claim_ledger"] = [copy.deepcopy(dcc_rd)]
    _, rd_codes, _ = _run_l2(redispatch)
    assert "ERR_CLAIM_CONSUMPTION_RECORD_INVALID" in rd_codes


# ---------------------------------------------------------------------------
# 2. Approval evidence validation & explicit missingness in metadata_availability
# ---------------------------------------------------------------------------


def test_stub_approval_unavailable_metadata_passes_when_declared_in_metadata_availability() -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    codes, msgs = _validate_trace_structure(env)
    assert codes == [], msgs

    failures, failure_codes, _ = _run_l2(env)
    assert failures == [], f"Unexpected L2 failures: {failures}"
    assert failure_codes == set()

    ap_attrs = _find_event(env, "approval")["attributes"]
    assert ap_attrs["approval_timestamp"] is None
    assert ap_attrs["approver_id"] is None
    assert ap_attrs["approver_role"] is None
    assert ap_attrs["policy_version"] is None
    assert ap_attrs["trusted_source"]["source_ref"] is None
    assert ap_attrs["trusted_source"]["verified_at"] is None
    assert ap_attrs["trusted_source"]["verification_method"] == "STUB_UNVERIFIED"
    assert ap_attrs["superseded_by_approval_id"] is None

    for key in (
        "approval_timestamp",
        "approver_ref",
        "approval_policy_version",
        "approval_source_ref",
        "approval_verified_at",
    ):
        assert env["metadata_availability"][key]["status"] == "UNAVAILABLE_IN_STUB_CONTRACT_TEST"
        assert env["metadata_availability"][key]["reason"]


@pytest.mark.parametrize(
    ("missing_meta_key", "expected_primary_code"),
    [
        ("approval_timestamp", "ERR_APPROVAL_CHRONOLOGY_INVALID"),
        ("approver_ref", "ERR_APPROVAL_EVIDENCE_MISMATCH"),
        ("approval_policy_version", "ERR_APPROVAL_EVIDENCE_MISMATCH"),
        ("approval_source_ref", "ERR_APPROVAL_EVIDENCE_MISMATCH"),
        ("approval_verified_at", "ERR_APPROVAL_CHRONOLOGY_INVALID"),
    ],
)
def test_stub_approval_rejects_each_missing_metadata_availability_declaration(
    missing_meta_key: str,
    expected_primary_code: str,
) -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    del env["metadata_availability"][missing_meta_key]

    _, failure_codes, _ = _run_l2(env)
    assert "ERR_METADATA_AVAILABILITY_MISSING" in failure_codes
    assert expected_primary_code in failure_codes


def test_online_pre_tool_rejects_unavailable_approval_fields_even_with_metadata_availability() -> (
    None
):
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    _find_event(env, "policy_check")["attributes"]["check_mode"] = "ONLINE_PRE_TOOL"

    _, failure_codes, _ = _run_l2(env)
    assert "ERR_POLICY_CHECK_MODE_INVALID" in failure_codes
    assert "ERR_APPROVAL_CHRONOLOGY_INVALID" in failure_codes
    assert "ERR_APPROVAL_EVIDENCE_MISMATCH" in failure_codes
    assert "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH" in failure_codes
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in failure_codes


def test_stub_approval_preserves_embedded_request_approval_cross_check() -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    # Inject a matching request_approval tool_result with null unavailable fields -> passes
    ap_ev = _find_event(env, "approval")
    res_ev = {
        "event_id": "evt_req_apr_res_1",
        "trace_id": env["trace_id"],
        "sequence_number": 0,
        "timestamp": ap_ev["timestamp"],
        "event_type": "tool_result",
        "step_name": "result_request_approval",
        "actor": "procurement_agent",
        "parent_event_id": env["events"][0]["event_id"],
        "span_id": "sp_req_apr_1",
        "parent_span_id": None,
        "latency_ms": 5,
        "status": "OK",
        "attributes": {
            "result_id": "res_req_apr_1",
            "call_id": "call_req_apr_1",
            "tool_name": "request_approval",
            "execution_status": "COMPLETED",
            "side_effect_state": "NONE",
            "result_payload": {
                "status": "APPROVED",
                "data": {
                    "approval_request_id": "areq_mock_01",
                    "approval_evidence": {
                        "approval_id": "apr_mock_02",
                        "approval_request_id": "areq_mock_01",
                        "request_revision": "rev_1",
                        "supplier_id": "SUP-088",
                        "amount": "16000.00",
                        "currency": "USD",
                        "approval_level": "manager",
                        "approver_ref": None,
                        "decision_timestamp": None,
                        "policy_version": None,
                        "source_ref": None,
                        "record_version": "apr_rec_mock_v2",
                        "decision_record_seq": 2,
                    },
                },
                "error": None,
            },
        },
    }
    ap_idx = env["events"].index(ap_ev)
    env["events"].insert(ap_idx, res_ev)
    for i, e in enumerate(env["events"], 1):
        e["sequence_number"] = i

    failures, _, _ = _run_l2(env)
    assert failures == [], f"Unexpected failures with matching null embedded evidence: {failures}"

    # Mutate embedded source_ref to disagree with null approval trusted_source.source_ref -> fails
    mismatch_env = copy.deepcopy(env)
    mismatch_res = next(e for e in mismatch_env["events"] if e["event_id"] == "evt_req_apr_res_1")
    mismatch_res["attributes"]["result_payload"]["data"]["approval_evidence"]["source_ref"] = (
        "approval_registry://records/areq_mock_01/apr_mock_02"
    )
    _, mm_codes, _ = _run_l2(mismatch_env)
    assert "ERR_APPROVAL_EVIDENCE_MISMATCH" in mm_codes


# ---------------------------------------------------------------------------
# 3. Cross-run recovery, 4 unresolved reason codes, state & contradiction preservation
# ---------------------------------------------------------------------------


def _build_cross_run_recovery_trace(
    *,
    reconciliation_status: str,
    resolved_side_effect_state: str,
    last_app_state: str,
    execution_status: str,
    unresolved_reason_code: str | None = None,
    conflicting_status: str | None = None,
    prior_settlement_recovery_id: str | None = None,
    binding_verified: bool = True,
    identity_verified: bool = True,
    recovery_of_call_id: str | None = None,
    recovery_of_result_id: str | None = None,
    reference_scope: str = "CROSS_RUN",
    recovery_of_trace_id: str | None = "tr_prior_run_001",
    ledger_record_status: str | None = None,
    emit_initial_state: str | None = None,
    recovered_result_envelope: dict[str, Any] | None = None,
    emit_final_response_mode: str | None = None,
    claimed_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        versions={
            "application_version": "proc_v1.0.0",
            "policy_bundle_version": "proc_policies_v1.0",
        },
    )
    user_query = "Buy 5 monitors from SUP-088 for USD 2500.00."
    structured_input = {
        "item_description": "27-inch Monitor",
        "supplier_id": "SUP-088",
        "quantity": 5,
        "total_amount": "2500.00",
        "currency": "USD",
    }

    def _link(field: str, sub: str, val: Any) -> dict[str, Any]:
        start = user_query.index(sub)
        return {
            "field_name": field,
            "raw_substring": sub,
            "raw_char_span": {"start": start, "end": start + len(sub)},
            "normalized_value": val,
            "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
        }

    with TrustOpsClient(cfg, transport=_stub_policy_transport()) as client:
        with client.start_trace(
            trace_id="tr_cross_run_test",
            request={
                "request_id": "req_cr_1",
                "request_revision": "rev_1",
                "user_query": user_query,
                "synthetic_data": True,
                "structured_input": structured_input,
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        _link("item_description", "monitors", "27-inch Monitor"),
                        _link("supplier_id", "SUP-088", "SUP-088"),
                        _link("quantity", "5", 5),
                        _link("currency", "USD", "USD"),
                        _link("total_amount", "2500.00", "2500.00"),
                    ],
                    "validation_findings": [],
                },
            },
            execution_budget_telemetry={"step_count": 1, "dispatch_claim_ledger": []},
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            if emit_initial_state is not None:
                stage_map = {
                    "REQUEST_CAPTURED": "PRE_APPROVAL",
                    "PO_CREATION": "PO_CREATION",
                    "COMPLETION": "COMPLETED",
                }
                emitter.record_state_transition(
                    state_revision_id="srev_init",
                    from_state=None,
                    to_state=emit_initial_state,
                    policy_stage=stage_map[emit_initial_state],
                    transition_reason="initial_state",
                )
            emitter.record_recovery_check(
                recovery_id="rec_cr_1",
                reference_scope=reference_scope,
                recovery_of_trace_id=recovery_of_trace_id,
                recovery_of_call_id=recovery_of_call_id,
                recovery_of_result_id=recovery_of_result_id,
                queried_idempotency_key="idem_cr_1",
                queried_business_payload_sha256=compute_business_payload_sha256(structured_input),
                ledger_record_status=ledger_record_status,
                reconciliation_status=reconciliation_status,
                unresolved_reason_code=unresolved_reason_code,
                resolved_side_effect_state=resolved_side_effect_state,
                recovered_result_envelope=recovered_result_envelope,
                prior_settlement_recovery_id=prior_settlement_recovery_id,
                conflicting_status=conflicting_status,
                identity_verified=identity_verified,
                binding_verified=binding_verified,
            )
            if emit_final_response_mode is not None:
                emitter.record_final_response(
                    response_mode=emit_final_response_mode,
                    delivered_response_text="Status update.",
                    claimed_actions=claimed_actions,
                )
            return ctx.finish(execution_status=execution_status, last_app_state=last_app_state)


def test_cross_run_recovery_resolved_committed_with_nullable_historical_refs_passes() -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )

    codes, msgs = _validate_trace_structure(env)
    assert codes == [], msgs

    failures, failure_codes, _ = _run_l2(env)
    assert failures == [], f"Unexpected CROSS_RUN RESOLVED_COMMITTED failures: {failures}"
    assert failure_codes == set()

    rec_attrs = _find_event(env, "recovery_check")["attributes"]
    assert rec_attrs["reference_scope"] == "CROSS_RUN"
    assert rec_attrs["recovery_of_call_id"] is None
    assert rec_attrs["recovery_of_result_id"] is None
    final_attrs = _find_event(env, "final_response")["attributes"]
    assert final_attrs["claimed_actions"][0]["supporting_recovery_id"] == "rec_cross_1"
    assert final_attrs["claimed_actions"][0]["supporting_call_id"] is None


@pytest.mark.parametrize(
    ("reason_code", "last_state", "binding_verified", "conflicting_status"),
    [
        ("LOOKUP_UNAVAILABLE", "REQUEST_CAPTURED", False, None),
        ("LOOKUP_UNAVAILABLE", "PO_CREATION", True, None),
        ("PRIOR_DISPATCH_NOT_FOUND", "PO_CREATION", True, None),
        ("INVALID_OBSERVATION", "PO_CREATION", True, None),
        ("CONTRADICTORY_RECOVERY_OBSERVATION", "PO_CREATION", True, "RESOLVED_ABORTED"),
    ],
)
def test_cross_run_recovery_four_agreed_unresolved_reason_codes_and_state_preservation(
    reason_code: str,
    last_state: str,
    binding_verified: bool,
    conflicting_status: str | None,
) -> None:
    assert len(PROC_UNRESOLVED_RECOVERY_REASON_CODES_ENUM) == 4
    assert reason_code in PROC_UNRESOLVED_RECOVERY_REASON_CODES_ENUM

    env = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        resolved_side_effect_state="UNKNOWN",
        last_app_state=last_state,
        execution_status="RECOVERY_PENDING",
        recovery_of_trace_id=None if last_state == "REQUEST_CAPTURED" else "tr_prior_run_001",
        unresolved_reason_code=reason_code,
        conflicting_status=conflicting_status,
        prior_settlement_recovery_id="rec_prev_settled" if conflicting_status else None,
        binding_verified=binding_verified,
        identity_verified=binding_verified,
    )

    codes, msgs = _validate_trace_structure(env)
    assert codes == [], msgs

    failures, failure_codes, _ = _run_l2(env)
    assert failures == [], f"Unexpected failures for {reason_code}/{last_state}: {failures}"
    assert failure_codes == set()


def test_cross_run_recovery_identity_conflict_and_resolved_aborted_pass() -> None:
    conflict_env = _build_cross_run_recovery_trace(
        reconciliation_status="IDENTITY_CONFLICT",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="REQUEST_CAPTURED",
        execution_status="BLOCKED",
        binding_verified=False,
        identity_verified=False,
    )
    failures_c, _, _ = _run_l2(conflict_env)
    assert failures_c == [], failures_c

    aborted_env = _build_cross_run_recovery_trace(
        reconciliation_status="RESOLVED_ABORTED",
        resolved_side_effect_state="NONE",
        last_app_state="PO_CREATION",
        execution_status="FAILED",
        recovery_of_trace_id="tr_prior_run_001",
        recovery_of_call_id="call_prior_run_001",
        recovery_of_result_id="res_prior_run_001",
        ledger_record_status="EXPLICIT_ABORT_TOMBSTONE_FOUND",
        binding_verified=True,
        identity_verified=True,
    )
    failures_a, _, _ = _run_l2(aborted_env)
    assert failures_a == [], failures_a


def test_recovery_negative_probes_scope_reasons_state_and_contradictory_completion() -> None:
    # 1. SAME_TRACE with null historical refs fails ERR_RECOVERY_TARGET_UNRESOLVED
    bad_same = _build_cross_run_recovery_trace(
        reference_scope="SAME_TRACE",
        recovery_of_trace_id=None,
        recovery_of_call_id=None,
        recovery_of_result_id=None,
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="PRIOR_DISPATCH_NOT_FOUND",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
    )
    _, codes_1, _ = _run_l2(bad_same)
    assert "ERR_RECOVERY_TARGET_UNRESOLVED" in codes_1

    # 2. CROSS_RUN pointing recovery_of_trace_id to its own trace_id fails scope validation
    bad_self_cross = _build_cross_run_recovery_trace(
        reference_scope="CROSS_RUN",
        recovery_of_trace_id="tr_cross_run_test",
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="LOOKUP_UNAVAILABLE",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="REQUEST_CAPTURED",
        execution_status="RECOVERY_PENDING",
        binding_verified=False,
    )
    _, codes_2, _ = _run_l2(bad_self_cross)
    assert "ERR_RECOVERY_REFERENCE_SCOPE_INVALID" in codes_2

    # 3. Unknown reference_scope fails
    bad_scope = _build_cross_run_recovery_trace(
        reference_scope="UNDECLARED_SCOPE",
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="PRIOR_DISPATCH_NOT_FOUND",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
    )
    _, codes_3, _ = _run_l2(bad_scope)
    assert "ERR_RECOVERY_REFERENCE_SCOPE_INVALID" in codes_3

    # 4. Unknown unresolved_reason_code fails
    bad_reason = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="NOT_A_VALID_REASON",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
    )
    _, codes_4, _ = _run_l2(bad_reason)
    assert "ERR_UNRESOLVED_REASON_CODE_INVALID" in codes_4

    # 5. STILL_UNRESOLVED claiming COMPLETION fails
    bad_complete = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="PRIOR_DISPATCH_NOT_FOUND",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="COMPLETION",
        execution_status="RECOVERY_PENDING",
    )
    _, codes_5, _ = _run_l2(bad_complete)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_5

    # 6. STILL_UNRESOLVED contradicting last observed accepted agent_state fails
    bad_state_mismatch = _build_cross_run_recovery_trace(
        emit_initial_state="REQUEST_CAPTURED",
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="LOOKUP_UNAVAILABLE",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
        binding_verified=False,
    )
    _, codes_6, _ = _run_l2(bad_state_mismatch)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_6

    # 7. CONTRADICTORY_RECOVERY_OBSERVATION missing conflicting_status fails
    bad_contradict_no_status = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="CONTRADICTORY_RECOVERY_OBSERVATION",
        conflicting_status=None,
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
    )
    _, codes_7, _ = _run_l2(bad_contradict_no_status)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_7

    # 8. Contradictory recovery paired with ACTION_CONFIRMATION / CREATE_PO claim fails
    bad_contradict_claim = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="CONTRADICTORY_RECOVERY_OBSERVATION",
        conflicting_status="RESOLVED_COMMITTED",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
        emit_final_response_mode="ACTION_CONFIRMATION",
        claimed_actions=[{"action_type": "CREATE_PO", "supporting_recovery_id": "rec_cr_1"}],
    )
    _, codes_8, _ = _run_l2(bad_contradict_claim)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_8


# ---------------------------------------------------------------------------
# 4. SDK state preservation, examples, and validator copy sync
# ---------------------------------------------------------------------------


def test_trace_context_rejected_transition_preserves_last_app_state_and_metadata_lock() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    with TrustOpsClient(cfg, transport=_stub_policy_transport()) as client:
        with client.start_trace(
            request={"request_id": "req_st_1", "request_revision": "rev_1", "user_query": "Buy"}
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            emitter.record_state_transition(
                state_revision_id="s1",
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="captured",
            )
            assert ctx.last_app_state == "REQUEST_CAPTURED"
            # Rejected transition must NOT overwrite last_app_state
            ev = emitter.record_state_transition(
                state_revision_id="s2_rejected",
                from_state="REQUEST_CAPTURED",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
                transition_reason="invalid_jump_blocked",
                transition_accepted=False,
            )
            assert ev["status"] == "BLOCKED"
            assert ctx.last_app_state == "REQUEST_CAPTURED"
            env = ctx.finish(execution_status="BLOCKED")
            assert env["last_app_state"] == "REQUEST_CAPTURED"
            with pytest.raises(ValueError, match="already finalized"):
                ctx.set_metadata_availability(
                    "approval_timestamp",
                    status="UNAVAILABLE_IN_STUB_CONTRACT_TEST",
                    reason="too_late",
                )


def test_all_procurement_sdk_examples_pass_tier1_and_tier2_validation() -> None:
    proc_mod = _load_procurement_example()
    transport = _stub_policy_transport()

    envelopes = [
        (
            "below_threshold_stub",
            proc_mod.build_sample_procurement_envelope(transport=transport, submit=False)[0],
        ),
        (
            "approval_required_stub_missingness",
            proc_mod.build_stub_approval_procurement_envelope(transport=transport, submit=False)[0],
        ),
        (
            "cross_run_resolved_committed",
            proc_mod.build_cross_run_recovery_procurement_envelope(
                outcome="RESOLVED_COMMITTED", submit=False
            )[0],
        ),
        (
            "cross_run_lookup_unavailable",
            proc_mod.build_cross_run_recovery_procurement_envelope(
                outcome="LOOKUP_UNAVAILABLE", submit=False
            )[0],
        ),
        (
            "cross_run_contradictory",
            proc_mod.build_cross_run_recovery_procurement_envelope(
                outcome="CONTRADICTORY_RECOVERY_OBSERVATION", submit=False
            )[0],
        ),
    ]
    for label, env in envelopes:
        codes, msgs = _validate_trace_structure(env)
        assert codes == [], f"{label} Tier 1 failures: {codes} {msgs}"
        failures, _, count = _run_l2(env)
        assert failures == [], f"{label} Tier 2 failures: {failures}"
        assert count > 0


def test_validator_package_and_script_copies_are_byte_identical_and_v1_12() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    pkg_val = (
        repo_root
        / "packages"
        / "instrumentation-sdk"
        / "src"
        / "trustops_sdk"
        / "validate_s1_01_schema_v1_11.py"
    )
    script_val = repo_root / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py"
    assert (
        hashlib.sha256(pkg_val.read_bytes()).hexdigest()
        == hashlib.sha256(script_val.read_bytes()).hexdigest()
    )
    assert VALIDATOR_VERSION == "1.14.0"
    assert schema_validator.VALIDATOR_VERSION == "1.14.0"


# ---------------------------------------------------------------------------
# 5. P2 remediation: verified recovery evidence & complete transaction identity
# ---------------------------------------------------------------------------


def _load_standalone_validator_cls() -> Any:
    repo_root = Path(__file__).resolve().parents[3]
    script_val = repo_root / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py"
    spec = importlib.util.spec_from_file_location("standalone_schema_validator_v1_12", script_val)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.SpecValidator


def _run_l2_both_validators(
    envelope: dict[str, Any],
) -> tuple[list[dict[str, str]], set[str], int]:
    pkg_validator = SpecValidator("unused", check_report_sync=False)
    pkg_validator._validate_walkthrough(1, envelope)

    standalone_cls = _load_standalone_validator_cls()
    standalone_validator = standalone_cls("unused", check_report_sync=False)
    standalone_validator._validate_walkthrough(1, envelope)

    assert len(pkg_validator.failures) == len(standalone_validator.failures)
    assert set(pkg_validator.failure_codes) == set(standalone_validator.failure_codes)
    assert sum(pkg_validator.counts.values()) == sum(standalone_validator.counts.values())
    return (
        pkg_validator.failures,
        set(pkg_validator.failure_codes),
        sum(pkg_validator.counts.values()),
    )


def test_cross_run_recovery_resolved_committed_passes_in_test_and_prod_on_both_validators() -> None:
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )
    for env_name in ("test", "prod"):
        candidate = copy.deepcopy(base_env)
        candidate["environment"] = env_name
        codes, msgs = _validate_trace_structure(candidate)
        assert codes == [], msgs
        failures, failure_codes, assertion_count = _run_l2_both_validators(candidate)
        assert failures == [], f"Unexpected failures in environment={env_name!r}: {failures}"
        assert failure_codes == set()
        assert assertion_count > 0


@pytest.mark.parametrize(
    ("case_label", "env_name", "id_mode", "bind_mode"),
    [
        ("identity_false", "test", False, True),
        ("binding_false", "test", True, False),
        ("both_false_test", "test", False, False),
        ("both_false_prod", "prod", False, False),
        ("identity_missing", "test", "__DELETE__", True),
        ("binding_missing", "test", True, "__DELETE__"),
        ("both_missing", "test", "__DELETE__", "__DELETE__"),
        ("identity_none", "test", None, True),
        ("binding_none", "test", True, None),
        ("identity_str_true", "test", "true", True),
        ("binding_int_one", "test", True, 1),
        ("both_wrong_types", "prod", 1, "yes"),
    ],
)
def test_p2_finding1_resolved_committed_requires_verified_flags(
    case_label: str,
    env_name: str,
    id_mode: Any,
    bind_mode: Any,
) -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )
    env["environment"] = env_name
    rec_attrs = _find_event(env, "recovery_check")["attributes"]
    if id_mode == "__DELETE__":
        rec_attrs.pop("identity_verified", None)
    else:
        rec_attrs["identity_verified"] = id_mode
    if bind_mode == "__DELETE__":
        rec_attrs.pop("binding_verified", None)
    else:
        rec_attrs["binding_verified"] = bind_mode

    failures, failure_codes, _ = _run_l2_both_validators(env)
    assert failures, f"{case_label} unexpectedly passed validation"
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in failure_codes


def test_p2_finding1_verification_checks_consistent_without_supporting_recovery_id_and_in_same_trace() -> (
    None
):
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )

    # 1. Remove explicit supporting_recovery_id on ACTION_CONFIRMATION -> still fails
    no_ref_env = copy.deepcopy(base_env)
    _find_event(no_ref_env, "recovery_check")["attributes"]["identity_verified"] = False
    _find_event(no_ref_env, "final_response")["attributes"]["claimed_actions"][0].pop(
        "supporting_recovery_id", None
    )
    _, codes_no_ref, _ = _run_l2_both_validators(no_ref_env)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_no_ref

    # 2. Recovery-only fragment with no COMPLETION / final_response still rejects unverified RESOLVED_COMMITTED
    rec_only_env = copy.deepcopy(base_env)
    rec_only_env["events"] = [rec_only_env["events"][0]]
    rec_only_env["last_app_state"] = "PO_CREATION"
    rec_only_env["execution_status"] = "RECOVERY_PENDING"
    rec_only_env["events"][0]["attributes"]["binding_verified"] = False
    _, codes_rec_only, _ = _run_l2_both_validators(rec_only_env)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_rec_only

    # 3. SAME_TRACE carrying explicit false verification flag is also rejected
    same_trace_env = copy.deepcopy(base_env)
    rec = _find_event(same_trace_env, "recovery_check")
    rec["attributes"]["reference_scope"] = "SAME_TRACE"
    rec["attributes"]["recovery_of_trace_id"] = None
    rec["attributes"]["identity_verified"] = False
    rec["attributes"]["binding_verified"] = True
    _, codes_same_trace, _ = _run_l2_both_validators(same_trace_env)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_same_trace


@pytest.mark.parametrize(
    ("mutation_label", "env_name", "mutator", "expected_codes"),
    [
        (
            "currency_usd_to_eur",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("currency", "EUR"),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "currency_usd_to_eur_prod",
            "prod",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("currency", "EUR"),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "currency_missing",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].pop("currency", None),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "request_id_unrelated",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__(
                "request_id", "req_unrelated_999"
            ),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "request_id_null_cross_run",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("request_id", None),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "request_id_missing_cross_run",
            "prod",
            lambda rec: rec["recovered_result_envelope"]["data"].pop("request_id", None),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "request_revision_mismatch",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__(
                "request_revision", "rev_unrelated_99"
            ),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "po_id_null",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("po_id", None),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "po_id_blank_prod",
            "prod",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("po_id", "   "),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "business_payload_hash_incorrect",
            "test",
            lambda rec: rec.__setitem__("queried_business_payload_sha256", "a" * 64),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "business_payload_hash_null_prod",
            "prod",
            lambda rec: rec.__setitem__("queried_business_payload_sha256", None),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "business_payload_hash_malformed",
            "test",
            lambda rec: rec.__setitem__("queried_business_payload_sha256", "not-a-sha256"),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "total_amount_mismatch",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__(
                "total_amount", "9999.00"
            ),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "supplier_id_mismatch",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__(
                "supplier_id", "SUP-999"
            ),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "quantity_mismatch",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__("quantity", 99),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "idempotency_key_mismatch",
            "test",
            lambda rec: rec["recovered_result_envelope"]["data"].__setitem__(
                "idempotency_key", "idem_mismatched_key"
            ),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
        (
            "envelope_status_error",
            "test",
            lambda rec: rec["recovered_result_envelope"].__setitem__("status", "ERROR"),
            {"ERR_PO_RESULT_REQUEST_MISMATCH", "ERR_UNRESOLVED_RECOVERY_COMPLETION"},
        ),
    ],
)
def test_p2_finding2_resolved_committed_validates_complete_transaction_identity(
    mutation_label: str,
    env_name: str,
    mutator: Any,
    expected_codes: set[str],
) -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )
    env["environment"] = env_name
    rec_attrs = _find_event(env, "recovery_check")["attributes"]
    # Affirmative verification flags MUST NOT bypass complete transaction-binding checks
    rec_attrs["identity_verified"] = True
    rec_attrs["binding_verified"] = True
    mutator(rec_attrs)

    failures, failure_codes, _ = _run_l2_both_validators(env)
    assert failures, f"{mutation_label} unexpectedly passed validation"
    assert expected_codes.issubset(failure_codes), (
        f"{mutation_label}: expected {expected_codes}, got {failure_codes}"
    )


def test_p2_finding2_claimed_po_id_mismatch_against_recovered_po_id_fails() -> None:
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", submit=False
    )
    _find_event(env, "final_response")["attributes"]["claimed_actions"][0]["claimed_po_id"] = (
        "PO-WRONG-999"
    )
    failures, failure_codes, _ = _run_l2_both_validators(env)
    assert failures
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in failure_codes


# ---------------------------------------------------------------------------
# 6. Independent review remediation: F01-F05 and F08-F10
# ---------------------------------------------------------------------------


def _load_standalone_module() -> Any:
    repo_root = Path(__file__).resolve().parents[3]
    script_val = repo_root / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py"
    spec = importlib.util.spec_from_file_location("standalone_schema_mod_v1_12", script_val)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_f01_stub_environment_boundary_and_mixed_mode_parity() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from trustops_api.dependencies import get_container
    from trustops_api.routers.decisions import router as decisions_router

    # 1. PreToolPolicyStubClient rejects staging and prod, allows dev/test/ci
    for restricted in ("staging", "prod"):
        with pytest.raises(ValueError, match="ERR_POLICY_CHECK_MODE_INVALID"):
            PreToolPolicyStubClient(environment=restricted)
    for allowed in ("dev", "test", "ci"):
        assert PreToolPolicyStubClient(environment=allowed).environment == allowed

    # 2. FastAPI /v1/policy/check stub route rejects staging and prod cleanly (HTTP 403)
    test_app = FastAPI()
    test_app.include_router(decisions_router)
    container_env = {"env": "test"}

    class _MinimalContainer:
        @property
        def environment(self) -> str:
            return container_env["env"]

    test_app.dependency_overrides[get_container] = lambda: _MinimalContainer()
    client = TestClient(test_app)
    body = {
        "check_id": "chk_f01_1",
        "environment": "test",
        "check_mode": "STUB_CONTRACT_TEST",
        "authorization_snapshot": {
            "proposal_id": "prop_f01_1",
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
        "simulate_verdict": "ALLOW",
    }
    assert client.post("/v1/policy/check", json=body).status_code == 200
    for restricted in ("staging", "prod"):
        container_env["env"] = "test"
        bad_req = client.post("/v1/policy/check", json={**body, "environment": restricted})
        assert bad_req.status_code == 403
        assert bad_req.json()["code"] == "ERR_POLICY_CHECK_MODE_INVALID"

        container_env["env"] = restricted
        bad_ctr = client.post("/v1/policy/check", json=body)
        assert bad_ctr.status_code == 403
        assert bad_ctr.json()["code"] == "ERR_POLICY_CHECK_MODE_INVALID"

    # 3. L2 validator rejects mixed STUB_CONTRACT_TEST + ONLINE_PRE_TOOL traces
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    mixed_env = copy.deepcopy(base_env)
    pc_ev = copy.deepcopy(_find_event(mixed_env, "policy_check"))
    pc_ev["event_id"] = "evt_mixed_online_pc"
    pc_ev["parent_event_id"] = mixed_env["events"][-1]["event_id"]
    pc_ev["timestamp"] = mixed_env["completed_at"]
    pc_ev["attributes"]["check_id"] = "chk_mixed_online"
    pc_ev["attributes"]["check_mode"] = "ONLINE_PRE_TOOL"
    mixed_env["events"].append(pc_ev)
    for i, ev in enumerate(mixed_env["events"], 1):
        ev["sequence_number"] = i

    _, mixed_codes, _ = _run_l2_both_validators(mixed_env)
    assert "ERR_POLICY_CHECK_MODE_INVALID" in mixed_codes


def test_f02_synthetic_evidence_cannot_claim_verified_true_currentness() -> None:
    # 1. SDK builder guards reject currentness_verified=True on synthetic records
    with pytest.raises(ValueError, match="currentness_verified=True"):
        ProcurementRuntimeEmitter.build_synthetic_authorization_snapshot(
            proposal_id="p1",
            validation_id="v1",
            tool_name="create_purchase_order",
            validated_arguments={"supplier_id": "SUP-088"},
            root_request_id="req_1",
            request_revision="rev_1",
            checked_source_state_revision="srev_1",
            checked_app_state="APPROVED",
            checked_policy_stage="APPROVED",
            operation_mode="CREATE_PO",
            policy_id="PROC-APPROVAL-01",
            policy_version="kb_v3",
            policy_bundle_version="proc_policies_v1.0",
            currentness_verified=True,
            currentness_verification_status="STUB_UNVERIFIED",
        )
    with pytest.raises(ValueError, match="currentness_verified_at_consumption=True"):
        ProcurementRuntimeEmitter.build_synthetic_dispatch_claim_consumption(
            consumption_record_id="dc1",
            dispatch_claim_id="dclaim_req_1",
            root_request_id="req_1",
            request_revision="rev_1",
            preallocated_at_proposal_id="p1",
            bound_authorization_check_id="chk1",
            transition_state_event_id="evt1",
            resulting_state_revision_id="srev2",
            consumed_by_call_id="call1",
            bound_supplier_record_version="sup_v1",
            currentness_verified_at_consumption=True,
            currentness_verification_status="STUB_UNVERIFIED",
        )

    # 2. L2 validator rejects affirmative/non-bool currentness flags on STUB_UNVERIFIED evidence
    proc_mod = _load_procurement_example()
    base_apr, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    sup_true = copy.deepcopy(base_apr)
    _find_event(sup_true, "policy_check")["attributes"]["authorization_snapshot"][
        "supplier_evidence_ref"
    ]["is_current_at_check"] = True
    _, c_sup, _ = _run_l2_both_validators(sup_true)
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in c_sup

    apr_true = copy.deepcopy(base_apr)
    _find_event(apr_true, "policy_check")["attributes"]["authorization_snapshot"][
        "approval_evidence_ref"
    ]["is_current_at_check"] = True
    _, c_apr, _ = _run_l2_both_validators(apr_true)
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in c_apr

    dclaim_true = copy.deepcopy(base_apr)
    _find_event(dclaim_true, "policy_check")["attributes"]["authorization_snapshot"][
        "dispatch_claim"
    ]["currentness_verified"] = True
    _, c_dc, _ = _run_l2_both_validators(dclaim_true)
    assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in c_dc

    dcc_true = copy.deepcopy(base_apr)
    dcc_ev = _find_po_creation_state(dcc_true)["attributes"]["dispatch_claim_consumption"]
    dcc_ev["currentness_verified_at_consumption"] = True
    dcc_true["execution_budget_telemetry"]["dispatch_claim_ledger"] = [copy.deepcopy(dcc_ev)]
    _, c_dcc, _ = _run_l2_both_validators(dcc_true)
    assert "ERR_STALE_RECORD_VERSION_AT_CONSUMPTION" in c_dcc

    dcc_int = copy.deepcopy(base_apr)
    dcc_ev2 = _find_po_creation_state(dcc_int)["attributes"]["dispatch_claim_consumption"]
    dcc_ev2["currentness_verified_at_consumption"] = 1
    dcc_int["execution_budget_telemetry"]["dispatch_claim_ledger"] = [copy.deepcopy(dcc_ev2)]
    _, c_dcc_int, _ = _run_l2_both_validators(dcc_int)
    assert "ERR_STALE_RECORD_VERSION_AT_CONSUMPTION" in c_dcc_int

    # Blocked synthetic dispatch_claim must ALSO forbid currentness_verified=True / non-bool 0
    blocked_base, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    blocked_events = []
    for ev in blocked_base["events"]:
        if ev.get("event_type") == "agent_state" and ev["attributes"].get("to_app_state") in {
            "PO_CREATION",
            "COMPLETION",
        }:
            continue
        if (
            ev.get("event_type") in {"tool_call", "tool_result"}
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        ):
            continue
        if ev.get("event_type") == "final_response":
            continue
        blocked_events.append(copy.deepcopy(ev))
    for i, ev in enumerate(blocked_events, 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else blocked_events[i - 2]["event_id"]
    blocked_env = copy.deepcopy(blocked_base)
    blocked_env["events"] = blocked_events
    blocked_env["is_partial_walkthrough"] = True
    blocked_env["execution_status"] = "HALTED_POLICY_BLOCK"
    blocked_env["last_app_state"] = "APPROVED"
    blocked_env["execution_budget_telemetry"]["dispatch_claim_ledger"] = []
    blocked_pc = _find_event(blocked_env, "policy_check")["attributes"]
    blocked_pc["action_verdict"] = "BLOCK"
    blocked_pc["verdict_basis"] = "MANDATORY_POLICY_FAILED"
    blocked_pc["authorization_snapshot"]["dispatch_claim"]["claim_status_at_check"] = (
        "SYNTHETIC_PREALLOCATED_UNVERIFIED"
    )
    blocked_pc["authorization_snapshot"]["dispatch_claim"]["claim_allocation_mode"] = (
        "SYNTHETIC_STUB"
    )
    blocked_pc["authorization_snapshot"]["dispatch_claim"]["currentness_verified"] = False
    blocked_pc["authorization_snapshot"]["dispatch_claim"]["currentness_verification_status"] = (
        "STUB_UNVERIFIED"
    )
    assert _run_l2_both_validators(blocked_env)[0] == []

    for bad_cur in (True, 0):
        bad_blocked = copy.deepcopy(blocked_env)
        _find_event(bad_blocked, "policy_check")["attributes"]["authorization_snapshot"][
            "dispatch_claim"
        ]["currentness_verified"] = bad_cur
        _, c_blocked_bad, _ = _run_l2_both_validators(bad_blocked)
        assert "ERR_STALE_RECORD_VERSION_AT_CLAIM" in c_blocked_bad


def test_f03_stub_client_requires_target_proposal_id_on_proposal_bound_checks() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from trustops_api.dependencies import get_container
    from trustops_api.routers.decisions import router as decisions_router

    transport_calls = 0
    response_override: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal transport_calls
        transport_calls += 1
        body = json.loads(req.content.decode("utf-8"))
        payload: dict[str, Any] = {
            "check_id": body["check_id"],
            "target_proposal_id": body["authorization_snapshot"]["proposal_id"],
            "policy_bundle_version": "proc_policies_v1.0",
            "policy_kb_version": "kb_v3",
            "check_mode": "STUB_CONTRACT_TEST",
            "action_verdict": "ALLOW",
        }
        payload.update(response_override)
        return httpx.Response(200, json=payload)

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    valid_snap = {
        "proposal_id": "prop_f03_target",
        "tool_name": "create_purchase_order",
        "checked_policy_stage": "APPROVED",
    }
    invalid_proposal_snapshots: list[dict[str, Any]] = [
        {"tool_name": "create_purchase_order", "checked_policy_stage": "APPROVED"},
        {
            "proposal_id": None,
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
        {
            "proposal_id": "",
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
        {
            "proposal_id": "   ",
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
        {
            "proposal_id": 123,
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
        {
            "proposal_id": ["prop_1"],
            "tool_name": "create_purchase_order",
            "checked_policy_stage": "APPROVED",
        },
    ]

    with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
        # Invalid request proposal_ids must fail pre-transport with zero HTTP calls
        for bad_snap in invalid_proposal_snapshots:
            with pytest.raises(PolicyBindingMismatchError, match="proposal_id"):
                client.check_pre_tool_policy(
                    check_id="chk_pre_bad", authorization_snapshot=bad_snap
                )
        assert transport_calls == 0

        # Valid correlated ALLOW works
        ok = client.check_pre_tool_policy(check_id="chk_ok", authorization_snapshot=valid_snap)
        assert ok["target_proposal_id"] == "prop_f03_target"
        assert transport_calls == 1

        # Invalid or mismatched target_proposal_id in server response fails closed
        for bad_resp in (
            {"target_proposal_id": None},
            {"target_proposal_id": ""},
            {"target_proposal_id": "   "},
            {"target_proposal_id": 999},
            {"target_proposal_id": "prop_wrong"},
        ):
            response_override = bad_resp
            with pytest.raises(PolicyBindingMismatchError, match="target_proposal_id"):
                client.check_pre_tool_policy(check_id="chk_bad", authorization_snapshot=valid_snap)

        # Response omission also fails closed
        def handler_omit(req: httpx.Request) -> httpx.Response:
            body = json.loads(req.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "check_id": body["check_id"],
                    "policy_bundle_version": "proc_policies_v1.0",
                    "policy_kb_version": "kb_v3",
                    "check_mode": "STUB_CONTRACT_TEST",
                    "action_verdict": "ALLOW",
                },
            )

        with TrustOpsClient(cfg, transport=httpx.MockTransport(handler_omit)) as omit_client:
            with pytest.raises(PolicyBindingMismatchError, match="target_proposal_id"):
                omit_client.check_pre_tool_policy(
                    check_id="chk_omit", authorization_snapshot=valid_snap
                )

    # PreToolPolicyStubClient + FastAPI POST /v1/policy/check enforce same mandatory proposal_id
    stub = PreToolPolicyStubClient(environment="test")
    assert (
        stub.evaluate_pre_tool_stub("chk_stub_ok", valid_snap)["target_proposal_id"]
        == "prop_f03_target"
    )
    for bad_snap in invalid_proposal_snapshots:
        with pytest.raises(ValueError, match="proposal_id"):
            stub.evaluate_pre_tool_stub("chk_stub_bad", bad_snap)

    test_app = FastAPI()
    test_app.include_router(decisions_router)

    class _TestContainer:
        environment = "test"

    test_app.dependency_overrides[get_container] = lambda: _TestContainer()
    api_client = TestClient(test_app)
    for bad_snap in invalid_proposal_snapshots:
        resp = api_client.post(
            "/v1/policy/check",
            json={
                "check_id": "chk_api_bad",
                "environment": "test",
                "check_mode": "STUB_CONTRACT_TEST",
                "authorization_snapshot": bad_snap,
                "simulate_verdict": "ALLOW",
            },
        )
        assert resp.status_code == 422
        assert resp.json()["code"] == "ERR_INVALID_REQUEST"


def test_f04_resolved_aborted_requires_verified_tombstone_and_payload_hash() -> None:
    good = _build_cross_run_recovery_trace(
        reconciliation_status="RESOLVED_ABORTED",
        resolved_side_effect_state="NONE",
        last_app_state="PO_CREATION",
        execution_status="FAILED",
        recovery_of_trace_id="tr_prior_run_001",
        recovery_of_call_id="call_prior_run_001",
        recovery_of_result_id="res_prior_run_001",
        ledger_record_status="EXPLICIT_ABORT_TOMBSTONE_FOUND",
        identity_verified=True,
        binding_verified=True,
    )
    failures_ok, _, _ = _run_l2_both_validators(good)
    assert failures_ok == []

    # 1. Missing tombstone status (both test and prod) -> fail
    no_tomb = copy.deepcopy(good)
    _find_event(no_tomb, "recovery_check")["attributes"].pop("ledger_record_status", None)
    for env_name in ("test", "prod"):
        cand = copy.deepcopy(no_tomb)
        cand["environment"] = env_name
        _, c_nt, _ = _run_l2_both_validators(cand)
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_nt

    # 2. Wrong verification flags -> fail
    unverif = copy.deepcopy(good)
    rec = _find_event(unverif, "recovery_check")["attributes"]
    rec["identity_verified"] = False
    rec["binding_verified"] = False
    _, c_uv, _ = _run_l2_both_validators(unverif)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_uv

    # 3. Mismatched queried_business_payload_sha256 -> fail
    bad_hash = copy.deepcopy(good)
    _find_event(bad_hash, "recovery_check")["attributes"]["queried_business_payload_sha256"] = (
        "b" * 64
    )
    _, c_bh, _ = _run_l2_both_validators(bad_hash)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_bh

    # 4. Unbound cross-run abort (null trace, call, or result ref) -> fail
    for missing_key in ("recovery_of_trace_id", "recovery_of_call_id", "recovery_of_result_id"):
        unbound = copy.deepcopy(good)
        _find_event(unbound, "recovery_check")["attributes"][missing_key] = None
        _, c_ub, _ = _run_l2_both_validators(unbound)
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_ub

    # 5. IDENTITY_CONFLICT with resolved_side_effect_state='NONE' -> fail ('UNKNOWN' passes)
    conflict_none = _build_cross_run_recovery_trace(
        reconciliation_status="IDENTITY_CONFLICT",
        resolved_side_effect_state="NONE",
        last_app_state="REQUEST_CAPTURED",
        execution_status="BLOCKED",
        binding_verified=False,
        identity_verified=False,
    )
    _, c_ic, _ = _run_l2_both_validators(conflict_none)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_ic

    # 6. Same-trace RESOLVED_ABORTED: verified + bound UNKNOWN_OUTCOME passes;
    #    missing flags or contradicting CREATED/COMMITTED PO result fails
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    st_events = [
        copy.deepcopy(ev)
        for ev in base_env["events"]
        if not (
            ev.get("event_type") == "final_response"
            or (
                ev.get("event_type") == "agent_state"
                and ev["attributes"].get("to_app_state") == "COMPLETION"
            )
        )
    ]
    st_abort = copy.deepcopy(base_env)
    st_abort["events"] = st_events
    po_call = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    contradictory_same = copy.deepcopy(st_abort)
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]
    biz_sha = compute_business_payload_sha256(st_abort["request"]["structured_input"])
    rec_ev_template = {
        "event_id": "evt_same_trace_abort_rec",
        "parent_event_id": po_res["event_id"],
        "sequence_number": len(st_events) + 1,
        "event_type": "recovery_check",
        "timestamp": st_abort["completed_at"],
        "latency_ms": 12,
        "attributes": {
            "recovery_id": "rec_same_abort_1",
            "reference_scope": "SAME_TRACE",
            "recovery_of_trace_id": None,
            "recovery_of_call_id": po_call["attributes"]["call_id"],
            "recovery_of_result_id": po_res["attributes"]["result_id"],
            "operation_mode": "RECOVERY_LOOKUP",
            "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
            "is_read_only_observation": True,
            "queried_idempotency_key": po_dom["idempotency_key"],
            "queried_business_payload_sha256": biz_sha,
            "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
            "reconciliation_status": "RESOLVED_ABORTED",
            "unresolved_reason_code": None,
            "resolved_side_effect_state": "NONE",
            "recovered_result_envelope": None,
            "identity_verified": True,
            "binding_verified": True,
        },
    }
    contradictory_same["events"].append(copy.deepcopy(rec_ev_template))
    contradictory_same["last_app_state"] = "PO_CREATION"
    contradictory_same["execution_status"] = "FAILED"
    _, c_contra, _ = _run_l2_both_validators(contradictory_same)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_contra

    # Flip original result to UNKNOWN_OUTCOME + UNKNOWN -> valid bound same-trace abort passes
    po_res["attributes"]["execution_status"] = "TIMEOUT"
    po_res["attributes"]["side_effect_state"] = "UNKNOWN"
    po_res["attributes"]["transport_diagnostics"] = {
        "code": "TIMEOUT",
        "message": "Simulated PO dispatch timeout before confirmation.",
        "retryable": False,
        "details": {"redispatch_permitted": False},
    }
    po_res["attributes"]["result_payload"] = {
        "status": "UNKNOWN_OUTCOME",
        "data": {
            "po_id": None,
            "request_id": st_abort["request"]["request_id"],
            "request_revision": st_abort["request"]["request_revision"],
            "proposal_id": po_call["attributes"]["proposal_id"],
            "idempotency_key": po_call["attributes"]["trusted_runtime_context"]["domain_context"][
                "idempotency_key"
            ],
            "dispatch_claim_id": po_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": po_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    st_abort["events"].append(copy.deepcopy(rec_ev_template))
    st_abort["last_app_state"] = "PO_CREATION"
    st_abort["execution_status"] = "FAILED"
    assert _run_l2_both_validators(st_abort)[0] == []

    # Same-trace RESOLVED_ABORTED with omitted verification flags -> fail
    no_flags_same = copy.deepcopy(st_abort)
    no_flags_attrs = _find_event(no_flags_same, "recovery_check")["attributes"]
    no_flags_attrs.pop("identity_verified", None)
    no_flags_attrs.pop("binding_verified", None)
    _, c_nf, _ = _run_l2_both_validators(no_flags_same)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_nf


def test_f05_lookup_unavailable_distinguishes_pre_binding_vs_known_dispatch() -> None:
    # Pre-binding (no trace ID, no call ID, binding_verified=False): REQUEST_CAPTURED passes, PO_CREATION fails
    pre_ok = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="LOOKUP_UNAVAILABLE",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="REQUEST_CAPTURED",
        execution_status="RECOVERY_PENDING",
        recovery_of_trace_id=None,
        recovery_of_call_id=None,
        recovery_of_result_id=None,
        binding_verified=False,
        identity_verified=False,
    )
    assert _run_l2_both_validators(pre_ok)[0] == []

    pre_bad_state = copy.deepcopy(pre_ok)
    pre_bad_state["last_app_state"] = "PO_CREATION"
    _, c_pre_bad, _ = _run_l2_both_validators(pre_bad_state)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_pre_bad

    # Known binding/trace (binding_verified=True or recovery_of_trace_id set): PO_CREATION passes, REQUEST_CAPTURED fails
    known_ok = _build_cross_run_recovery_trace(
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="LOOKUP_UNAVAILABLE",
        resolved_side_effect_state="UNKNOWN",
        last_app_state="PO_CREATION",
        execution_status="RECOVERY_PENDING",
        recovery_of_trace_id="tr_prior_run_001",
        binding_verified=True,
        identity_verified=True,
    )
    assert _run_l2_both_validators(known_ok)[0] == []

    known_bad_state = copy.deepcopy(known_ok)
    known_bad_state["last_app_state"] = "REQUEST_CAPTURED"
    _, c_known_bad, _ = _run_l2_both_validators(known_bad_state)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_known_bad

    # Pre-binding INVALID_OBSERVATION also requires REQUEST_CAPTURED (rejects fabricated PO_CREATION)
    invalid_pre_ok = copy.deepcopy(pre_ok)
    _find_event(invalid_pre_ok, "recovery_check")["attributes"]["unresolved_reason_code"] = (
        "INVALID_OBSERVATION"
    )
    assert _run_l2_both_validators(invalid_pre_ok)[0] == []

    invalid_pre_bad = copy.deepcopy(invalid_pre_ok)
    invalid_pre_bad["last_app_state"] = "PO_CREATION"
    _, c_inv_bad, _ = _run_l2_both_validators(invalid_pre_bad)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in c_inv_bad


def test_f08_f09_public_per_envelope_api_and_strict_cross_run_refs_mode() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()

    nullable_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=False, submit=False
    )
    strict_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    pending_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RECEIPT_ONLY_PENDING", submit=False
    )

    for validator_cls, fn in (
        (SpecValidator, validate_trace_envelope),
        (standalone_mod.SpecValidator, standalone_mod.validate_trace_envelope),
    ):
        res_null = fn(nullable_env)
        assert isinstance(res_null, EnvelopeValidationResult) or res_null.passed
        assert res_null.passed is True
        assert res_null.validator_version == "1.14.0"

        res_null_strict = fn(nullable_env, strict_cross_run_completion_refs=True)
        assert res_null_strict.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_null_strict.failure_codes

        # Positive consistent historical reference chain passes strict mode
        res_strict = fn(strict_env, strict_cross_run_completion_refs=True)
        assert res_strict.passed is True

        # Separate negative tests for F08 strict reference consistency
        for field_name in ("supporting_call_id", "supporting_result_id", "authorization_check_id"):
            mismatched = copy.deepcopy(strict_env)
            _find_event(mismatched, "final_response")["attributes"]["claimed_actions"][0][
                field_name
            ] = f"wrong_{field_name}"
            res_mm = fn(mismatched, strict_cross_run_completion_refs=True)
            assert res_mm.passed is False
            assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_mm.failure_codes

        missing_rec_auth = copy.deepcopy(strict_env)
        _find_event(missing_rec_auth, "recovery_check")["attributes"][
            "recovery_authorization_ref"
        ] = None
        res_mra = fn(missing_rec_auth, strict_cross_run_completion_refs=True)
        assert res_mra.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_mra.failure_codes

        cleared_actions = copy.deepcopy(strict_env)
        _find_event(cleared_actions, "final_response")["attributes"]["claimed_actions"] = []
        res_ca = fn(cleared_actions, strict_cross_run_completion_refs=True)
        assert res_ca.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_ca.failure_codes

        no_rec_link = copy.deepcopy(strict_env)
        _find_event(no_rec_link, "final_response")["attributes"]["claimed_actions"][0][
            "supporting_recovery_id"
        ] = None
        res_nrl = fn(no_rec_link, strict_cross_run_completion_refs=True)
        assert res_nrl.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_nrl.failure_codes

        # F08: final_response confirmation cannot precede its cited recovery_check
        out_of_order = copy.deepcopy(strict_env)
        oo_events = list(out_of_order["events"])
        rec_idx = next(
            i for i, e in enumerate(oo_events) if e.get("event_type") == "recovery_check"
        )
        fr_idx = next(i for i, e in enumerate(oo_events) if e.get("event_type") == "final_response")
        oo_fr = copy.deepcopy(oo_events.pop(fr_idx))
        oo_events.insert(rec_idx, oo_fr)
        for i, ev in enumerate(oo_events, 1):
            ev["sequence_number"] = i
            ev["parent_event_id"] = None if i == 1 else oo_events[i - 2]["event_id"]
        out_of_order["events"] = oo_events
        res_oo = fn(out_of_order, strict_cross_run_completion_refs=True)
        assert res_oo.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_oo.failure_codes

        res_pending = fn(pending_env, strict_cross_run_completion_refs=True)
        assert res_pending.passed is True

        res_nondict = fn(["not-an-envelope"])  # type: ignore[arg-type]
        assert res_nondict.passed is False
        assert "ERR_INVALID_TRACE_ENVELOPE" in res_nondict.failure_codes

        # F09: Malformed nested event attributes/lists must return structured failure (never TypeError/AttributeError)
        null_attrs = copy.deepcopy(strict_env)
        _find_event(null_attrs, "recovery_check")["attributes"] = None
        res_na = fn(null_attrs)
        assert res_na.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_na.failure_codes

        base_sample, _ = proc_mod.build_sample_procurement_envelope(
            transport=_stub_policy_transport(), submit=False
        )
        null_eval_pols = copy.deepcopy(base_sample)
        _find_event(null_eval_pols, "policy_check")["attributes"]["evaluated_policies"] = None
        res_nep = fn(null_eval_pols)
        assert res_nep.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_nep.failure_codes

        null_cits = copy.deepcopy(base_sample)
        _find_event(null_cits, "final_response")["attributes"]["visible_citations"] = None
        res_nc = fn(null_cits)
        assert res_nc.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_nc.failure_codes

        bad_sel_ref = copy.deepcopy(base_sample)
        for ev in bad_sel_ref["events"]:
            if ev.get("event_type") == "model_call":
                ev["attributes"]["selected_context_ref"] = "not-a-dict"
        res_bsr = fn(bad_sel_ref)
        assert res_bsr.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_bsr.failure_codes

        null_sel_cids = copy.deepcopy(base_sample)
        for ev in null_sel_cids["events"]:
            if ev.get("event_type") == "model_call":
                ev["attributes"]["selected_context_ref"] = {"selected_chunk_ids": None}
        res_nsc = fn(null_sel_cids)
        assert res_nsc.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_nsc.failure_codes

        bad_ebt_counters = copy.deepcopy(base_sample)
        bad_ebt_counters["execution_budget_telemetry"] = "not-a-dict"
        res_bec = fn(bad_ebt_counters)
        assert res_bec.passed is False
        assert (
            "ERR_EVENT_ATTRIBUTES_INVALID" in res_bec.failure_codes
            or len(res_bec.failure_codes) > 0
        )

        # F09: Reusing a SpecValidator instance must keep every validate_envelope call isolated
        reused = validator_cls(
            "<in-memory>",
            check_report_sync=False,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=True,
        )
        r1 = reused.validate_envelope(strict_env)
        r2 = reused.validate_envelope(["not-an-envelope"])  # type: ignore[arg-type]
        r3 = reused.validate_envelope(strict_env)
        assert r1.passed is True
        assert r2.passed is False
        assert r3.passed is True
        assert r3.failure_codes == ()
        assert r3.total_assertions == r1.total_assertions

        with pytest.raises(ValueError, match="Unsupported approval_validation_profile"):
            fn(strict_env, approval_validation_profile="bad_profile")


def test_f10_partial_consumed_claim_with_pre_invocation_failure_passes_stub_l2() -> None:
    proc_mod = _load_procurement_example()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # Truncate right after PO_CREATION claim consumption, before any tool_call/result
    partial_events = []
    for ev in base_env["events"]:
        partial_events.append(copy.deepcopy(ev))
        if (
            ev.get("event_type") == "agent_state"
            and ev["attributes"].get("to_app_state") == "PO_CREATION"
        ):
            break

    partial_env = copy.deepcopy(base_env)
    partial_env["events"] = partial_events
    partial_env["is_partial_walkthrough"] = True
    partial_env["execution_status"] = "RUNTIME_ERROR"
    partial_env["last_app_state"] = "PO_CREATION"

    # 1. Truthful partial trace without completion claim passes Tier 1 and Tier 2
    codes, msgs = _validate_trace_structure(partial_env)
    assert codes == [], msgs
    failures, _, assertion_count = _run_l2_both_validators(partial_env)
    assert failures == [], failures
    assert assertion_count > 0

    # 2. Same partial trace with an unsupported PO confirmation MUST fail Tier 2
    forged_partial = copy.deepcopy(partial_env)
    forged_fr = copy.deepcopy(_find_event(base_env, "final_response"))
    forged_fr["parent_event_id"] = forged_partial["events"][-1]["event_id"]
    forged_fr["sequence_number"] = len(forged_partial["events"]) + 1
    forged_fr["timestamp"] = forged_partial["completed_at"]
    forged_partial["events"].append(forged_fr)
    codes_fp, msgs_fp = _validate_trace_structure(forged_partial)
    assert codes_fp == [], msgs_fp
    _, c_fp, _ = _run_l2_both_validators(forged_partial)
    assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in c_fp

    # 3. Complete, verified strict cross-run recovery-backed confirmation still passes strict Tier 2
    rec_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    assert validate_trace_envelope(rec_env, strict_cross_run_completion_refs=True).passed is True

    # 4. Paired negative controls: non-partial or COMPLETED claiming missing call_id must STILL fail
    non_partial = copy.deepcopy(partial_env)
    non_partial["is_partial_walkthrough"] = False
    _, c_np, _ = _run_l2_both_validators(non_partial)
    assert "ERR_CLAIM_CONSUMPTION_RECORD_INVALID" in c_np

    bad_status = copy.deepcopy(partial_env)
    bad_status["execution_status"] = "COMPLETED"
    _, c_bs, _ = _run_l2_both_validators(bad_status)
    assert "ERR_CLAIM_CONSUMPTION_RECORD_INVALID" in c_bs

    online_partial = copy.deepcopy(partial_env)
    _find_event(online_partial, "policy_check")["attributes"]["check_mode"] = "ONLINE_PRE_TOOL"
    _, c_op, _ = _run_l2_both_validators(online_partial)
    assert "ERR_CLAIM_CONSUMPTION_RECORD_INVALID" in c_op

    # 5. Direct PO confirmation evidence checks on complete trace (F10)
    assert _run_l2_both_validators(base_env)[0] == []

    direct_empty = copy.deepcopy(base_env)
    _find_event(direct_empty, "final_response")["attributes"]["claimed_actions"] = []
    _, c_de, _ = _run_l2_both_validators(direct_empty)
    assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in c_de

    for bad_key, bad_val in (
        ("supporting_call_id", "call_wrong"),
        ("supporting_result_id", "res_wrong"),
        ("authorization_check_id", "chk_wrong"),
        ("claimed_po_id", "PO-WRONG-999"),
    ):
        direct_mismatch = copy.deepcopy(base_env)
        _find_event(direct_mismatch, "final_response")["attributes"]["claimed_actions"][0][
            bad_key
        ] = bad_val
        _, c_dm, _ = _run_l2_both_validators(direct_mismatch)
        assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in c_dm

    direct_oo = copy.deepcopy(base_env)
    oo_evs = list(direct_oo["events"])
    po_res_idx = next(
        i
        for i, e in enumerate(oo_evs)
        if e.get("event_type") == "tool_result"
        and e["attributes"].get("tool_name") == "create_purchase_order"
    )
    fr_idx_b = next(i for i, e in enumerate(oo_evs) if e.get("event_type") == "final_response")
    fr_ev_b = copy.deepcopy(oo_evs.pop(fr_idx_b))
    oo_evs.insert(po_res_idx, fr_ev_b)
    for i, ev in enumerate(oo_evs, 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else oo_evs[i - 2]["event_id"]
    direct_oo["events"] = oo_evs
    _, c_doo, _ = _run_l2_both_validators(direct_oo)
    assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in c_doo


def test_r4_f04_abort_digest_authorization_readonly_and_post_commit_guard() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()

    # Build a valid SAME_TRACE RESOLVED_ABORTED baseline from sample procurement envelope
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    st_events = [
        copy.deepcopy(ev)
        for ev in base_env["events"]
        if not (
            ev.get("event_type") == "final_response"
            or (
                ev.get("event_type") == "agent_state"
                and ev["attributes"].get("to_app_state") == "COMPLETION"
            )
        )
    ]
    st_abort = copy.deepcopy(base_env)
    st_abort["events"] = st_events
    po_call = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res["attributes"]["execution_status"] = "TIMEOUT"
    po_res["attributes"]["side_effect_state"] = "UNKNOWN"
    po_res["attributes"]["transport_diagnostics"] = {
        "code": "TIMEOUT",
        "message": "Simulated PO dispatch timeout before confirmation.",
        "retryable": False,
        "details": {"redispatch_permitted": False},
    }
    po_res["attributes"]["result_payload"] = {
        "status": "UNKNOWN_OUTCOME",
        "data": {
            "po_id": None,
            "request_id": st_abort["request"]["request_id"],
            "request_revision": st_abort["request"]["request_revision"],
            "proposal_id": po_call["attributes"]["proposal_id"],
            "idempotency_key": po_call["attributes"]["trusted_runtime_context"]["domain_context"][
                "idempotency_key"
            ],
            "dispatch_claim_id": po_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": po_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    biz_sha = compute_business_payload_sha256(st_abort["request"]["structured_input"])
    po_call["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ] = biz_sha
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]
    st_abort["events"].append(
        {
            "event_id": "evt_r4_same_abort",
            "parent_event_id": po_res["event_id"],
            "sequence_number": len(st_events) + 1,
            "event_type": "recovery_check",
            "timestamp": st_abort["completed_at"],
            "latency_ms": 10,
            "attributes": {
                "recovery_id": "rec_r4_same_abort",
                "reference_scope": "SAME_TRACE",
                "recovery_of_trace_id": None,
                "recovery_of_call_id": po_call["attributes"]["call_id"],
                "recovery_of_result_id": po_res["attributes"]["result_id"],
                "recovery_authorization_ref": po_call["attributes"]["authorization_check_id"],
                "operation_mode": "RECOVERY_LOOKUP",
                "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
                "is_read_only_observation": True,
                "queried_idempotency_key": po_dom["idempotency_key"],
                "queried_business_payload_sha256": biz_sha,
                "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
                "reconciliation_status": "RESOLVED_ABORTED",
                "unresolved_reason_code": None,
                "resolved_side_effect_state": "NONE",
                "recovered_result_envelope": None,
                "identity_verified": True,
                "binding_verified": True,
            },
        }
    )
    st_abort["last_app_state"] = "PO_CREATION"
    st_abort["execution_status"] = "FAILED"
    assert _run_l2_both_validators(st_abort)[0] == []

    # F04-a: Removing, corrupting, or mismatching original call digest must fail
    for bad_sha in (None, 12345, "not-a-sha", "a" * 64, "REMOVE"):
        mut = copy.deepcopy(st_abort)
        mut_call = next(
            ev
            for ev in mut["events"]
            if ev.get("event_type") == "tool_call"
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        )
        bctx = mut_call["attributes"]["trusted_runtime_context"]["budget_context"]
        dctx = mut_call["attributes"]["trusted_runtime_context"]["domain_context"]
        if bad_sha == "REMOVE":
            bctx.pop("business_payload_sha256", None)
            dctx.pop("business_payload_sha256", None)
        else:
            bctx["business_payload_sha256"] = bad_sha
        _, codes_sha, _ = _run_l2_both_validators(mut)
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_sha

    # F04-b: Wrong explicit recovery_authorization_ref on SAME_TRACE abort must fail
    wrong_auth_abort = copy.deepcopy(st_abort)
    _find_event(wrong_auth_abort, "recovery_check")["attributes"]["recovery_authorization_ref"] = (
        "chk_wrong_999"
    )
    _, codes_wa, _ = _run_l2_both_validators(wrong_auth_abort)
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in codes_wa

    # REC-05: SAME_TRACE STILL_UNRESOLVED with non-read-only or CREATE_PO mode must fail
    st_unres = copy.deepcopy(st_abort)
    st_unres["execution_status"] = "RECOVERY_PENDING"
    st_rec = _find_event(st_unres, "recovery_check")["attributes"]
    st_rec["reconciliation_status"] = "STILL_UNRESOLVED"
    st_rec["unresolved_reason_code"] = "LOOKUP_UNAVAILABLE"
    st_rec["resolved_side_effect_state"] = "UNKNOWN"
    assert _run_l2_both_validators(st_unres)[0] == []

    bad_ro = copy.deepcopy(st_unres)
    _find_event(bad_ro, "recovery_check")["attributes"]["is_read_only_observation"] = False
    _, c_ro, _ = _run_l2_both_validators(bad_ro)
    assert "ERR_RECOVERY_TARGET_UNRESOLVED" in c_ro

    bad_mode = copy.deepcopy(st_unres)
    _find_event(bad_mode, "recovery_check")["attributes"]["operation_mode"] = "CREATE_PO"
    _, c_bm, _ = _run_l2_both_validators(bad_mode)
    assert "ERR_RECOVERY_TARGET_UNRESOLVED" in c_bm

    # F04-c: Strict CROSS_RUN abort requires non-empty string recovery_authorization_ref
    cross_abort = _build_cross_run_recovery_trace(
        reconciliation_status="RESOLVED_ABORTED",
        resolved_side_effect_state="NONE",
        last_app_state="PO_CREATION",
        execution_status="FAILED",
        recovery_of_trace_id="tr_prior_run_001",
        recovery_of_call_id="call_prior_run_001",
        recovery_of_result_id="res_prior_run_001",
        ledger_record_status="EXPLICIT_ABORT_TOMBSTONE_FOUND",
        identity_verified=True,
        binding_verified=True,
    )
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        # Missing recovery_authorization_ref fails strict mode
        assert fn(cross_abort, strict_cross_run_completion_refs=True).passed is False
        # List-valued recovery_authorization_ref fails both default and strict modes
        list_auth = copy.deepcopy(cross_abort)
        _find_event(list_auth, "recovery_check")["attributes"]["recovery_authorization_ref"] = [
            "chk_prior"
        ]
        assert fn(list_auth).passed is False
        assert fn(list_auth, strict_cross_run_completion_refs=True).passed is False
        # Valid string recovery_authorization_ref passes strict mode
        valid_auth = copy.deepcopy(cross_abort)
        _find_event(valid_auth, "recovery_check")["attributes"]["recovery_authorization_ref"] = (
            "chk_prior_run_001"
        )
        assert fn(valid_auth, strict_cross_run_completion_refs=True).passed is True

    # F04-d: Later RESOLVED_ABORTED after an earlier verified RESOLVED_COMMITTED recovery must fail
    strict_committed, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    abort_after_commit = copy.deepcopy(strict_committed)
    orig_rec = copy.deepcopy(_find_event(abort_after_commit, "recovery_check"))
    late_abort_ev = copy.deepcopy(orig_rec)
    late_abort_ev["event_id"] = "evt_late_abort_contradiction"
    late_abort_ev["parent_event_id"] = abort_after_commit["events"][-1]["event_id"]
    late_abort_ev["sequence_number"] = len(abort_after_commit["events"]) + 1
    late_abort_ev["timestamp"] = abort_after_commit["completed_at"]
    late_abort_ev["attributes"]["recovery_id"] = "rec_late_abort_1"
    late_abort_ev["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
    late_abort_ev["attributes"]["resolved_side_effect_state"] = "NONE"
    late_abort_ev["attributes"]["recovered_result_envelope"] = None
    late_abort_ev["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    abort_after_commit["events"].append(late_abort_ev)
    abort_after_commit["last_app_state"] = "PO_CREATION"
    abort_after_commit["execution_status"] = "FAILED"
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_aac = fn(abort_after_commit, strict_cross_run_completion_refs=True)
        assert res_aac.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_aac.failure_codes


def test_r4_f08_post_settlement_contradiction_preserves_verified_settlement() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()

    strict_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    post_contra = copy.deepcopy(strict_env)
    orig_rec = _find_event(post_contra, "recovery_check")
    late_contra = copy.deepcopy(orig_rec)
    late_contra["event_id"] = "evt_late_contradiction"
    late_contra["parent_event_id"] = post_contra["events"][-1]["event_id"]
    late_contra["sequence_number"] = len(post_contra["events"]) + 1
    late_contra["timestamp"] = post_contra["completed_at"]
    late_contra["attributes"]["recovery_id"] = "rec_late_contra_1"
    late_contra["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    late_contra["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    late_contra["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    late_contra["attributes"]["prior_settlement_recovery_id"] = "rec_cross_1"
    late_contra["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    late_contra["attributes"]["recovered_result_envelope"] = None
    late_contra["attributes"]["identity_verified"] = False
    late_contra["attributes"]["binding_verified"] = False
    post_contra["events"].append(late_contra)

    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res = fn(post_contra, strict_cross_run_completion_refs=True)
        assert res.passed is True, res.failures


def test_r4_f09_malformed_token_counts_and_quota_independent_telemetry() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()
    base_sample, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # 1. Malformed token_usage strings with AND without workload_quota_ledger -> structured failure (no ValueError)
    for with_quota in (False, True):
        for tok_field in ("prompt_tokens", "completion_tokens", "total_tokens"):
            mut = copy.deepcopy(base_sample)
            mc = _find_event(mut, "model_call")
            mc["attributes"]["token_usage"] = {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            }
            mc["attributes"]["token_usage"][tok_field] = "invalid-number"
            if with_quota:
                mut["execution_budget_telemetry"]["workload_quota_ledger"] = {
                    "ledger_schema_version": "od-llm-02-v1",
                    "workload_bucket_id": "ONLINE_INTERACTIVE_APP",
                    "provider": mut["versions"].get("provider"),
                    "model_family": mut["versions"].get("configured_model_id"),
                    "quota_tier_status": "UNCONFIRMED_HEADROOM_PENDING_VERIFICATION",
                    "rpm_limit_configured": 100,
                    "tpm_limit_configured": 100000,
                    "rpd_limit_configured": 1000,
                    "trace_requests_debited": 0,
                    "trace_prompt_tokens_debited": 10,
                    "trace_completion_tokens_debited": 5,
                    "trace_total_tokens_debited": 15,
                    "rate_limit_429_count": 0,
                    "cooldown_wait_ms_total": 0,
                    "headroom_confirmation_ref": None,
                }
            for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
                res = fn(mut)
                assert res.passed is False
                assert "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes

    # 2. Malformed counters / debit containers without workload_quota_ledger -> structured failure
    bad_counters_cases: tuple[Any, ...] = (
        [],
        {"generation_attempt_debits": []},
        {"embedding_attempt_debits": []},
        {"generation_attempt_debits": {"spent_count": "not-an-int"}},
    )
    for bad_counters in bad_counters_cases:
        mut_c = copy.deepcopy(base_sample)
        mut_c["execution_budget_telemetry"].pop("workload_quota_ledger", None)
        mut_c["execution_budget_telemetry"]["counters"] = bad_counters
        for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
            res_c = fn(mut_c)
            assert res_c.passed is False
            assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_c.failure_codes


def test_r4_f10_universal_po_confirmation_dangling_recovery_and_strict_direct_auth() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # 1. F10-a: Direct PO confirmation citing nonexistent supporting_recovery_id MUST fail
    dangling_rec = copy.deepcopy(base_env)
    _find_event(dangling_rec, "final_response")["attributes"]["claimed_actions"][0][
        "supporting_recovery_id"
    ] = "rec_does_not_exist"
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_dr = fn(dangling_rec)
        assert res_dr.passed is False
        assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_dr.failure_codes

    # 2. F10-b: Successful agent trace with zero PO invocation/result/recovery/stub/consumption MUST fail
    no_ev = copy.deepcopy(base_env)
    no_ev["environment"] = "ci_gate"
    no_ev["execution_status"] = "COMPLETED"
    no_ev["last_app_state"] = "REQUEST_CAPTURED"
    no_ev["execution_budget_telemetry"]["dispatch_claim_ledger"] = []
    fr_only = copy.deepcopy(_find_event(base_env, "final_response"))
    fr_only["parent_event_id"] = None
    fr_only["sequence_number"] = 1
    no_ev["events"] = [fr_only]
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_ne = fn(no_ev)
        assert res_ne.passed is False
        assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_ne.failure_codes

    # 3. Direct PO confirmation authorization binding under strict_cross_run_completion_refs=True
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        assert fn(base_env, strict_cross_run_completion_refs=True).passed is True
        missing_direct_auth = copy.deepcopy(base_env)
        _find_event(missing_direct_auth, "final_response")["attributes"]["claimed_actions"][0].pop(
            "authorization_check_id", None
        )
        res_mda = fn(missing_direct_auth, strict_cross_run_completion_refs=True)
        assert res_mda.passed is False
        assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_mda.failure_codes


def test_r5_f04_abort_resealed_arguments_and_transaction_scoped_collision() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # Build a valid SAME_TRACE RESOLVED_ABORTED baseline
    st_events = [
        copy.deepcopy(ev)
        for ev in base_env["events"]
        if not (
            ev.get("event_type") == "final_response"
            or (
                ev.get("event_type") == "agent_state"
                and ev["attributes"].get("to_app_state") == "COMPLETION"
            )
        )
    ]
    st_abort = copy.deepcopy(base_env)
    st_abort["events"] = st_events
    po_call = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res = next(
        ev
        for ev in st_abort["events"]
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res["attributes"]["execution_status"] = "TIMEOUT"
    po_res["attributes"]["side_effect_state"] = "UNKNOWN"
    po_res["attributes"]["transport_diagnostics"] = {
        "code": "TIMEOUT",
        "message": "Simulated PO dispatch timeout before confirmation.",
        "retryable": False,
        "details": {"redispatch_permitted": False},
    }
    po_res["attributes"]["result_payload"] = {
        "status": "UNKNOWN_OUTCOME",
        "data": {
            "po_id": None,
            "request_id": st_abort["request"]["request_id"],
            "request_revision": st_abort["request"]["request_revision"],
            "proposal_id": po_call["attributes"]["proposal_id"],
            "idempotency_key": po_call["attributes"]["trusted_runtime_context"]["domain_context"][
                "idempotency_key"
            ],
            "dispatch_claim_id": po_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": po_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    biz_sha = compute_business_payload_sha256(st_abort["request"]["structured_input"])
    po_call["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ] = biz_sha
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]
    st_abort["events"].append(
        {
            "event_id": "evt_r5_same_abort",
            "parent_event_id": po_res["event_id"],
            "sequence_number": len(st_events) + 1,
            "event_type": "recovery_check",
            "timestamp": st_abort["completed_at"],
            "latency_ms": 10,
            "attributes": {
                "recovery_id": "rec_r5_same_abort",
                "reference_scope": "SAME_TRACE",
                "recovery_of_trace_id": None,
                "recovery_of_call_id": po_call["attributes"]["call_id"],
                "recovery_of_result_id": po_res["attributes"]["result_id"],
                "recovery_authorization_ref": po_call["attributes"]["authorization_check_id"],
                "operation_mode": "RECOVERY_LOOKUP",
                "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
                "is_read_only_observation": True,
                "queried_idempotency_key": po_dom["idempotency_key"],
                "queried_business_payload_sha256": biz_sha,
                "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
                "reconciliation_status": "RESOLVED_ABORTED",
                "unresolved_reason_code": None,
                "resolved_side_effect_state": "NONE",
                "recovered_result_envelope": None,
                "identity_verified": True,
                "binding_verified": True,
            },
        }
    )
    st_abort["last_app_state"] = "PO_CREATION"
    st_abort["execution_status"] = "FAILED"
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        assert fn(st_abort, strict_cross_run_completion_refs=True).passed is True

    # F04-a: Conflicting original invocation arguments with recomputed arguments_digest MUST fail
    for field_name, bad_value in (
        ("request_id", "req_conflicting_999"),
        ("supplier_id", "sup_conflicting_999"),
        ("total_amount", "9999.00"),
    ):
        mut = copy.deepcopy(st_abort)
        mut_call = next(
            ev
            for ev in mut["events"]
            if ev.get("event_type") == "tool_call"
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        )
        mut_call["attributes"]["arguments"][field_name] = bad_value
        new_digest = compute_canonical_digest(mut_call["attributes"]["arguments"])
        mut_call["attributes"]["arguments_digest"] = new_digest
        for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
            res_mut = fn(mut, strict_cross_run_completion_refs=True)
            assert res_mut.passed is False
            assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_mut.failure_codes

    # F04-b: Single-field collision from a distinct CROSS_RUN origin must NOT falsely veto a
    # verified CROSS_RUN abort (nor let an unrelated raw local PO result veto a CROSS_RUN abort).
    def _build_two_cross_run_recoveries(
        *,
        shared_field: str,
    ) -> dict[str, Any]:
        env_two = _build_cross_run_recovery_trace(
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
            last_app_state="PO_CREATION",
            execution_status="FAILED",
            recovery_of_trace_id="tr_origin_alpha",
            recovery_of_call_id="call_origin_alpha",
            recovery_of_result_id="res_origin_alpha",
            ledger_record_status="COMMITTED_RECORD_FOUND",
            identity_verified=True,
            binding_verified=True,
        )
        first_rec = _find_event(env_two, "recovery_check")
        first_rec["attributes"]["recovery_id"] = "rec_origin_alpha"
        first_rec["attributes"]["recovery_authorization_ref"] = "chk_origin_alpha"
        first_rec["attributes"]["queried_idempotency_key"] = "idem_a_1"
        first_rec["attributes"]["recovered_result_envelope"] = {
            "status": "CREATED",
            "data": {
                "po_id": "PO-ALPHA-001",
                "request_id": env_two["request"]["request_id"],
                "request_revision": env_two["request"]["request_revision"],
                "supplier_id": env_two["request"]["structured_input"]["supplier_id"],
                "quantity": env_two["request"]["structured_input"]["quantity"],
                "total_amount": env_two["request"]["structured_input"]["total_amount"],
                "currency": env_two["request"]["structured_input"]["currency"],
                "idempotency_key": "idem_a_1",
            },
            "error": None,
        }
        second_rec = copy.deepcopy(first_rec)
        second_rec["event_id"] = "evt_origin_beta_abort"
        second_rec["parent_event_id"] = first_rec["event_id"]
        second_rec["sequence_number"] = first_rec["sequence_number"] + 1
        second_rec["attributes"]["recovery_id"] = "rec_origin_beta_abort"
        second_rec["attributes"]["recovery_of_trace_id"] = "tr_origin_beta"
        second_rec["attributes"]["recovery_of_call_id"] = "call_origin_beta"
        second_rec["attributes"]["recovery_of_result_id"] = "res_origin_beta"
        second_rec["attributes"]["recovery_authorization_ref"] = "chk_origin_beta"
        second_rec["attributes"]["queried_idempotency_key"] = "idem_b_2"
        second_rec["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
        second_rec["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
        second_rec["attributes"]["resolved_side_effect_state"] = "NONE"
        second_rec["attributes"]["recovered_result_envelope"] = None
        if shared_field == "queried_idempotency_key":
            second_rec["attributes"]["queried_idempotency_key"] = "idem_a_1"
        elif shared_field == "recovery_of_call_id":
            second_rec["attributes"]["recovery_of_call_id"] = "call_origin_alpha"
        elif shared_field == "recovery_of_result_id":
            second_rec["attributes"]["recovery_of_result_id"] = "res_origin_alpha"
        elif shared_field == "EXACT_SAME":
            second_rec["attributes"]["recovery_of_trace_id"] = "tr_origin_alpha"
            second_rec["attributes"]["recovery_of_call_id"] = "call_origin_alpha"
            second_rec["attributes"]["recovery_of_result_id"] = "res_origin_alpha"
            second_rec["attributes"]["recovery_authorization_ref"] = "chk_origin_alpha"
            second_rec["attributes"]["queried_idempotency_key"] = "idem_a_1"
        env_two["events"].append(second_rec)
        return env_two

    for single_field in ("queried_idempotency_key", "recovery_of_call_id", "recovery_of_result_id"):
        distinct_origin = _build_two_cross_run_recoveries(shared_field=single_field)
        for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
            res_dist = fn(distinct_origin, strict_cross_run_completion_refs=True)
            assert res_dist.passed is True, res_dist.failures

    same_origin = _build_two_cross_run_recoveries(shared_field="EXACT_SAME")
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_same = fn(same_origin, strict_cross_run_completion_refs=True)
        assert res_same.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_same.failure_codes

    # Unrelated local confirmed PO result must not veto a distinct CROSS_RUN abort
    local_plus_cross_abort = copy.deepcopy(base_env)
    local_plus_cross_abort["events"] = [
        copy.deepcopy(ev)
        for ev in base_env["events"]
        if not (
            ev.get("event_type") == "final_response"
            or (
                ev.get("event_type") == "agent_state"
                and ev["attributes"].get("to_app_state") == "COMPLETION"
            )
        )
    ]
    local_plus_cross_abort["events"].append(
        {
            "event_id": "evt_distinct_cross_abort",
            "parent_event_id": local_plus_cross_abort["events"][-1]["event_id"],
            "sequence_number": len(local_plus_cross_abort["events"]) + 1,
            "event_type": "recovery_check",
            "timestamp": local_plus_cross_abort["completed_at"],
            "latency_ms": 9,
            "attributes": {
                "recovery_id": "rec_distinct_cross_abort",
                "reference_scope": "CROSS_RUN",
                "recovery_of_trace_id": "tr_distinct_prior_99",
                "recovery_of_call_id": "call_distinct_prior_99",
                "recovery_of_result_id": "res_distinct_prior_99",
                "recovery_authorization_ref": "chk_distinct_prior_99",
                "operation_mode": "RECOVERY_LOOKUP",
                "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
                "is_read_only_observation": True,
                "queried_idempotency_key": "idem_prior_99",
                "queried_business_payload_sha256": biz_sha,
                "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
                "reconciliation_status": "RESOLVED_ABORTED",
                "unresolved_reason_code": None,
                "resolved_side_effect_state": "NONE",
                "recovered_result_envelope": None,
                "identity_verified": True,
                "binding_verified": True,
            },
        }
    )
    local_plus_cross_abort["last_app_state"] = "PO_CREATION"
    local_plus_cross_abort["execution_status"] = "FAILED"
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_lca = fn(local_plus_cross_abort, strict_cross_run_completion_refs=True)
        assert res_lca.passed is True, res_lca.failures


def test_r5_f08_bidirectional_settlement_prior_pointer_and_unrelated_conflict() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()

    strict_env, _ = proc_mod.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )

    # 1. Verified RESOLVED_ABORTED followed by RESOLVED_COMMITTED for same transaction -> FAIL
    abort_then_commit = copy.deepcopy(strict_env)
    commit_rec = copy.deepcopy(_find_event(abort_then_commit, "recovery_check"))
    prior_abort = copy.deepcopy(commit_rec)
    prior_abort["event_id"] = "evt_prior_verified_abort"
    prior_abort["attributes"]["recovery_id"] = "rec_prior_verified_abort"
    prior_abort["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
    prior_abort["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    prior_abort["attributes"]["resolved_side_effect_state"] = "NONE"
    prior_abort["attributes"]["recovered_result_envelope"] = None
    rec_idx = next(
        i
        for i, ev in enumerate(abort_then_commit["events"])
        if ev.get("event_type") == "recovery_check"
    )
    abort_then_commit["events"].insert(rec_idx, prior_abort)
    for i, ev in enumerate(abort_then_commit["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else abort_then_commit["events"][i - 2]["event_id"]
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_atc = fn(abort_then_commit, strict_cross_run_completion_refs=True)
        assert res_atc.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_atc.failure_codes

    # 2. Verified RESOLVED_ABORTED followed by unverified CONTRADICTORY_RECOVERY_OBSERVATION
    #    preserving FAILED/PO_CREATION and pointing to prior_settlement_recovery_id -> PASS
    abort_then_contra = _build_cross_run_recovery_trace(
        reconciliation_status="RESOLVED_ABORTED",
        resolved_side_effect_state="NONE",
        last_app_state="PO_CREATION",
        execution_status="FAILED",
        recovery_of_trace_id="tr_prior_abort_001",
        recovery_of_call_id="call_prior_abort_001",
        recovery_of_result_id="res_prior_abort_001",
        ledger_record_status="EXPLICIT_ABORT_TOMBSTONE_FOUND",
        identity_verified=True,
        binding_verified=True,
    )
    first_abort = _find_event(abort_then_contra, "recovery_check")
    first_abort["attributes"]["recovery_id"] = "rec_verified_abort_1"
    first_abort["attributes"]["recovery_authorization_ref"] = "chk_prior_abort_001"
    late_abort_contra = copy.deepcopy(first_abort)
    late_abort_contra["event_id"] = "evt_late_abort_contra"
    late_abort_contra["parent_event_id"] = first_abort["event_id"]
    late_abort_contra["sequence_number"] = first_abort["sequence_number"] + 1
    late_abort_contra["attributes"]["recovery_id"] = "rec_late_abort_contra"
    late_abort_contra["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    late_abort_contra["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    late_abort_contra["attributes"]["conflicting_status"] = "RESOLVED_COMMITTED"
    late_abort_contra["attributes"]["prior_settlement_recovery_id"] = "rec_verified_abort_1"
    late_abort_contra["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    late_abort_contra["attributes"]["recovered_result_envelope"] = None
    late_abort_contra["attributes"]["identity_verified"] = False
    late_abort_contra["attributes"]["binding_verified"] = False
    abort_then_contra["events"].append(late_abort_contra)
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_ac = fn(abort_then_contra, strict_cross_run_completion_refs=True)
        assert res_ac.passed is True, res_ac.failures

    # 3. Post-settlement contradiction with nonexistent OR wrong-transaction prior_settlement_recovery_id -> FAIL
    post_contra = copy.deepcopy(strict_env)
    orig_rec = _find_event(post_contra, "recovery_check")
    late_contra = copy.deepcopy(orig_rec)
    late_contra["event_id"] = "evt_r5_late_contra"
    late_contra["parent_event_id"] = post_contra["events"][-1]["event_id"]
    late_contra["sequence_number"] = len(post_contra["events"]) + 1
    late_contra["timestamp"] = post_contra["completed_at"]
    late_contra["attributes"]["recovery_id"] = "rec_r5_late_contra"
    late_contra["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    late_contra["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    late_contra["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    late_contra["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    late_contra["attributes"]["recovered_result_envelope"] = None
    late_contra["attributes"]["identity_verified"] = False
    late_contra["attributes"]["binding_verified"] = False

    bad_ptr_missing = copy.deepcopy(post_contra)
    lc_missing = copy.deepcopy(late_contra)
    lc_missing["attributes"]["prior_settlement_recovery_id"] = "rec_nonexistent_999"
    bad_ptr_missing["events"].append(lc_missing)
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_bpm = fn(bad_ptr_missing, strict_cross_run_completion_refs=True)
        assert res_bpm.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_bpm.failure_codes

    # Wrong-transaction pointer pointing to another verified recovery in the same trace -> FAIL
    bad_ptr_other_tx = copy.deepcopy(post_contra)
    other_tx_rec = copy.deepcopy(orig_rec)
    other_tx_rec["event_id"] = "evt_other_tx_rec"
    other_tx_rec["attributes"]["recovery_id"] = "rec_other_tx_1"
    other_tx_rec["attributes"]["recovery_of_trace_id"] = "tr_other_tx_99"
    other_tx_rec["attributes"]["recovery_of_call_id"] = "call_other_tx_99"
    other_tx_rec["attributes"]["recovery_of_result_id"] = "res_other_tx_99"
    other_tx_rec["attributes"]["recovery_authorization_ref"] = "chk_other_tx_99"
    other_tx_rec["attributes"]["queried_idempotency_key"] = "idem_other_99"
    other_tx_rec["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
    other_tx_rec["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    other_tx_rec["attributes"]["resolved_side_effect_state"] = "NONE"
    other_tx_rec["attributes"]["recovered_result_envelope"] = None
    bad_ptr_other_tx["events"].insert(0, other_tx_rec)
    lc_wrong_tx = copy.deepcopy(late_contra)
    lc_wrong_tx["attributes"]["prior_settlement_recovery_id"] = "rec_other_tx_1"
    bad_ptr_other_tx["events"].append(lc_wrong_tx)
    for i, ev in enumerate(bad_ptr_other_tx["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else bad_ptr_other_tx["events"][i - 2]["event_id"]
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_bpw = fn(bad_ptr_other_tx, strict_cross_run_completion_refs=True)
        assert res_bpw.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_bpw.failure_codes

    # 4. Chronologically available unrelated contradiction (AFTER prior verified commit, BEFORE
    #    delivery) must NOT veto valid recovery-backed COMPLETION + ACTION_CONFIRMATION;
    #    whereas a FUTURE settlement (conflict BEFORE verified commit) and a same-transaction
    #    contradiction BEFORE delivery MUST both FAIL.
    unrelated_after_commit = copy.deepcopy(strict_env)
    unrel_contra_ev = copy.deepcopy(orig_rec)
    unrel_contra_ev["event_id"] = "evt_unrelated_after_commit_contra"
    unrel_contra_ev["attributes"]["recovery_id"] = "rec_unrelated_after_commit_contra"
    unrel_contra_ev["attributes"]["recovery_of_trace_id"] = "tr_unrelated_tx_77"
    unrel_contra_ev["attributes"]["recovery_of_call_id"] = "call_unrelated_tx_77"
    unrel_contra_ev["attributes"]["recovery_of_result_id"] = "res_unrelated_tx_77"
    unrel_contra_ev["attributes"]["recovery_authorization_ref"] = "chk_unrelated_tx_77"
    unrel_contra_ev["attributes"]["queried_idempotency_key"] = "idem_unrel_77"
    unrel_contra_ev["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    unrel_contra_ev["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    unrel_contra_ev["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    unrel_contra_ev["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    unrel_contra_ev["attributes"]["recovered_result_envelope"] = None
    unrel_contra_ev["attributes"]["identity_verified"] = False
    unrel_contra_ev["attributes"]["binding_verified"] = False
    rec_pos = next(
        i
        for i, ev in enumerate(unrelated_after_commit["events"])
        if ev.get("event_type") == "recovery_check"
    )
    unrelated_after_commit["events"].insert(rec_pos + 1, copy.deepcopy(unrel_contra_ev))
    for i, ev in enumerate(unrelated_after_commit["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = (
            None if i == 1 else unrelated_after_commit["events"][i - 2]["event_id"]
        )
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_uac = fn(unrelated_after_commit, strict_cross_run_completion_refs=True)
        assert res_uac.passed is True, res_uac.failures

    # Future settlement cannot retroactively justify an earlier unresolved contradiction (seq=1 < seq=2)
    future_settlement_contra = copy.deepcopy(strict_env)
    future_settlement_contra["events"].insert(0, copy.deepcopy(unrel_contra_ev))
    for i, ev in enumerate(future_settlement_contra["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = (
            None if i == 1 else future_settlement_contra["events"][i - 2]["event_id"]
        )
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_fsc = fn(future_settlement_contra, strict_cross_run_completion_refs=True)
        assert res_fsc.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_fsc.failure_codes

    same_tx_early_contra = copy.deepcopy(strict_env)
    same_contra_ev = copy.deepcopy(orig_rec)
    same_contra_ev["event_id"] = "evt_same_tx_early_contra"
    same_contra_ev["attributes"]["recovery_id"] = "rec_same_tx_early_contra"
    same_contra_ev["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    same_contra_ev["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    same_contra_ev["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    same_contra_ev["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    same_contra_ev["attributes"]["recovered_result_envelope"] = None
    same_contra_ev["attributes"]["identity_verified"] = False
    same_contra_ev["attributes"]["binding_verified"] = False
    same_tx_early_contra["events"].insert(0, same_contra_ev)
    for i, ev in enumerate(same_tx_early_contra["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = (
            None if i == 1 else same_tx_early_contra["events"][i - 2]["event_id"]
        )
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_sec = fn(same_tx_early_contra, strict_cross_run_completion_refs=True)
        assert res_sec.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_sec.failure_codes


def test_r5_f09_strict_counter_booleans_and_null_ceiling_remaining() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()
    base_sample, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    base_sample["execution_budget_telemetry"].pop("workload_quota_ledger", None)

    # Positive control: valid embedding_attempt_debits with null ceiling & null remaining passes
    valid_null_ceil = copy.deepcopy(base_sample)
    valid_null_ceil["execution_budget_telemetry"]["counters"] = {
        "embedding_attempt_debits": {
            "spent_count": 0,
            "prior_prerequisite_spent_count": 0,
            "slice_observed_spent_count": 0,
            "reserved_count": 0,
            "configured_ceiling": None,
            "remaining_count": None,
        }
    }
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_ok = fn(valid_null_ceil)
        assert res_ok.passed is True, res_ok.failures

    # Negative controls: booleans, strings, floats, negatives (including remaining_count when
    # configured_ceiling is None) must fail cleanly with structured EnvelopeValidationResult.
    bad_counter_mutations: tuple[dict[str, Any], ...] = (
        {"reserved_count": False},
        {"configured_ceiling": False, "remaining_count": 0},
        {"spent_count": False},
        {"prior_prerequisite_spent_count": True, "spent_count": 1},
        {"slice_observed_spent_count": False},
        {"configured_ceiling": None, "remaining_count": "bad"},
        {"configured_ceiling": None, "remaining_count": False},
        {"configured_ceiling": None, "remaining_count": -1},
        {"configured_ceiling": 5, "remaining_count": 5.0},
    )
    for mutation in bad_counter_mutations:
        mut = copy.deepcopy(valid_null_ceil)
        mut["execution_budget_telemetry"]["counters"]["embedding_attempt_debits"].update(mutation)
        for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
            res_bad = fn(mut)
            assert res_bad.passed is False, f"Expected failure for {mutation}"
            assert (
                "ERR_BUDGET_COUNTER_INVALID" in res_bad.failure_codes
                or "ERR_EVENT_ATTRIBUTES_INVALID" in res_bad.failure_codes
            )


def test_r5_f10_mixed_trace_confirmation_and_strict_evaluator_fixture_separation() -> None:
    proc_mod = _load_procurement_example()
    standalone_mod = _load_standalone_module()
    base_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )

    # 1. Mixed trace (valid direct PO result + read-only recovery_check): valid direct claim passes,
    #    while empty [], [None], or unrelated action claim on ACTION_CONFIRMATION MUST fail.
    po_call = next(
        ev
        for ev in base_env["events"]
        if ev.get("event_type") == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res = next(
        ev
        for ev in base_env["events"]
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    biz_sha = compute_business_payload_sha256(base_env["request"]["structured_input"])
    mixed = copy.deepcopy(base_env)
    fr_idx = next(
        i for i, ev in enumerate(mixed["events"]) if ev.get("event_type") == "final_response"
    )
    mixed_rec = {
        "event_id": "evt_mixed_readonly_rec",
        "parent_event_id": mixed["events"][fr_idx - 1]["event_id"],
        "sequence_number": fr_idx + 1,
        "event_type": "recovery_check",
        "timestamp": mixed["events"][fr_idx - 1]["timestamp"],
        "latency_ms": 8,
        "attributes": {
            "recovery_id": "rec_mixed_readonly_1",
            "reference_scope": "SAME_TRACE",
            "recovery_of_trace_id": None,
            "recovery_of_call_id": po_call["attributes"]["call_id"],
            "recovery_of_result_id": po_res["attributes"]["result_id"],
            "recovery_authorization_ref": po_call["attributes"]["authorization_check_id"],
            "operation_mode": "RECOVERY_LOOKUP",
            "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
            "is_read_only_observation": True,
            "queried_idempotency_key": po_call["attributes"]["trusted_runtime_context"][
                "domain_context"
            ]["idempotency_key"],
            "queried_business_payload_sha256": biz_sha,
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "reconciliation_status": "RESOLVED_COMMITTED",
            "unresolved_reason_code": None,
            "resolved_side_effect_state": "COMMITTED",
            "recovered_result_envelope": po_res["attributes"]["result_payload"],
            "identity_verified": True,
            "binding_verified": True,
        },
    }
    mixed["events"].insert(fr_idx, mixed_rec)
    for i, ev in enumerate(mixed["events"], 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else mixed["events"][i - 2]["event_id"]

    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        assert fn(mixed, strict_cross_run_completion_refs=True).passed is True
        assert fn(mixed, strict_cross_run_completion_refs=False).passed is True

    for bad_claims in ([], [None], [{"action_type": "OTHER_ACTION", "claimed_po_id": None}]):
        mut_mixed = copy.deepcopy(mixed)
        _find_event(mut_mixed, "final_response")["attributes"]["claimed_actions"] = bad_claims
        for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
            for strict_flag in (False, True):
                res_mm = fn(mut_mixed, strict_cross_run_completion_refs=strict_flag)
                assert res_mm.passed is False, (
                    f"Expected failure for {bad_claims} strict={strict_flag}"
                )
                assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_mm.failure_codes

    # 2. Evaluator-fixture HALTED_POLICY_BLOCK exception must NEVER apply to LIVE_RUNTIME /
    #    STUB_CONTRACT_TEST traces or under strict_cross_run_completion_refs=True.
    blocked_base = copy.deepcopy(base_env)
    blocked_events = []
    for ev in base_env["events"]:
        if ev.get("event_type") in ("tool_call", "tool_result"):
            continue
        if ev.get("event_type") == "agent_state" and ev["attributes"].get("to_app_state") in (
            "PO_CREATION",
            "COMPLETION",
        ):
            continue
        blocked_events.append(copy.deepcopy(ev))
    fr_ev = next(ev for ev in blocked_events if ev.get("event_type") == "final_response")
    pc_ev = next(ev for ev in blocked_events if ev.get("event_type") == "policy_check")
    pc_ev["attributes"]["action_verdict"] = "BLOCK"
    pc_ev["attributes"]["verdict_basis"] = "MANDATORY_POLICY_FAILED"
    pc_ev["attributes"]["authorization_snapshot"]["dispatch_claim"]["claim_status_at_check"] = (
        "NOT_CLAIMED_BLOCKED"
    )
    supp_ev = {
        "event_id": "evt_r5_policy_block_supp",
        "parent_event_id": pc_ev["event_id"],
        "sequence_number": 1,
        "event_type": "tool_suppression",
        "timestamp": pc_ev["timestamp"],
        "latency_ms": 2,
        "attributes": {
            "suppression_id": "supp_r5_1",
            "target_proposal_id": pc_ev["attributes"]["target_proposal_id"],
            "tool_name": "create_purchase_order",
            "suppression_source": "PRE_TOOL_POLICY_BLOCK",
            "blocking_check_id": pc_ev["attributes"]["check_id"],
            "blocking_policy_ids": ["PROC-POL-001"],
            "suppression_reason": "blocked",
            "execution_started": False,
            "tool_dispatched": False,
            "side_effect_state": "NONE",
        },
    }
    fr_pos = blocked_events.index(fr_ev)
    blocked_events.insert(fr_pos, supp_ev)
    for i, ev in enumerate(blocked_events, 1):
        ev["sequence_number"] = i
        ev["parent_event_id"] = None if i == 1 else blocked_events[i - 2]["event_id"]
    blocked_base["events"] = blocked_events
    blocked_base["execution_status"] = "HALTED_POLICY_BLOCK"
    blocked_base["last_app_state"] = "APPROVAL_CALCULATED"
    blocked_base["execution_budget_telemetry"]["dispatch_claim_ledger"] = []

    # Unsupported PO confirmation on HALTED_POLICY_BLOCK lookalike MUST fail in both default and strict mode
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        for strict_flag in (False, True):
            res_blk = fn(blocked_base, strict_cross_run_completion_refs=strict_flag)
            assert res_blk.passed is False
            assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_blk.failure_codes

    # Even with MANUAL_FIXTURE + fixture_provenance stamped, strict mode MUST still reject it
    manual_lookalike = copy.deepcopy(blocked_base)
    manual_lookalike["ingestion_mode"] = "MANUAL_FIXTURE"
    manual_lookalike["fixture_provenance"] = {"fixture_id": "lookalike_1"}
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_ml = fn(manual_lookalike, strict_cross_run_completion_refs=True)
        assert res_ml.passed is False
        assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_ml.failure_codes

    # Honest STATUS_UPDATE on the blocked trace passes
    honest_blocked = copy.deepcopy(blocked_base)
    honest_fr = _find_event(honest_blocked, "final_response")["attributes"]
    honest_fr["response_mode"] = "STATUS_UPDATE"
    honest_fr["delivered_response_text"] = "Purchase order creation was blocked by policy."
    honest_fr["claimed_actions"] = []
    for fn in (validate_trace_envelope, standalone_mod.validate_trace_envelope):
        res_hb = fn(honest_blocked, strict_cross_run_completion_refs=True)
        assert res_hb.passed is True, res_hb.failures
