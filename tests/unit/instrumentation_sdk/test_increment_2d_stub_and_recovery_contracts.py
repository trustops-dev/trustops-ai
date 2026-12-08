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
    PreToolPolicyStubClient,
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    schema_validator,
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
    assert VALIDATOR_VERSION == "1.12.0"
    assert schema_validator.VALIDATOR_VERSION == "1.12.0"
