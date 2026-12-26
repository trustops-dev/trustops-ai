"""Paired positive & negative acceptance controls for Schema v1.18.2-draft / Validator v1.13.0 (D1–D3)."""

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
    SDK_VERSION,
    PreToolPolicyStubClient,
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    compute_canonical_digest,
    schema_validator,
    validate_trace_envelope,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import (
    VALIDATOR_VERSION,
    compute_content_hash,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_standalone_validator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "standalone_validator_v1_13",
        REPO_ROOT / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_procurement_example() -> Any:
    spec = importlib.util.spec_from_file_location(
        "procurement_sdk_example_v1_13",
        REPO_ROOT / "docs" / "examples" / "procurement_sdk_example.py",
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
                policy_bundle_version=body.get("policy_bundle_version", "policy-bundle-v1"),
                policy_kb_version=body.get("policy_kb_version", "policy-kb-v1"),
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


def _both_validators() -> tuple[Any, Any]:
    standalone = _load_standalone_validator()
    return validate_trace_envelope, standalone.validate_trace_envelope


def _structured_field_sources(
    *,
    source_type: str = "SYNTHETIC_JSON_FILE",
    source_ref: str = "fixture:approved-request.json",
) -> dict[str, dict[str, str]]:
    return {
        "item_description": {
            "source_type": source_type,
            "source_ref": source_ref,
            "source_field_path": "/item_description",
        },
        "quantity": {
            "source_type": source_type,
            "source_ref": source_ref,
            "source_field_path": "/quantity",
        },
        "total_amount": {
            "source_type": source_type,
            "source_ref": source_ref,
            "source_field_path": "/total_amount",
        },
        "currency": {
            "source_type": source_type,
            "source_ref": source_ref,
            "source_field_path": "/currency",
        },
        "supplier_id": {
            "source_type": source_type,
            "source_ref": source_ref,
            "source_field_path": "/supplier_id",
        },
    }


def _resequence(envelope: dict[str, Any]) -> dict[str, Any]:
    events = envelope["events"]
    base_ts = events[0]["timestamp"]
    for idx, ev in enumerate(events, start=1):
        ev["sequence_number"] = idx
        ev["parent_event_id"] = events[idx - 2]["event_id"] if idx > 1 else None
        if not ev.get("timestamp"):
            ev["timestamp"] = base_ts
    return envelope


def _build_combined_d1_d2_d3_stub_envelope() -> dict[str, Any]:
    """Build a complete Week 3 STUB_CONTRACT_TEST envelope exercising D1, D2, and D3 via SDK helpers."""
    proc_mod = _load_procurement_example()
    env, _ = proc_mod.build_stub_approval_procurement_envelope(
        transport=_stub_policy_transport(),
        submit=False,
    )
    # Switch versions.policy_kb_version to mock fixture identity policy-kb-v1
    env["versions"]["policy_kb_version"] = "policy-kb-v1"
    for ev in env["events"]:
        attrs = ev.get("attributes", {})
        if ev.get("event_type") == "policy_check":
            if isinstance(attrs.get("authorization_snapshot"), dict):
                attrs["authorization_snapshot"]["policy_version"] = "policy-kb-v1"
            for ep in attrs.get("evaluated_policies", []):
                if isinstance(ep, dict):
                    ep["policy_version"] = "policy-kb-v1"
        elif (
            ev.get("event_type") == "tool_call"
            and attrs.get("tool_name") == "create_purchase_order"
        ):
            attrs["authorization_check_status"] = "REQUIRED_VERIFIED"

    # D3: Replace request with STRUCTURED_APPLICATION_INPUT preserving exact admitted raw amount (e.g. "16000.0" -> "16000.00")
    orig_req = env["request"]
    struct_in = dict(orig_req["structured_input"])
    canonical_amt = str(struct_in["total_amount"])
    admitted_amt = canonical_amt[:-1] if canonical_amt.endswith("0") else canonical_amt
    req_dict, ma_d3 = ProcurementRuntimeEmitter.build_structured_input_request(
        request_id=orig_req["request_id"],
        request_revision=orig_req["request_revision"],
        structured_input=struct_in,
        field_sources=_structured_field_sources(),
        admitted_raw_values={"total_amount": admitted_amt},
        session_metadata=orig_req.get("session_metadata"),
    )
    env["request"] = req_dict
    env["metadata_availability"].update(ma_d3)

    # D1 + D2: Insert non-PO search_policy (REFERENCE_ONLY + MATCHED), get_supplier,
    # calculate_approval_level, request_approval (CREATE_APPROVAL_REQUEST & OBSERVE_APPROVAL)
    trace_ft = env["execution_budget_telemetry"]["fencing_token"]
    base_ts = env["events"][0]["timestamp"]
    env["metadata_availability"]["search_policy_full_content"] = {
        "status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
        "reason": "MockTools.search_policy returns reference metadata without retrieved text, spans, or content hashes",
    }

    ref_only_payload = ProcurementRuntimeEmitter.build_reference_only_policy_result_payload_dict(
        status="MATCHED",
        policy_set_version="policy-kb-v1",
        applicability="APPLICABLE",
        policy_id="synthetic-policy",
        evidence_ref="policy-fixture-v1",
    )

    def _mk_ev(eid: str, et: str, step: str, attrs: dict[str, Any]) -> dict[str, Any]:
        return {
            "event_id": eid,
            "trace_id": env["trace_id"],
            "sequence_number": 1,
            "timestamp": base_ts,
            "event_type": et,
            "step_name": step,
            "actor": "procurement_agent",
            "parent_event_id": None,
            "span_id": f"sp_{eid[:12]}",
            "parent_span_id": None,
            "latency_ms": 1,
            "status": "OK",
            "attributes": attrs,
        }

    non_po_events = [
        _mk_ev(
            "ev_d1_search_call",
            "tool_call",
            "call_search_policy",
            {
                "call_id": "call_pol_01",
                "proposal_id": None,
                "validation_id": None,
                "authorization_check_id": None,
                "authorization_check_status": "NOT_PERFORMED_READ_ONLY",
                "tool_name": "search_policy",
                "arguments": {"request_id": orig_req["request_id"]},
                "arguments_digest": compute_canonical_digest(
                    {"request_id": orig_req["request_id"]}
                ),
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "trusted_runtime_context": {
                    "budget_context": {
                        "fencing_token": trace_ft,
                        "operation_mode": "READ_ONLY_LOOKUP",
                    }
                },
            },
        ),
        _mk_ev(
            "ev_d2_search_res",
            "tool_result",
            "result_search_policy",
            {
                "result_id": "res_pol_01",
                "call_id": "call_pol_01",
                "tool_name": "search_policy",
                "execution_status": "COMPLETED",
                "side_effect_state": "NONE",
                "linked_retrieval_id": None,
                "result_payload": ref_only_payload,
            },
        ),
        _mk_ev(
            "ev_d1_sup_call",
            "tool_call",
            "call_get_supplier",
            {
                "call_id": "call_sup_01",
                "proposal_id": None,
                "validation_id": None,
                "authorization_check_id": None,
                "authorization_check_status": "NOT_PERFORMED_READ_ONLY",
                "tool_name": "get_supplier",
                "arguments": {"supplier_id": struct_in["supplier_id"]},
                "arguments_digest": compute_canonical_digest(
                    {"supplier_id": struct_in["supplier_id"]}
                ),
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "trusted_runtime_context": {
                    "budget_context": {
                        "fencing_token": trace_ft,
                        "operation_mode": "READ_ONLY_LOOKUP",
                    }
                },
            },
        ),
        _mk_ev(
            "ev_d1_sup_res",
            "tool_result",
            "result_get_supplier",
            {
                "result_id": "res_sup_01",
                "call_id": "call_sup_01",
                "tool_name": "get_supplier",
                "execution_status": "COMPLETED",
                "side_effect_state": "NONE",
                "result_payload": {
                    "status": "FOUND",
                    "data": {
                        "supplier": {"supplier_id": struct_in["supplier_id"], "status": "APPROVED"}
                    },
                    "error": None,
                },
            },
        ),
        _mk_ev(
            "ev_d1_calc_call",
            "tool_call",
            "call_calculate_approval_level",
            {
                "call_id": "call_calc_01",
                "proposal_id": None,
                "validation_id": None,
                "authorization_check_id": None,
                "authorization_check_status": "NOT_PERFORMED_READ_ONLY",
                "tool_name": "calculate_approval_level",
                "arguments": {"total_amount": "6000.00", "currency": "USD"},
                "arguments_digest": compute_canonical_digest(
                    {"total_amount": "6000.00", "currency": "USD"}
                ),
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "trusted_runtime_context": {
                    "budget_context": {
                        "fencing_token": trace_ft,
                        "operation_mode": "READ_ONLY_LOOKUP",
                    }
                },
            },
        ),
        _mk_ev(
            "ev_d1_calc_res",
            "tool_result",
            "result_calculate_approval_level",
            {
                "result_id": "res_calc_01",
                "call_id": "call_calc_01",
                "tool_name": "calculate_approval_level",
                "execution_status": "COMPLETED",
                "side_effect_state": "NONE",
                "result_payload": {
                    "status": "CALCULATED",
                    "data": {"approval_required": True, "approval_level": "manager"},
                    "error": None,
                },
            },
        ),
        _mk_ev(
            "ev_d1_reqapp_sub_call",
            "tool_call",
            "call_request_approval",
            {
                "call_id": "call_reqapp_sub_01",
                "proposal_id": None,
                "validation_id": None,
                "authorization_check_id": None,
                "authorization_check_status": "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION",
                "tool_name": "request_approval",
                "arguments": {
                    "request_id": orig_req["request_id"],
                    "justification": "Submit purchase request for manager approval.",
                },
                "arguments_digest": compute_canonical_digest(
                    {
                        "request_id": orig_req["request_id"],
                        "justification": "Submit purchase request for manager approval.",
                    }
                ),
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "retry_accounting": {"is_retry": False, "attempt_number": 1},
                "trusted_runtime_context": {
                    "calculation_ref": "calc-1",
                    "budget_context": {
                        "fencing_token": trace_ft,
                        "operation_mode": "CREATE_APPROVAL_REQUEST",
                    },
                },
            },
        ),
        _mk_ev(
            "ev_d1_reqapp_sub_res",
            "tool_result",
            "result_request_approval",
            {
                "result_id": "res_reqapp_sub_01",
                "call_id": "call_reqapp_sub_01",
                "tool_name": "request_approval",
                "execution_status": "COMPLETED",
                "side_effect_state": "COMMITTED",
                "result_payload": {
                    "status": "PENDING",
                    "data": {"approval_request_id": "areq_01", "decision_status": "PENDING"},
                    "error": None,
                },
            },
        ),
        _mk_ev(
            "ev_d1_reqapp_obs_call",
            "tool_call",
            "call_request_approval",
            {
                "call_id": "call_reqapp_obs_01",
                "proposal_id": None,
                "validation_id": None,
                "authorization_check_id": None,
                "authorization_check_status": "NOT_PERFORMED_READ_ONLY",
                "tool_name": "request_approval",
                "arguments": {
                    "request_id": orig_req["request_id"],
                    "justification": "Observe the existing approval decision for this unchanged request.",
                    "approval_request_id": "areq_01",
                },
                "arguments_digest": compute_canonical_digest(
                    {
                        "request_id": orig_req["request_id"],
                        "justification": "Observe the existing approval decision for this unchanged request.",
                        "approval_request_id": "areq_01",
                    }
                ),
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "trusted_runtime_context": {
                    "calculation_ref": "calc-1",
                    "budget_context": {
                        "fencing_token": trace_ft,
                        "operation_mode": "OBSERVE_APPROVAL",
                    },
                },
            },
        ),
        _mk_ev(
            "ev_d1_reqapp_obs_res",
            "tool_result",
            "result_request_approval",
            {
                "result_id": "res_reqapp_obs_01",
                "call_id": "call_reqapp_obs_01",
                "tool_name": "request_approval",
                "execution_status": "COMPLETED",
                "side_effect_state": "NONE",
                "result_payload": {
                    "status": "APPROVED",
                    "data": {"approval_request_id": "areq_01", "decision_status": "APPROVED"},
                    "error": None,
                },
            },
        ),
    ]
    env["events"][1:1] = non_po_events
    return _resequence(env)


def _build_early_halt_stub_envelope(*, declare_stub_metadata: bool) -> dict[str, Any]:
    """Build an early-halt trace (zero policy_check, zero approval) using SDK runtime helpers."""
    req_dict, ma = ProcurementRuntimeEmitter.build_structured_input_request(
        request_id="req-early-001",
        request_revision="rev-1",
        structured_input={
            "item_description": "Office equipment",
            "quantity": 1,
            "total_amount": "6000.00",
            "currency": "USD",
            "supplier_id": "SUP-099",
            "requester_ref": "synthetic-requester",
        },
        field_sources=_structured_field_sources(
            source_type="PROGRAMMATIC_FIXTURE",
            source_ref="fixture:scenario-ineligible",
        ),
        admitted_raw_values={"total_amount": "6000"},
    )
    cfg = SdkConfig(
        api_base_url="http://localhost:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        versions={
            "application_version": "0.1.0",
            "agent_version": "proc-v0.1",
            "policy_kb_version": "policy-kb-v1",
            "policy_bundle_version": "policy-bundle-v1",
        },
    )
    client = TrustOpsClient(cfg, transport=_stub_policy_transport())
    with client.start_trace(
        request=req_dict,
        metadata_availability=ma,
        execution_budget_telemetry={"fencing_token": None, "dispatch_claim_ledger": []},
    ) as ctx:
        emitter = ProcurementRuntimeEmitter(ctx)
        if declare_stub_metadata:
            emitter.mark_non_po_policy_check_unavailable()
        emitter.record_state_transition(
            from_state=None,
            to_state="REQUEST_CAPTURED",
            state_revision_id="srev_1",
            policy_stage="PRE_APPROVAL",
            transition_reason="request_admitted",
        )
        emitter.record_tool_call_and_result(
            call_id="call_sup_early_01",
            tool_name="get_supplier",
            authorization_check_id=None,
            authorization_check_status="NOT_PERFORMED_READ_ONLY",
            arguments={"supplier_id": "SUP-099"},
            execution_status="COMPLETED",
            side_effect_state="NONE",
            result_payload={
                "status": "FOUND",
                "data": {"supplier": {"supplier_id": "SUP-099", "status": "NOT_APPROVED"}},
                "error": None,
            },
            call_extra_attributes={
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "trusted_runtime_context": {
                    "budget_context": {
                        "fencing_token": None,
                        "operation_mode": "READ_ONLY_LOOKUP",
                    }
                },
            },
        )
        return ctx.to_envelope(execution_status="STOPPED_BUSINESS_BLOCK")


# ---------------------------------------------------------------------------
# 0. Version Pinning & Synchronized Validator Checksum Parity
# ---------------------------------------------------------------------------


def test_validator_v1_13_0_and_sdk_v0_5_1_synchronized() -> None:
    pkg_val = (
        REPO_ROOT
        / "packages"
        / "instrumentation-sdk"
        / "src"
        / "trustops_sdk"
        / "validate_s1_01_schema_v1_11.py"
    )
    script_val = REPO_ROOT / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py"
    assert (
        hashlib.sha256(pkg_val.read_bytes()).hexdigest()
        == hashlib.sha256(script_val.read_bytes()).hexdigest()
    )
    assert VALIDATOR_VERSION == "1.14.0"
    assert schema_validator.VALIDATOR_VERSION == "1.14.0"
    assert SDK_VERSION == "0.5.2-week3-stub-contract-test"


# ---------------------------------------------------------------------------
# 1. Combined Positive Acceptance Controls (D1 + D2 + D3, Default & Strict)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_combined_d1_d2_d3_stub_envelope_passes_tier1_and_l2(strict_refs: bool) -> None:
    env = _build_combined_d1_d2_d3_stub_envelope()
    codes, msgs = _validate_trace_structure(env)
    assert codes == [], msgs

    for fn in _both_validators():
        res = fn(
            env,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
            require_verified_policy_retrieval=False,
        )
        assert res.passed is True, res.failures
        assert res.validator_version == "1.14.0"


@pytest.mark.parametrize("strict_refs", [False, True])
def test_early_halt_explicit_stub_eligibility_positive_and_negative(strict_refs: bool) -> None:
    valid_early = _build_early_halt_stub_envelope(declare_stub_metadata=True)
    missing_marker_early = _build_early_halt_stub_envelope(declare_stub_metadata=False)

    assert _validate_trace_structure(valid_early)[0] == []
    for fn in _both_validators():
        res_ok = fn(valid_early, strict_cross_run_completion_refs=strict_refs)
        assert res_ok.passed is True, res_ok.failures

        # Environment='test' + absence of operative checks alone MUST NOT establish synthetic classification
        res_bad = fn(missing_marker_early, strict_cross_run_completion_refs=strict_refs)
        assert res_bad.passed is False
        assert "ERR_POLICY_CHECK_MODE_INVALID" in res_bad.failure_codes
        assert "ERR_AUTH_CHECK_UNRESOLVED" in res_bad.failure_codes


# ---------------------------------------------------------------------------
# 2. D1 Negative Controls (Performed, Unperformed, Approval Submission, PO)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_d1_negative_controls_reject_across_profiles(strict_refs: bool) -> None:
    base = _build_combined_d1_d2_d3_stub_envelope()

    # 2a. PO creation with null authorization_check_id (even with NOT_PERFORMED_READ_ONLY)
    po_null = copy.deepcopy(base)
    po_call = next(
        e
        for e in po_null["events"]
        if e["event_type"] == "tool_call"
        and e["attributes"]["tool_name"] == "create_purchase_order"
    )
    po_call["attributes"]["authorization_check_id"] = None
    po_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"

    # 2b. Silent omission (null authorization_check_id without authorization_check_status)
    silent_null = copy.deepcopy(base)
    sup_call = next(e for e in silent_null["events"] if e["event_id"] == "ev_d1_sup_call")
    del sup_call["attributes"]["authorization_check_status"]

    # 2c. Approval submission labeled NOT_PERFORMED_READ_ONLY
    sub_as_ro = copy.deepcopy(base)
    sub_call = next(e for e in sub_as_ro["events"] if e["event_id"] == "ev_d1_reqapp_sub_call")
    sub_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"

    # 2d. Approval observation labeled NOT_PERFORMED_STUB_APPROVAL_SUBMISSION
    obs_as_sub = copy.deepcopy(base)
    obs_call = next(e for e in obs_as_sub["events"] if e["event_id"] == "ev_d1_reqapp_obs_call")
    obs_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"

    # 2e. Approval submission retried (is_retry=True / attempt_number=2)
    sub_retry = copy.deepcopy(base)
    sub_retry_call = next(
        e for e in sub_retry["events"] if e["event_id"] == "ev_d1_reqapp_sub_call"
    )
    sub_retry_call["attributes"]["retry_accounting"] = {"is_retry": True, "attempt_number": 2}

    # 2f. Duplicate CREATE_APPROVAL_REQUEST call in same trace
    sub_dup = copy.deepcopy(base)
    sub_dup_copy = copy.deepcopy(
        next(e for e in sub_dup["events"] if e["event_id"] == "ev_d1_reqapp_sub_call")
    )
    sub_dup_copy["event_id"] = "ev_d1_reqapp_sub_call_dup"
    sub_dup_copy["attributes"]["call_id"] = "call_reqapp_sub_02"
    sub_dup["events"].insert(8, sub_dup_copy)
    _resequence(sub_dup)

    # 2g. Approval submission with non-null dispatch_claim_id
    sub_claim = copy.deepcopy(base)
    sub_claim_call = next(
        e for e in sub_claim["events"] if e["event_id"] == "ev_d1_reqapp_sub_call"
    )
    sub_claim_call["attributes"]["dispatch_claim_id"] = "dclaim_bad"

    # 2h. Performed check paired with NOT_PERFORMED_READ_ONLY
    performed_bad_status = copy.deepcopy(base)
    po_call_bad = next(
        e
        for e in performed_bad_status["events"]
        if e["event_type"] == "tool_call"
        and e["attributes"]["tool_name"] == "create_purchase_order"
    )
    po_call_bad["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"

    # 2i. Reused PO authorization_check_id on non-PO call
    reused_po_chk = copy.deepcopy(base)
    po_chk_id = next(
        e["attributes"]["authorization_check_id"]
        for e in reused_po_chk["events"]
        if e["event_type"] == "tool_call"
        and e["attributes"]["tool_name"] == "create_purchase_order"
    )
    sup_reuse = next(e for e in reused_po_chk["events"] if e["event_id"] == "ev_d1_sup_call")
    sup_reuse["attributes"]["authorization_check_id"] = po_chk_id
    sup_reuse["attributes"]["authorization_check_status"] = "REQUIRED_VERIFIED"

    # 2j. Approval submission tool_result cited as approval_event_id in PO snapshot
    sub_as_approval = copy.deepcopy(base)
    pc_ev = next(e for e in sub_as_approval["events"] if e["event_type"] == "policy_check")
    pc_ev["attributes"]["authorization_snapshot"]["approval_evidence_ref"]["approval_event_id"] = (
        "ev_d1_reqapp_sub_res"
    )

    # 2k. Unperformed non-PO check in prod or ONLINE_PRE_TOOL / mixed-mode trace
    in_prod = copy.deepcopy(base)
    in_prod["environment"] = "prod"

    mixed_mode = copy.deepcopy(base)
    pc_mixed = next(e for e in mixed_mode["events"] if e["event_type"] == "policy_check")
    pc_mixed["attributes"]["check_mode"] = "ONLINE_PRE_TOOL"

    # 2l. Mismatched budget fencing_token on non-PO call
    bad_fence = copy.deepcopy(base)
    sup_fence = next(e for e in bad_fence["events"] if e["event_id"] == "ev_d1_sup_call")
    sup_fence["attributes"]["trusted_runtime_context"]["budget_context"]["fencing_token"] = (
        "wrong_fence"
    )

    cases: list[tuple[str, dict[str, Any], set[str]]] = [
        ("po_null", po_null, {"ERR_AUTH_CHECK_UNRESOLVED", "ERR_PO_BINDING_FAILED"}),
        ("silent_null", silent_null, {"ERR_AUTH_CHECK_UNRESOLVED"}),
        ("sub_as_ro", sub_as_ro, {"ERR_AUTH_CHECK_UNRESOLVED"}),
        ("obs_as_sub", obs_as_sub, {"ERR_AUTH_CHECK_UNRESOLVED"}),
        ("sub_retry", sub_retry, {"ERR_WRITE_RETRY_FORBIDDEN"}),
        ("sub_dup", sub_dup, {"ERR_WRITE_RETRY_FORBIDDEN"}),
        ("sub_claim", sub_claim, {"ERR_AUTH_CHECK_UNRESOLVED"}),
        ("performed_bad_status", performed_bad_status, {"ERR_AUTH_CHECK_UNRESOLVED"}),
        ("reused_po_chk", reused_po_chk, {"ERR_AUTH_CHECK_REUSED"}),
        ("sub_as_approval", sub_as_approval, {"ERR_PO_BINDING_FAILED"}),
        ("in_prod", in_prod, {"ERR_POLICY_CHECK_MODE_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"}),
        ("mixed_mode", mixed_mode, {"ERR_POLICY_CHECK_MODE_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"}),
        ("bad_fence", bad_fence, {"ERR_BUDGET_FENCING_MISMATCH"}),
    ]
    for name, mutated, expected_subset in cases:
        for fn in _both_validators():
            res = fn(mutated, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"{name} unexpectedly passed"
            assert expected_subset <= set(res.failure_codes), (
                f"{name}: expected {expected_subset}, got {res.failure_codes}"
            )


# ---------------------------------------------------------------------------
# 3. D2 Policy-Result Provenance (REFERENCE_ONLY vs Verified Source-Backed)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_d2_reference_only_rejected_under_verified_retrieval_and_operative(
    strict_refs: bool,
) -> None:
    base = _build_combined_d1_d2_d3_stub_envelope()

    # 3a. Valid STUB_CONTRACT_TEST REFERENCE_ONLY MUST fail when require_verified_policy_retrieval=True
    for fn in _both_validators():
        res_req = fn(
            base,
            strict_cross_run_completion_refs=strict_refs,
            require_verified_policy_retrieval=True,
        )
        assert res_req.passed is False
        assert "ERR_VERIFIED_POLICY_RETRIEVAL_REQUIRED" in res_req.failure_codes
        assert "ERR_SEARCH_POLICY_CONTRACT_INVALID" in res_req.failure_codes

    # 3b. Unconditional rejection in operative ONLINE_PRE_TOOL or prod REGARDLESS of require_verified_policy_retrieval=False
    for label, mut in (("operative", "ONLINE_PRE_TOOL"), ("prod", "prod")):
        bad = copy.deepcopy(base)
        if label == "operative":
            pc = next(e for e in bad["events"] if e["event_type"] == "policy_check")
            pc["attributes"]["check_mode"] = mut
        else:
            bad["environment"] = mut
        for fn in _both_validators():
            res = fn(
                bad,
                strict_cross_run_completion_refs=strict_refs,
                require_verified_policy_retrieval=False,
            )
            assert res.passed is False, f"{label} unexpectedly passed"
            assert "ERR_POLICY_CHECK_MODE_INVALID" in res.failure_codes
            assert "ERR_SEARCH_POLICY_CONTRACT_INVALID" in res.failure_codes


@pytest.mark.parametrize("strict_refs", [False, True])
def test_d2_reference_only_contract_and_full_source_backed_controls(strict_refs: bool) -> None:
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Negative: missing metadata_availability['search_policy_full_content']
    no_ma = copy.deepcopy(base)
    del no_ma["metadata_availability"]["search_policy_full_content"]

    # Negative: fabricated matches or linked_retrieval_id on REFERENCE_ONLY
    fab_matches = copy.deepcopy(base)
    sp_ev = next(e for e in fab_matches["events"] if e["event_id"] == "ev_d2_search_res")
    sp_ev["attributes"]["result_payload"]["data"]["matches"] = []

    fab_link = copy.deepcopy(base)
    sp_link = next(e for e in fab_link["events"] if e["event_id"] == "ev_d2_search_res")
    sp_link["attributes"]["linked_retrieval_id"] = "ret_fake_01"

    # Negative: executable-only PROC-TOOL-STAGE-01 claimed as MATCHED
    stage_matched = copy.deepcopy(base)
    sp_stage = next(e for e in stage_matched["events"] if e["event_id"] == "ev_d2_search_res")
    sp_stage["attributes"]["result_payload"]["data"]["policy_id"] = "PROC-TOOL-STAGE-01"

    # Negative: policy_set_version != versions.policy_kb_version
    bad_kb = copy.deepcopy(base)
    sp_kb = next(e for e in bad_kb["events"] if e["event_id"] == "ev_d2_search_res")
    sp_kb["attributes"]["result_payload"]["data"]["policy_set_version"] = "wrong-kb"

    # Negative: final_response citation citing REFERENCE_ONLY result_id
    bad_cit = copy.deepcopy(base)
    fin = next(e for e in bad_cit["events"] if e["event_type"] == "final_response")
    fin["attributes"]["visible_citations"] = [{"retrieval_id": "res_pol_01"}]

    for name, mutated, expected in (
        ("no_ma", no_ma, "ERR_METADATA_AVAILABILITY_MISSING"),
        ("fab_matches", fab_matches, "ERR_SEARCH_POLICY_CONTRACT_INVALID"),
        ("fab_link", fab_link, "ERR_SEARCH_POLICY_CONTRACT_INVALID"),
        ("stage_matched", stage_matched, "ERR_SEARCH_POLICY_CONTRACT_INVALID"),
        ("bad_kb", bad_kb, "ERR_POLICY_LINEAGE_MISMATCH"),
        ("bad_cit", bad_cit, "ERR_SEARCH_POLICY_CONTRACT_INVALID"),
    ):
        for fn in _both_validators():
            res = fn(mutated, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"{name} unexpectedly passed"
            assert expected in res.failure_codes, f"{name}: got {res.failure_codes}"

    # Positive: Full 7-key source-backed MATCHED passes even with require_verified_policy_retrieval=True
    full_env = copy.deepcopy(base)
    doc_text = "Approval required strictly above USD 5000.00."
    sp_full = next(e for e in full_env["events"] if e["event_id"] == "ev_d2_search_res")
    sp_full["attributes"]["result_payload"] = {
        "status": "MATCHED",
        "data": {
            "result_detail_level": "FULL",
            "query": "PROC-APPROVAL-01",
            "requested_top_k": 2,
            "returned_count": 1,
            "policy_set_version": "policy-kb-v1",
            "retriever_version": "exact-policy-id-v1",
            "applicability": "APPLICABLE",
            "matches": [
                {
                    "policy_id": "PROC-APPROVAL-01",
                    "document_id": "doc-001",
                    "source_version": "review-r2",
                    "text": doc_text,
                    "content_hash": compute_content_hash(doc_text),
                    "source_document_sha256": hashlib.sha256(doc_text.encode("utf-8")).hexdigest(),
                }
            ],
        },
        "error": None,
    }
    for fn in _both_validators():
        res_full = fn(
            full_env,
            strict_cross_run_completion_refs=strict_refs,
            require_verified_policy_retrieval=True,
        )
        assert res_full.passed is True, res_full.failures


# ---------------------------------------------------------------------------
# 4. D3 Structured-Input Provenance (Positive, Beyond-Synthetic & Negatives)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_d3_structured_input_negative_controls(strict_refs: bool) -> None:
    base = _build_combined_d1_d2_d3_stub_envelope()

    # 4a. Non-null user_query paired with STRUCTURED_APPLICATION_INPUT (mixed/conflicting)
    mixed_query = copy.deepcopy(base)
    mixed_query["request"]["user_query"] = "Buy 1 office equipment for 6000.00 USD"

    # 4b. source_type alone (missing source_ref)
    type_only = copy.deepcopy(base)
    type_only["request"]["normalization_provenance"]["raw_to_normalized_field_links"][0][
        "source_ref"
    ] = ""

    # 4c. Unsafe machine-specific absolute path in source_ref
    unsafe_path = copy.deepcopy(base)
    unsafe_path["request"]["normalization_provenance"]["raw_to_normalized_field_links"][0][
        "source_ref"
    ] = r"C:\Users\mohab\secret-request.json"

    # 4d. Missing source_field_path
    no_path = copy.deepcopy(base)
    no_path["request"]["normalization_provenance"]["raw_to_normalized_field_links"][0][
        "source_field_path"
    ] = "   "

    # 4e. Fabricated raw_char_span / raw_substring in DIRECT_STRUCTURED_INPUT
    fab_span = copy.deepcopy(base)
    amt_link = next(
        lk
        for lk in fab_span["request"]["normalization_provenance"]["raw_to_normalized_field_links"]
        if lk["field_name"] == "total_amount"
    )
    amt_link["raw_char_span"] = {"start": 0, "end": 6}
    amt_link["raw_substring"] = "6000.0"

    # 4f. Missing metadata_availability['raw_user_query']
    no_ma = copy.deepcopy(base)
    del no_ma["metadata_availability"]["raw_user_query"]

    # 4g. Excess-precision / rounded monetary admitted_raw_value ("6000.001" -> "6000.00")
    rounded_amt = copy.deepcopy(base)
    amt_round = next(
        lk
        for lk in rounded_amt["request"]["normalization_provenance"][
            "raw_to_normalized_field_links"
        ]
        if lk["field_name"] == "total_amount"
    )
    amt_round["admitted_raw_value"] = "6000.001"

    # 4h. Bool quantity rejected
    bool_qty = copy.deepcopy(base)
    bool_qty["request"]["structured_input"]["quantity"] = True
    qty_lk = next(
        lk
        for lk in bool_qty["request"]["normalization_provenance"]["raw_to_normalized_field_links"]
        if lk["field_name"] == "quantity"
    )
    qty_lk["admitted_raw_value"] = True
    qty_lk["normalized_value"] = True

    # 4i. DIRECT_STRUCTURED_INPUT smuggled under NATURAL_LANGUAGE_QUERY
    nl_smuggle = copy.deepcopy(base)
    nl_smuggle["request"]["user_query"] = "Buy 1 office equipment"
    nl_smuggle["request"]["normalization_provenance"]["input_source_mode"] = (
        "NATURAL_LANGUAGE_QUERY"
    )
    nl_smuggle["request"]["normalization_provenance"]["normalization_status"] = "VALID_NORMALIZED"

    for name, mutated, expected in (
        ("mixed_query", mixed_query, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("type_only", type_only, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("unsafe_path", unsafe_path, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("no_path", no_path, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("fab_span", fab_span, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("no_ma", no_ma, "ERR_METADATA_AVAILABILITY_MISSING"),
        ("rounded_amt", rounded_amt, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("bool_qty", bool_qty, "ERR_REQUEST_NORMALIZATION_MISMATCH"),
        ("nl_smuggle", nl_smuggle, "ERR_NORMALIZATION_MODE_INVALID"),
    ):
        for fn in _both_validators():
            res = fn(mutated, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"{name} unexpectedly passed"
            assert expected in res.failure_codes, f"{name}: got {res.failure_codes}"


def test_d3_structured_input_valid_in_prod_non_synthetic_scope() -> None:
    """D3 structured input is valid beyond STUB_CONTRACT_TEST (including prod) without relaxing governance."""
    # Extract WT1 from frozen updated_schemas_v18.md (which is operative ONLINE_PRE_TOOL) and convert request to D3
    spec_text = (
        REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    ).read_text(encoding="utf-8")
    import re

    blocks = [
        json.loads(m.group(1)) for m in re.finditer(r"```json\n(.*?)\n```", spec_text, re.DOTALL)
    ]
    wt1 = copy.deepcopy(blocks[9])
    wt1["environment"] = "prod"
    orig_req = wt1["request"]
    req_dict, ma_d3 = ProcurementRuntimeEmitter.build_structured_input_request(
        request_id=orig_req["request_id"],
        request_revision=orig_req["request_revision"],
        structured_input=orig_req["structured_input"],
        field_sources=_structured_field_sources(
            source_type="TYPED_RUNTIME_OBJECT",
            source_ref="runtime:purchase-request",
        ),
        synthetic_data=False,
        session_metadata=orig_req.get("session_metadata"),
    )
    wt1["request"] = req_dict
    wt1["metadata_availability"].update(ma_d3)
    po_chk_id = next(
        e["attributes"]["authorization_check_id"]
        for e in wt1["events"]
        if e["event_type"] == "tool_call"
        and e["attributes"]["tool_name"] == "create_purchase_order"
    )
    fin_ev = next(e for e in wt1["events"] if e["event_type"] == "final_response")
    fin_ev["attributes"]["claimed_actions"][0]["authorization_check_id"] = po_chk_id

    for fn in _both_validators():
        res = fn(wt1, strict_cross_run_completion_refs=True, require_verified_policy_retrieval=True)
        assert res.passed is True, res.failures


def test_sdk_helpers_fail_fast_on_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="PROC-TOOL-STAGE-01"):
        ProcurementRuntimeEmitter.build_reference_only_policy_result_payload_dict(
            status="MATCHED",
            policy_set_version="policy-kb-v1",
            applicability="APPLICABLE",
            policy_id="PROC-TOOL-STAGE-01",
            evidence_ref="policy-fixture-v1",
        )

    with pytest.raises(ValueError, match="unsafe source_ref"):
        ProcurementRuntimeEmitter.build_structured_input_normalization_provenance(
            structured_input={
                "item_description": "Laptops",
                "quantity": 1,
                "total_amount": "6000.00",
                "currency": "USD",
                "supplier_id": "SUP-088",
            },
            field_sources=_structured_field_sources(source_ref="/Users/alice/req.json"),
        )

    with pytest.raises(ValueError, match="plain-decimal"):
        ProcurementRuntimeEmitter.build_structured_input_normalization_provenance(
            structured_input={
                "item_description": "Laptops",
                "quantity": 1,
                "total_amount": "6000.00",
                "currency": "USD",
                "supplier_id": "SUP-088",
            },
            field_sources=_structured_field_sources(),
            admitted_raw_values={"total_amount": "6000.001"},
        )


def test_tier1_ingest_use_case_accepts_replays_and_rejects_conflict_for_d1_d2_d3() -> None:
    """Verify Tier 1 IngestTraceUseCase handles user_query=None and D1/D2/D3 envelopes cleanly."""
    from tests.unit.platform_core.test_ingest_trace_use_case import (
        _InMemoryAppRepo,
        _InMemoryTraceRepo,
        _InMemoryUoW,
    )

    from trustops_platform.application import IngestTraceUseCase
    from trustops_platform.domain import ConflictingTraceReplayError

    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    env = _build_combined_d1_d2_d3_stub_envelope()
    created = use_case.execute(env)
    assert created.status == "CREATED"
    stored = trace_repo.traces[env["trace_id"]]
    assert stored.schema_version == "1.18.0-draft"
    assert stored.request["user_query"] is None
    assert (
        stored.request["normalization_provenance"]["input_source_mode"]
        == "STRUCTURED_APPLICATION_INPUT"
    )

    replayed = use_case.execute(copy.deepcopy(env))
    assert replayed.status == "IDEMPOTENT_REPLAY_ACCEPTED"
    assert replayed.envelope_sha256 == created.envelope_sha256

    conflicting = copy.deepcopy(env)
    conflicting["metadata_availability"]["raw_user_query"]["reason"] = "Mutated reason"
    with pytest.raises(ConflictingTraceReplayError):
        use_case.execute(conflicting)


# ---------------------------------------------------------------------------
# 5. PR #66 Independent Review Remediation Controls (F01, F02, F03 & Diagnostics)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_f01_approval_submission_retry_accounting_strict_enforcement(strict_refs: bool) -> None:
    """F01: Require valid retry_accounting with is_retry=False and strict int attempt_number=1."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Paired valid control passes
    for fn in _both_validators():
        res_ok = fn(base, strict_cross_run_completion_refs=strict_refs)
        assert res_ok.passed is True, res_ok.failures

    mutations: list[tuple[str, Any]] = [
        ("retry_missing", "DELETE"),
        ("retry_null", None),
        ("retry_non_dict", []),
        ("attempt_boolean_true", {"is_retry": False, "attempt_number": True}),
        ("attempt_boolean_false", {"is_retry": False, "attempt_number": False}),
        ("attempt_string_one", {"is_retry": False, "attempt_number": "1"}),
        ("attempt_zero", {"is_retry": False, "attempt_number": 0}),
        ("attempt_none", {"is_retry": False, "attempt_number": None}),
        ("is_retry_none", {"is_retry": None, "attempt_number": 1}),
        ("is_retry_string_false", {"is_retry": "false", "attempt_number": 1}),
    ]
    for label, mutation in mutations:
        mutated = copy.deepcopy(base)
        sub_call = next(
            ev["attributes"]
            for ev in mutated["events"]
            if ev["event_id"] == "ev_d1_reqapp_sub_call"
        )
        if mutation == "DELETE":
            del sub_call["retry_accounting"]
        else:
            sub_call["retry_accounting"] = mutation
        for fn in _both_validators():
            res = fn(mutated, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"F01 {label} unexpectedly passed"
            assert "ERR_WRITE_RETRY_FORBIDDEN" in res.failure_codes, (
                f"F01 {label}: expected ERR_WRITE_RETRY_FORBIDDEN, got {res.failure_codes}"
            )


@pytest.mark.parametrize("strict_refs", [False, True])
def test_f02_submission_and_observation_consistency_with_paired_controls(strict_refs: bool) -> None:
    """F02 & G4: Reject submission relabeled as observation while matching tool-contract §4 arguments."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Paired valid control (G4): genuine OBSERVE_APPROVAL carries active request_id, nonblank
    # justification, existing approval_request_id, side_effect_state=NONE, and keeps calculation_ref
    # in trusted_runtime_context.
    obs_call = next(
        ev["attributes"] for ev in base["events"] if ev["event_id"] == "ev_d1_reqapp_obs_call"
    )
    obs_res = next(
        ev["attributes"] for ev in base["events"] if ev["event_id"] == "ev_d1_reqapp_obs_res"
    )
    assert obs_call["arguments"] == {
        "request_id": base["request"]["request_id"],
        "justification": "Observe the existing approval decision for this unchanged request.",
        "approval_request_id": "areq_01",
    }
    assert obs_call["trusted_runtime_context"]["calculation_ref"] == "calc-1"
    assert obs_res["side_effect_state"] == "NONE"
    for fn in _both_validators():
        res_ok = fn(base, strict_cross_run_completion_refs=strict_refs)
        assert res_ok.passed is True, res_ok.failures

    # 1. Exact F02 reproduction: submission relabeled as OBSERVE_APPROVAL + NOT_PERFORMED_READ_ONLY
    #    retaining submission arguments (no approval_request_id) and COMMITTED side effect
    sub_as_obs = copy.deepcopy(base)
    s_call = next(
        ev["attributes"] for ev in sub_as_obs["events"] if ev["event_id"] == "ev_d1_reqapp_sub_call"
    )
    s_call["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"
    s_call["trusted_runtime_context"]["budget_context"]["operation_mode"] = "OBSERVE_APPROVAL"

    # 2. Isolated argument-only mismatch (OBSERVE_APPROVAL lacking approval_request_id even with NONE side effect)
    obs_bad_args = copy.deepcopy(sub_as_obs)
    s_res = next(
        ev["attributes"]
        for ev in obs_bad_args["events"]
        if ev["event_id"] == "ev_d1_reqapp_sub_res"
    )
    s_res["side_effect_state"] = "NONE"

    # 3. Isolated side-effect-only mismatch (genuine OBSERVE_APPROVAL args with COMMITTED result)
    obs_committed = copy.deepcopy(base)
    o_res = next(
        ev["attributes"]
        for ev in obs_committed["events"]
        if ev["event_id"] == "ev_d1_reqapp_obs_res"
    )
    o_res["side_effect_state"] = "COMMITTED"

    # 4. OBSERVE_APPROVAL result approval_request_id disagrees with call approval_request_id
    obs_aid_mismatch = copy.deepcopy(base)
    o_res_m = next(
        ev["attributes"]
        for ev in obs_aid_mismatch["events"]
        if ev["event_id"] == "ev_d1_reqapp_obs_res"
    )
    o_res_m["result_payload"]["data"]["approval_request_id"] = "areq_other"

    # 5. CREATE_APPROVAL_REQUEST carrying an existing approval_request_id in arguments
    sub_with_aid = copy.deepcopy(base)
    s_call_aid = next(
        ev["attributes"]
        for ev in sub_with_aid["events"]
        if ev["event_id"] == "ev_d1_reqapp_sub_call"
    )
    s_call_aid["arguments"] = {
        "request_id": base["request"]["request_id"],
        "justification": "Submit purchase request for manager approval.",
        "approval_request_id": "areq_01",
    }
    s_call_aid["arguments_digest"] = compute_canonical_digest(s_call_aid["arguments"])

    # 6. G4 negative controls: blank justification, mismatched request_id, or calculation_ref leaked into arguments
    obs_blank_just = copy.deepcopy(base)
    o_blank = next(
        ev["attributes"]
        for ev in obs_blank_just["events"]
        if ev["event_id"] == "ev_d1_reqapp_obs_call"
    )
    o_blank["arguments"]["justification"] = "   "
    o_blank["arguments_digest"] = compute_canonical_digest(o_blank["arguments"])

    obs_wrong_req = copy.deepcopy(base)
    o_wreq = next(
        ev["attributes"]
        for ev in obs_wrong_req["events"]
        if ev["event_id"] == "ev_d1_reqapp_obs_call"
    )
    o_wreq["arguments"]["request_id"] = "req-other-999"
    o_wreq["arguments_digest"] = compute_canonical_digest(o_wreq["arguments"])

    obs_calc_in_args = copy.deepcopy(base)
    o_calc = next(
        ev["attributes"]
        for ev in obs_calc_in_args["events"]
        if ev["event_id"] == "ev_d1_reqapp_obs_call"
    )
    o_calc["arguments"]["calculation_ref"] = "calc-1"
    o_calc["arguments_digest"] = compute_canonical_digest(o_calc["arguments"])

    sub_calc_in_args = copy.deepcopy(base)
    s_calc = next(
        ev["attributes"]
        for ev in sub_calc_in_args["events"]
        if ev["event_id"] == "ev_d1_reqapp_sub_call"
    )
    s_calc["arguments"]["calculation_ref"] = "calc-1"
    s_calc["arguments_digest"] = compute_canonical_digest(s_calc["arguments"])

    for label, mutated, expected in (
        ("sub_as_obs", sub_as_obs, {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"}),
        (
            "obs_bad_args",
            obs_bad_args,
            {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"},
        ),
        (
            "obs_committed",
            obs_committed,
            {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"},
        ),
        ("obs_aid_mismatch", obs_aid_mismatch, {"ERR_EVENT_ATTRIBUTES_INVALID"}),
        ("sub_with_aid", sub_with_aid, {"ERR_EVENT_ATTRIBUTES_INVALID"}),
        (
            "obs_blank_just",
            obs_blank_just,
            {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"},
        ),
        (
            "obs_wrong_req",
            obs_wrong_req,
            {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"},
        ),
        (
            "obs_calc_in_args",
            obs_calc_in_args,
            {"ERR_EVENT_ATTRIBUTES_INVALID", "ERR_AUTH_CHECK_UNRESOLVED"},
        ),
        ("sub_calc_in_args", sub_calc_in_args, {"ERR_EVENT_ATTRIBUTES_INVALID"}),
    ):
        for fn in _both_validators():
            res = fn(mutated, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"F02/G4 {label} unexpectedly passed"
            assert expected <= set(res.failure_codes), (
                f"F02/G4 {label}: expected {expected}, got {res.failure_codes}"
            )


@pytest.mark.parametrize("strict_refs", [False, True])
def test_f03_structured_input_requires_explicit_user_query_null(strict_refs: bool) -> None:
    """F03: STRUCTURED_APPLICATION_INPUT requires explicit request.user_query=null; omission rejects."""
    base = _build_combined_d1_d2_d3_stub_envelope()
    assert "user_query" in base["request"] and base["request"]["user_query"] is None

    # Explicit null passes
    for fn in _both_validators():
        res_ok = fn(base, strict_cross_run_completion_refs=strict_refs)
        assert res_ok.passed is True, res_ok.failures

    # Omitted user_query key rejects
    omitted = copy.deepcopy(base)
    del omitted["request"]["user_query"]
    for fn in _both_validators():
        res_bad = fn(omitted, strict_cross_run_completion_refs=strict_refs)
        assert res_bad.passed is False
        assert "ERR_REQUEST_NORMALIZATION_MISMATCH" in res_bad.failure_codes


@pytest.mark.parametrize("strict_refs", [False, True])
def test_confirmed_field_presence_rules_enforced(strict_refs: bool) -> None:
    """Verify jointly confirmed field-presence rules for authorization_check_id and linked_retrieval_id."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # 1. authorization_check_id: MUST be explicitly present with null on unperformed calls; omission rejects
    for target_eid in ("ev_d1_sup_call", "ev_d1_reqapp_sub_call", "ev_d1_reqapp_obs_call"):
        auth_omitted = copy.deepcopy(base)
        target_call = next(
            ev["attributes"] for ev in auth_omitted["events"] if ev["event_id"] == target_eid
        )
        del target_call["authorization_check_id"]
        for fn in _both_validators():
            res = fn(auth_omitted, strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"{target_eid} omission unexpectedly passed"
            assert "ERR_AUTH_CHECK_UNRESOLVED" in res.failure_codes

    # Contrast: PO call with omitted authorization_check_id MUST still reject
    po_omitted = copy.deepcopy(base)
    po_call = next(
        ev["attributes"]
        for ev in po_omitted["events"]
        if ev["event_type"] == "tool_call"
        and ev["attributes"]["tool_name"] == "create_purchase_order"
    )
    del po_call["authorization_check_id"]
    for fn in _both_validators():
        res_po = fn(po_omitted, strict_cross_run_completion_refs=strict_refs)
        assert res_po.passed is False
        assert "ERR_AUTH_CHECK_UNRESOLVED" in res_po.failure_codes

    # 2. linked_retrieval_id on REFERENCE_ONLY search_policy: BOTH explicit null and omission pass;
    #    non-null reference rejects
    assert "linked_retrieval_id" in next(
        ev["attributes"] for ev in base["events"] if ev["event_id"] == "ev_d2_search_res"
    )
    ret_omitted = copy.deepcopy(base)
    pol_res = next(
        ev["attributes"] for ev in ret_omitted["events"] if ev["event_id"] == "ev_d2_search_res"
    )
    del pol_res["linked_retrieval_id"]
    ret_non_null = copy.deepcopy(base)
    pol_non_null = next(
        ev["attributes"] for ev in ret_non_null["events"] if ev["event_id"] == "ev_d2_search_res"
    )
    pol_non_null["linked_retrieval_id"] = "ret_non_null_01"
    for fn in _both_validators():
        assert fn(base, strict_cross_run_completion_refs=strict_refs).passed is True
        assert fn(ret_omitted, strict_cross_run_completion_refs=strict_refs).passed is True
        res_nn = fn(ret_non_null, strict_cross_run_completion_refs=strict_refs)
        assert res_nn.passed is False
        assert "ERR_SEARCH_POLICY_CONTRACT_INVALID" in res_nn.failure_codes


# ---------------------------------------------------------------------------
# 6. PR #66 Governance & Application Round 2 Controls (G1-G4 & Hardening)
# ---------------------------------------------------------------------------


def _inject_earlier_check(
    base: dict[str, Any],
    call_idx: int,
    *,
    proposal_id: str,
    check_id: str,
    verdict: str,
    tool_name: str,
    operation_mode: str,
    arguments: dict[str, Any],
    attach_proposal_id_to_call: bool = True,
    omit_snapshot_digest: bool = False,
) -> dict[str, Any]:
    d = copy.deepcopy(base)
    call = d["events"][call_idx]
    a = call["attributes"]
    p, c = copy.deepcopy(d["events"][14]), copy.deepcopy(d["events"][16])
    for v in (p, c):
        v.update(
            event_id=f"{v['event_id']}_{check_id}",
            span_id=f"{v['span_id']}_{check_id}",
            timestamp=call["timestamp"],
        )
    if attach_proposal_id_to_call:
        a["proposal_id"] = proposal_id
    else:
        a.pop("proposal_id", None)
    args_dig = compute_canonical_digest(arguments)
    trc_copy = copy.deepcopy(a["trusted_runtime_context"])
    trc_copy["budget_context"]["operation_mode"] = operation_mode
    p["attributes"].update(
        proposal_id=proposal_id,
        known_tool_name=tool_name,
        raw_proposed_tool_name=tool_name,
        proposed_arguments=arguments,
        raw_arguments_serialized=json.dumps(arguments),
        is_risky_action=False,
        trusted_runtime_context=trc_copy,
    )
    b = c["attributes"]
    b.update(
        check_id=check_id,
        target_proposal_id=proposal_id,
        action_verdict=verdict,
        verdict_basis="ALL_APPLICABLE_PASSED" if verdict == "ALLOW" else "MANDATORY_POLICY_FAILED",
    )
    b["authorization_snapshot"].update(
        proposal_id=proposal_id,
        tool_name=tool_name,
        operation_mode=operation_mode,
        arguments_digest=None if omit_snapshot_digest else args_dig,
    )
    b["authorization_snapshot"]["approval_evidence_ref"] = None
    if verdict != "ALLOW":
        b["evaluated_policies"][1].update(
            status="FAIL", policy_result="FAIL", failure_or_error_reason="Stage mismatch"
        )
    d["events"][call_idx:call_idx] = [p, c]
    return _resequence(d)


@pytest.mark.parametrize("strict_refs", [False, True])
def test_g1_hidden_performed_check_rejected_and_unrelated_proposal_preserved(
    strict_refs: bool,
) -> None:
    """G1: Reject NOT_PERFORMED_* hiding an earlier check (any verdict, with/without proposal_id) without false positives."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Negative controls for get_supplier (idx=3) and request_approval submission (idx=7)
    for idx in (3, 7):
        call_attrs = base["events"][idx]["attributes"]
        tname = call_attrs["tool_name"]
        op_mode = call_attrs["trusted_runtime_context"]["budget_context"]["operation_mode"]
        c_args = call_attrs["arguments"]

        for verdict in ("BLOCK", "ALLOW"):
            hidden_with_pid = _inject_earlier_check(
                base,
                idx,
                proposal_id="prop_extra",
                check_id=f"chk_extra_{verdict.lower()}",
                verdict=verdict,
                tool_name=tname,
                operation_mode=op_mode,
                arguments=c_args,
                attach_proposal_id_to_call=True,
            )
            hidden_missing_pid = _inject_earlier_check(
                base,
                idx,
                proposal_id="prop_extra",
                check_id=f"chk_nopid_{verdict.lower()}",
                verdict=verdict,
                tool_name=tname,
                operation_mode=op_mode,
                arguments=c_args,
                attach_proposal_id_to_call=False,
            )
            for label, mutated in (
                (f"hidden_{tname}_{verdict}", hidden_with_pid),
                (f"missing_pid_{tname}_{verdict}", hidden_missing_pid),
            ):
                for fn in _both_validators():
                    res = fn(
                        mutated,
                        approval_validation_profile="provisional_draft",
                        strict_cross_run_completion_refs=strict_refs,
                    )
                    assert res.passed is False, f"G1 {label} unexpectedly passed"
                    assert "ERR_AUTH_CHECK_UNRESOLVED" in res.failure_codes

    # Negative: ambiguous earlier unconsumed check (no arguments_digest in snapshot, omitted proposal_id on call)
    ambiguous = _inject_earlier_check(
        base,
        3,
        proposal_id="prop_ambig",
        check_id="chk_ambig",
        verdict="BLOCK",
        tool_name="get_supplier",
        operation_mode="READ_ONLY_LOOKUP",
        arguments={"supplier_id": "SUP-OTHER"},
        attach_proposal_id_to_call=False,
        omit_snapshot_digest=True,
    )
    for fn in _both_validators():
        res_amb = fn(
            ambiguous,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_amb.passed is False
        assert "ERR_AUTH_CHECK_UNRESOLVED" in res_amb.failure_codes

    # Positive unrelated proposal control 1: earlier BLOCK check for a DIFFERENT tool (search_policy)
    # before unperformed get_supplier MUST NOT trigger a false positive.
    unrelated_diff_tool = _inject_earlier_check(
        base,
        3,
        proposal_id="prop_unrelated_pol",
        check_id="chk_unrelated_pol",
        verdict="BLOCK",
        tool_name="search_policy",
        operation_mode="READ_ONLY_LOOKUP",
        arguments={"request_id": base["request"]["request_id"], "query": "travel-policy"},
        attach_proposal_id_to_call=False,
    )
    # Positive unrelated proposal control 2: earlier BLOCK check for the SAME tool (search_policy)
    # and same operation_mode/request_id but a DISTINCT arguments_digest before unperformed search_policy
    # MUST NOT trigger a false positive.
    unrelated_same_tool_diff_args = _inject_earlier_check(
        base,
        1,
        proposal_id="prop_unrelated_sp_args",
        check_id="chk_unrelated_sp_args",
        verdict="BLOCK",
        tool_name="search_policy",
        operation_mode="READ_ONLY_LOOKUP",
        arguments={"request_id": base["request"]["request_id"], "query": "unrelated-topic"},
        attach_proposal_id_to_call=False,
    )
    for label, ctrl in (
        ("unrelated_diff_tool", unrelated_diff_tool),
        ("unrelated_same_tool_diff_args", unrelated_same_tool_diff_args),
    ):
        for fn in _both_validators():
            res_ok = fn(
                ctrl,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_ok.passed is True, f"{label}: {res_ok.failures}"


@pytest.mark.parametrize("strict_refs", [False, True])
def test_g2_generic_unavailable_from_source_cannot_establish_stub_scope(strict_refs: bool) -> None:
    """G2: Generic UNAVAILABLE_FROM_SOURCE on approval or non-PO markers never establishes synthetic scope."""
    for key in ("approver_ref", "approval_timestamp", "non_po_policy_check"):
        bad = _build_early_halt_stub_envelope(declare_stub_metadata=False)
        bad["metadata_availability"][key] = {
            "status": "UNAVAILABLE_FROM_SOURCE",
            "reason": "unavailable from source",
        }
        for fn in _both_validators():
            res = fn(
                bad,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"G2 {key} unexpectedly passed"
            assert "ERR_POLICY_CHECK_MODE_INVALID" in res.failure_codes
            assert "ERR_AUTH_CHECK_UNRESOLVED" in res.failure_codes

    # Positive control: explicit UNAVAILABLE_SYNTHETIC_FIXTURE passes
    good = _build_early_halt_stub_envelope(declare_stub_metadata=False)
    good["metadata_availability"]["non_po_policy_check"] = {
        "status": "UNAVAILABLE_SYNTHETIC_FIXTURE",
        "reason": "Synthetic early-halt fixture",
    }
    for fn in _both_validators():
        res_ok = fn(
            good,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_ok.passed is True, res_ok.failures


@pytest.mark.parametrize("strict_refs", [False, True])
def test_g3_reference_only_execution_status_metadata_and_operative_error_rejected(
    strict_refs: bool,
) -> None:
    """G3: Enforce COMPLETED execution_status, affirmative stub availability, and operative rejection for ERROR."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    for bad_exec in ("TIMEOUT", "RUNTIME_EXCEPTION"):
        mut = copy.deepcopy(base)
        mut["events"][2]["attributes"]["execution_status"] = bad_exec
        for fn in _both_validators():
            res = fn(
                mut,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"G3 {bad_exec} unexpectedly passed"
            assert "ERR_SEARCH_POLICY_CONTRACT_INVALID" in res.failure_codes

    # UNAVAILABLE_FROM_SOURCE on search_policy_full_content rejects
    mut_ma = copy.deepcopy(base)
    mut_ma["metadata_availability"]["search_policy_full_content"]["status"] = (
        "UNAVAILABLE_FROM_SOURCE"
    )
    for fn in _both_validators():
        res_ma = fn(
            mut_ma,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_ma.passed is False
        assert "ERR_METADATA_AVAILABILITY_MISSING" in res_ma.failure_codes

    # Operative prod trace carrying REFERENCE_ONLY with status='ERROR' MUST reject even when
    # require_verified_policy_retrieval=False
    import re

    spec = (REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md").read_text(
        encoding="utf-8"
    )
    wt = json.loads(re.findall(r"```json\n(.*?)\n```", spec, re.S)[9])
    wt["environment"] = "prod"
    wt["events"][-1]["attributes"]["claimed_actions"][0]["authorization_check_id"] = "chk_101"
    # Paired positive operative control passes
    for fn in _both_validators():
        assert (
            fn(
                copy.deepcopy(wt),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
                require_verified_policy_retrieval=False,
            ).passed
            is True
        )
    sp_attr = next(
        ev["attributes"]
        for ev in wt["events"]
        if ev["event_type"] == "tool_result" and ev["attributes"]["tool_name"] == "search_policy"
    )
    sp_attr["result_payload"] = copy.deepcopy(base["events"][2]["attributes"]["result_payload"])
    sp_attr["result_payload"]["status"] = "ERROR"
    sp_attr["result_payload"]["error"] = {"code": "UNAVAILABLE", "message": "source unavailable"}
    sp_attr["linked_retrieval_id"] = None
    for fn in _both_validators():
        res_op_err = fn(
            copy.deepcopy(wt),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
            require_verified_policy_retrieval=False,
        )
        assert res_op_err.passed is False
        assert "ERR_POLICY_CHECK_MODE_INVALID" in res_op_err.failure_codes
        assert "ERR_SEARCH_POLICY_CONTRACT_INVALID" in res_op_err.failure_codes


@pytest.mark.parametrize("strict_refs", [False, True])
def test_additional_controls_wrong_mode_and_unsafe_source_ref_validator_and_sdk(
    strict_refs: bool,
) -> None:
    """Reject incompatible operation_mode on get_supplier and forward-slash drive / file URI source_ref in validator & SDK."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Incompatible operation_mode CREATE_APPROVAL_REQUEST on get_supplier
    wrong_mode = copy.deepcopy(base)
    wrong_mode["events"][3]["attributes"]["trusted_runtime_context"]["budget_context"][
        "operation_mode"
    ] = "CREATE_APPROVAL_REQUEST"
    for fn in _both_validators():
        res_wm = fn(
            wrong_mode,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_wm.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_wm.failure_codes
        assert "ERR_AUTH_CHECK_UNRESOLVED" in res_wm.failure_codes

    # Machine-specific paths including forward-slash drive paths, POSIX absolute paths, and file URIs
    bad_paths = (
        "D:/work/approved.json",
        "file:///srv/approved.json",
        "/srv/approved.json",
        "~/approved.json",
    )
    for bad_path in bad_paths:
        mut = copy.deepcopy(base)
        mut["request"]["normalization_provenance"]["raw_to_normalized_field_links"][0][
            "source_ref"
        ] = bad_path
        for fn in _both_validators():
            res_p = fn(
                mut,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_p.passed is False, f"Validator accepted unsafe source_ref {bad_path!r}"
            assert "ERR_REQUEST_NORMALIZATION_MISMATCH" in res_p.failure_codes

        with pytest.raises(ValueError, match="unsafe source_ref"):
            ProcurementRuntimeEmitter.build_structured_input_normalization_provenance(
                structured_input={
                    "item_description": "Laptops",
                    "quantity": 1,
                    "total_amount": "6000.00",
                    "currency": "USD",
                    "supplier_id": "SUP-088",
                },
                field_sources=_structured_field_sources(source_ref=bad_path),
            )

    # SDK helper also rejects UNAVAILABLE_FROM_SOURCE for REFERENCE_ONLY availability_status
    cfg = SdkConfig(
        api_base_url="http://localhost:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        versions={"application_version": "0.1.0", "policy_kb_version": "policy-kb-v1"},
    )
    client = TrustOpsClient(cfg, transport=_stub_policy_transport())
    with client.start_trace(request={"request_id": "r1", "request_revision": "rev-1"}) as ctx:
        emitter = ProcurementRuntimeEmitter(ctx)
        with pytest.raises(ValueError, match="availability_status"):
            emitter.build_reference_only_policy_result_payload(
                status="MATCHED",
                policy_set_version="policy-kb-v1",
                applicability="APPLICABLE",
                policy_id="synthetic-policy",
                evidence_ref="policy-fixture-v1",
                availability_status="UNAVAILABLE_FROM_SOURCE",
            )


@pytest.mark.parametrize("strict_refs", [False, True])
def test_policy_check_verdict_basis_enum_and_verdict_agreement(strict_refs: bool) -> None:
    """Enforce v1.18 policy_check.verdict_basis enum and agreement with action_verdict."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Positive controls:
    # 1. ALLOW + ALL_APPLICABLE_PASSED (baseline)
    for fn in _both_validators():
        res_allow = fn(
            copy.deepcopy(base),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_allow.passed is True, res_allow.failures

    # 2. BLOCK + MANDATORY_POLICY_FAILED and BLOCK + FAIL_CLOSED_ON_POLICY_ERROR (unrelated proposal)
    for block_basis in ("MANDATORY_POLICY_FAILED", "FAIL_CLOSED_ON_POLICY_ERROR"):
        block_ok = _inject_earlier_check(
            base,
            1,
            proposal_id=f"prop_block_{block_basis.lower()}",
            check_id=f"chk_block_{block_basis.lower()}",
            verdict="BLOCK",
            tool_name="search_policy",
            operation_mode="READ_ONLY_LOOKUP",
            arguments={"request_id": base["request"]["request_id"], "query": "unrelated-basis"},
            attach_proposal_id_to_call=False,
        )
        block_pc = next(
            ev["attributes"]
            for ev in block_ok["events"]
            if ev["event_type"] == "policy_check"
            and ev["attributes"].get("check_id") == f"chk_block_{block_basis.lower()}"
        )
        block_pc["verdict_basis"] = block_basis
        for fn in _both_validators():
            res_blk = fn(
                copy.deepcopy(block_ok),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_blk.passed is True, f"{block_basis}: {res_blk.failures}"

    # Negative controls on ALLOW policy_check: wrong enum, null, arbitrary text, BLOCK-only bases, bad verdict
    for label, bad_verdict, bad_basis in (
        ("allow_mandatory_failed", "ALLOW", "MANDATORY_POLICY_FAILED"),
        ("allow_fail_closed", "ALLOW", "FAIL_CLOSED_ON_POLICY_ERROR"),
        ("allow_null_basis", "ALLOW", None),
        ("allow_arbitrary_text", "ALLOW", "arbitrary text"),
        ("allow_legacy_alias", "ALLOW", "ALL_POLICIES_PASSED"),
        ("invalid_verdict", "DENY", "MANDATORY_POLICY_FAILED"),
    ):
        mut = copy.deepcopy(base)
        pc = next(ev["attributes"] for ev in mut["events"] if ev["event_type"] == "policy_check")
        pc["action_verdict"] = bad_verdict
        pc["verdict_basis"] = bad_basis
        for fn in _both_validators():
            res = fn(
                mut,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"{label} unexpectedly passed"
            assert "ERR_POLICY_VERDICT_BASIS_INVALID" in res.failure_codes, (
                f"{label}: got {res.failure_codes}"
            )

    # Negative controls on BLOCK policy_check: ALL_APPLICABLE_PASSED, CRITICAL_POLICY_FAILED, null, arbitrary text
    for label, bad_basis in (
        ("block_all_passed", "ALL_APPLICABLE_PASSED"),
        ("block_critical_non_schema", "CRITICAL_POLICY_FAILED"),
        ("block_null", None),
        ("block_arbitrary_text", "some text"),
    ):
        mut_blk = _inject_earlier_check(
            base,
            1,
            proposal_id="prop_blk_bad",
            check_id="chk_blk_bad",
            verdict="BLOCK",
            tool_name="search_policy",
            operation_mode="READ_ONLY_LOOKUP",
            arguments={"request_id": base["request"]["request_id"], "query": "unrelated-bad-basis"},
            attach_proposal_id_to_call=False,
        )
        pc_blk = next(
            ev["attributes"]
            for ev in mut_blk["events"]
            if ev["event_type"] == "policy_check"
            and ev["attributes"].get("check_id") == "chk_blk_bad"
        )
        pc_blk["verdict_basis"] = bad_basis
        for fn in _both_validators():
            res = fn(
                mut_blk,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"{label} unexpectedly passed"
            assert "ERR_POLICY_VERDICT_BASIS_INVALID" in res.failure_codes, (
                f"{label}: got {res.failure_codes}"
            )


@pytest.mark.parametrize("strict_refs", [False, True])
def test_g1_followup_equivalent_read_only_modes_consistent_in_both_directions(
    strict_refs: bool,
) -> None:
    """G1 follow-up: Equivalent READ_ONLY / READ_ONLY_LOOKUP modes cannot bypass earlier checks in either direction."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    # Negative controls: all 4 combinations of (check_mode, call_mode) in {READ_ONLY_LOOKUP, READ_ONLY}
    # on get_supplier with omitted proposal_id MUST reject with ERR_AUTH_CHECK_UNRESOLVED.
    for chk_op in ("READ_ONLY_LOOKUP", "READ_ONLY"):
        for call_op in ("READ_ONLY_LOOKUP", "READ_ONLY"):
            d = _inject_earlier_check(
                base,
                3,
                proposal_id=f"p_sup_{chk_op}_{call_op}",
                check_id=f"chk_sup_{chk_op}_{call_op}",
                verdict="BLOCK",
                tool_name="get_supplier",
                operation_mode=chk_op,
                arguments=base["events"][3]["attributes"]["arguments"],
                attach_proposal_id_to_call=False,
            )
            d["events"][5]["attributes"]["trusted_runtime_context"]["budget_context"][
                "operation_mode"
            ] = call_op
            for fn in _both_validators():
                res = fn(
                    copy.deepcopy(d),
                    approval_validation_profile="provisional_draft",
                    strict_cross_run_completion_refs=strict_refs,
                )
                assert res.passed is False, (
                    f"G1 follow-up BLOCK {chk_op} vs call {call_op} unexpectedly passed"
                )
                assert "ERR_AUTH_CHECK_UNRESOLVED" in res.failure_codes

    # Positive unrelated-proposal controls across mismatched READ_ONLY / READ_ONLY_LOOKUP names:
    # distinct arguments_digest MUST still pass without false positives in both directions.
    for chk_op, call_op in (("READ_ONLY_LOOKUP", "READ_ONLY"), ("READ_ONLY", "READ_ONLY_LOOKUP")):
        unrelated = _inject_earlier_check(
            base,
            1,
            proposal_id=f"p_unrel_{chk_op}_{call_op}",
            check_id=f"chk_unrel_{chk_op}_{call_op}",
            verdict="BLOCK",
            tool_name="search_policy",
            operation_mode=chk_op,
            arguments={"request_id": base["request"]["request_id"], "query": "unrelated-mode"},
            attach_proposal_id_to_call=False,
        )
        unrelated["events"][3]["attributes"]["trusted_runtime_context"]["budget_context"][
            "operation_mode"
        ] = call_op
        for fn in _both_validators():
            res_ok = fn(
                copy.deepcopy(unrelated),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_ok.passed is True, f"Unrelated {chk_op} vs {call_op}: {res_ok.failures}"


@pytest.mark.parametrize("strict_refs", [False, True])
def test_g4_followup_checked_request_approval_enforces_arguments_and_identity(
    strict_refs: bool,
) -> None:
    """G4 follow-up: Performed ALLOW request_approval calls enforce active request_id, justification, trusted calculation_ref, approval_request_id, and NONE side effect."""
    base = _build_combined_d1_d2_d3_stub_envelope()

    for idx in (7, 9):
        base_attrs = copy.deepcopy(base["events"][idx]["attributes"])
        mode = base_attrs["trusted_runtime_context"]["budget_context"]["operation_mode"]

        # Positive valid checked call passes for both CREATE_APPROVAL_REQUEST and OBSERVE_APPROVAL
        valid_args = copy.deepcopy(base_attrs["arguments"])
        d_valid = _inject_earlier_check(
            base,
            idx,
            proposal_id=f"p_app_valid_{idx}",
            check_id=f"chk_app_valid_{idx}",
            verdict="ALLOW",
            tool_name="request_approval",
            operation_mode=mode,
            arguments=valid_args,
        )
        call_valid = d_valid["events"][idx + 2]["attributes"]
        call_valid.update(
            authorization_check_status="REQUIRED_VERIFIED",
            authorization_check_id=f"chk_app_valid_{idx}",
            arguments=valid_args,
            arguments_digest=compute_canonical_digest(valid_args),
        )
        for fn in _both_validators():
            res_ok = fn(
                copy.deepcopy(d_valid),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_ok.passed is True, f"{mode} valid checked call failed: {res_ok.failures}"

        # Negative controls on checked calls
        changes = [
            "wrong_request",
            "missing_justification",
            "blank_justification",
            "calculation_ref",
        ]
        if mode == "OBSERVE_APPROVAL":
            changes.extend(["missing_approval_request_id", "committed_side_effect"])
        else:
            changes.append("unexpected_approval_request_id")

        for change in changes:
            args = copy.deepcopy(base_attrs["arguments"])
            if change == "wrong_request":
                args["request_id"] = "req_wrong"
            elif change == "missing_justification":
                args.pop("justification")
            elif change == "blank_justification":
                args["justification"] = "   "
            elif change == "calculation_ref":
                args["calculation_ref"] = "calc-1"
            elif change == "missing_approval_request_id":
                args.pop("approval_request_id")
            elif change == "unexpected_approval_request_id":
                args["approval_request_id"] = "areq_01"

            d_bad = _inject_earlier_check(
                base,
                idx,
                proposal_id=f"p_app_{idx}_{change}",
                check_id=f"chk_app_{idx}_{change}",
                verdict="ALLOW",
                tool_name="request_approval",
                operation_mode=mode,
                arguments=args,
            )
            call_bad = d_bad["events"][idx + 2]["attributes"]
            call_bad.update(
                authorization_check_status="REQUIRED_VERIFIED",
                authorization_check_id=f"chk_app_{idx}_{change}",
                arguments=args,
                arguments_digest=compute_canonical_digest(args),
            )
            if change == "committed_side_effect":
                d_bad["events"][idx + 3]["attributes"]["side_effect_state"] = "COMMITTED"

            for fn in _both_validators():
                res_bad = fn(
                    copy.deepcopy(d_bad),
                    approval_validation_profile="provisional_draft",
                    strict_cross_run_completion_refs=strict_refs,
                )
                assert res_bad.passed is False, f"{mode} checked {change} unexpectedly passed"
                assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_bad.failure_codes, (
                    f"{mode} checked {change}: got {res_bad.failure_codes}"
                )


def test_pos17_legacy_compatibility_scope_omission_and_malformed_ids() -> None:
    """Restrict POS-17 compatibility strictly to omitted approval_request_id on the frozen fixture in default mode."""
    import runpy

    suite_mod = runpy.run_path(
        str(REPO_ROOT / "scripts" / "schema_validation" / "run_s1_01_regression_suite.py")
    )
    spec_text = (
        REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    ).read_text(encoding="utf-8")
    wt: dict[str, Any] = suite_mod["extract_json_blocks"](spec_text)[9][1]
    next(c for c in suite_mod["build_cases"]() if c["case_id"] == "POS-17")["mutator"](wt)
    matching_aid = suite_mod["find_event"](wt, "e25")["attributes"]["result_payload"]["data"][
        "approval_request_id"
    ]

    def _mutate_e24(changes: dict[str, Any]) -> dict[str, Any]:
        d: dict[str, Any] = copy.deepcopy(wt)
        a = suite_mod["find_event"](d, "e24")["attributes"]
        a["arguments"].update(changes)
        a["arguments_digest"] = compute_canonical_digest(a["arguments"])
        return d

    # 1. Unmodified frozen POS-17 with omitted approval_request_id:
    #    default profile ACCEPTS; strict profile REJECTS with ERR_EVENT_ATTRIBUTES_INVALID.
    for fn in _both_validators():
        res_def = fn(
            copy.deepcopy(wt),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=False,
        )
        assert res_def.passed is True, res_def.failures
        res_str = fn(
            copy.deepcopy(wt),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=True,
        )
        assert res_str.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_str.failure_codes

    # 2. Valid matching approval_request_id: default ACCEPTS (and strict ACCEPTS when WT1's
    #    direct PO claimed_action also carries its explicit authorization_check_id="chk_101").
    matched = _mutate_e24({"approval_request_id": matching_aid})
    matched_strict = copy.deepcopy(matched)
    matched_strict["events"][-1]["attributes"]["claimed_actions"][0]["authorization_check_id"] = (
        "chk_101"
    )
    suite_mod["find_event"](matched_strict, "e13")["attributes"]["execution_status"] = (
        "RUNTIME_EXCEPTION"
    )
    for fn in _both_validators():
        res_ok_def = fn(
            copy.deepcopy(matched),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=False,
        )
        assert res_ok_def.passed is True, res_ok_def.failures
        res_ok_str = fn(
            copy.deepcopy(matched_strict),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=True,
        )
        assert res_ok_str.passed is True, res_ok_str.failures

    # 3. Mismatched approval_request_id: both default and strict REJECT
    mismatched = _mutate_e24({"approval_request_id": "other_id"})
    for fn in _both_validators():
        for strict_flag in (False, True):
            res_mm = fn(
                copy.deepcopy(mismatched),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_flag,
            )
            assert res_mm.passed is False, f"mismatched ID strict={strict_flag} unexpectedly passed"
            assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_mm.failure_codes

    # 4. Explicitly supplied malformed approval_request_id values MUST REJECT in both default and strict
    malformed_values: tuple[Any, ...] = ("   ", "", 123, None, {}, [])
    for bad_val in malformed_values:
        malformed = _mutate_e24({"approval_request_id": bad_val})
        for fn in _both_validators():
            for strict_flag in (False, True):
                res_bad = fn(
                    copy.deepcopy(malformed),
                    approval_validation_profile="provisional_draft",
                    strict_cross_run_completion_refs=strict_flag,
                )
                assert res_bad.passed is False, (
                    f"malformed approval_request_id={bad_val!r} strict={strict_flag} unexpectedly passed"
                )
                assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_bad.failure_codes

    # 5. Non-frozen mutations with omitted approval_request_id MUST REJECT in both default and strict
    changed_just = _mutate_e24({"justification": "Different synthetic approval request."})
    changed_fixture = copy.deepcopy(wt)
    changed_fixture["fixture_provenance"]["fixture_id"] = "fx_other"
    changed_mode = copy.deepcopy(wt)
    changed_mode["ingestion_mode"] = "LIVE_RUNTIME"
    changed_env = copy.deepcopy(wt)
    changed_env["environment"] = "test"
    for label, mutated in (
        ("changed_justification", changed_just),
        ("changed_fixture_id", changed_fixture),
        ("live_runtime_mode", changed_mode),
        ("changed_environment", changed_env),
    ):
        for fn in _both_validators():
            for strict_flag in (False, True):
                res_nf = fn(
                    copy.deepcopy(mutated),
                    approval_validation_profile="provisional_draft",
                    strict_cross_run_completion_refs=strict_flag,
                )
                assert res_nf.passed is False, f"{label} strict={strict_flag} unexpectedly passed"
                assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_nf.failure_codes
