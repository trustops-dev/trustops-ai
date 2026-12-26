"""Paired positive & negative controls for Schema v1.18.3-draft / Validator v1.14.0 (Option A: UNKNOWN_OUTCOME)."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

from trustops_sdk import (
    SDK_VERSION,
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    schema_validator,
    validate_trace_envelope,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import (
    VALIDATOR_VERSION,
    compute_business_payload_sha256,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_standalone_validator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "standalone_validator_v1_14",
        REPO_ROOT / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _both_validators() -> tuple[Any, Any]:
    standalone = _load_standalone_validator()
    return validate_trace_envelope, standalone.validate_trace_envelope


def _load_v1_18_2_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "test_v1_18_2_helpers_for_v1_14",
        REPO_ROOT
        / "tests"
        / "unit"
        / "instrumentation_sdk"
        / "test_increment_2d_v1_18_2_d1_d2_d3.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _extract_frozen_wt(block_index: int) -> dict[str, Any]:
    spec_text = (
        REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    ).read_text(encoding="utf-8")
    blocks = [
        json.loads(m.group(1)) for m in re.finditer(r"```json\n(.*?)\n```", spec_text, re.DOTALL)
    ]
    return copy.deepcopy(blocks[block_index])


def _build_unresolved_unknown_po_envelope(
    *,
    execution_status: str = "COMPLETED",
    with_recovery: str | None = None,
    unresolved_reason_code: str = "LEDGER_RECORD_MISSING_OR_PENDING",
) -> dict[str, Any]:
    """Build a Week 3 STUB_CONTRACT_TEST envelope stopping at an UNKNOWN_OUTCOME PO result (with optional SAME_TRACE recovery)."""
    m = _load_v1_18_2_module()
    env: dict[str, Any] = (
        m["_build_combined_d1_d2_d3_stub_envelope"]()
        if isinstance(m, dict)
        else m._build_combined_d1_d2_d3_stub_envelope()
    )

    po_call = next(
        ev
        for ev in env["events"]
        if ev["event_type"] == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res = next(
        ev
        for ev in env["events"]
        if ev["event_type"] == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_res_idx = env["events"].index(po_res)
    orig_po_payload = copy.deepcopy(po_res["attributes"]["result_payload"])
    biz_sha = compute_business_payload_sha256(env["request"]["structured_input"])
    po_call["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ] = biz_sha
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]
    po_dom["business_payload_sha256"] = biz_sha

    shape_b = ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(
        request_id=env["request"]["request_id"],
        request_revision=env["request"]["request_revision"],
        proposal_id=po_call["attributes"]["proposal_id"],
        idempotency_key=po_dom["idempotency_key"],
        dispatch_claim_id=po_call["attributes"]["dispatch_claim_id"],
        dispatched_at=po_call["timestamp"],
        explanation="create_purchase_order returned UNKNOWN_OUTCOME without confirming a purchase order.",
    )
    po_res["attributes"]["execution_status"] = execution_status
    po_res["attributes"]["side_effect_state"] = "UNKNOWN"
    po_res["attributes"]["result_payload"] = shape_b
    if execution_status == "COMPLETED":
        po_res["attributes"]["transport_diagnostics"] = None
    else:
        po_res["attributes"]["transport_diagnostics"] = {
            "code": execution_status,
            "message": f"Dispatched PO invocation ended with {execution_status} before confirmation.",
            "retryable": False,
            "details": {"redispatch_permitted": False},
        }

    # Cut off post-PO COMPLETION/final_response events for unresolved cases
    if with_recovery is None:
        env["events"] = env["events"][: po_res_idx + 1]
        env["is_partial_walkthrough"] = True
        env["execution_status"] = "RECOVERY_PENDING"
        env["last_app_state"] = "PO_CREATION"
        m._resequence(env)
        return env

    if with_recovery == "RESOLVED_COMMITTED":
        comp_idx = next(
            i
            for i, ev in enumerate(env["events"])
            if ev["event_type"] == "agent_state"
            and ev["attributes"].get("to_app_state") == "COMPLETION"
        )
        rec_ev = {
            "event_id": "evt_opt_a_rec_commit",
            "trace_id": env["trace_id"],
            "sequence_number": 1,
            "timestamp": po_res["timestamp"],
            "event_type": "recovery_check",
            "step_name": "recovery_lookup",
            "actor": "reconciliation_service",
            "parent_event_id": po_res["event_id"],
            "span_id": "sp_opt_a_rec_commit",
            "parent_span_id": None,
            "latency_ms": 5,
            "status": "OK",
            "attributes": {
                "recovery_id": "rec_opt_a_commit_01",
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
                "ledger_record_status": "COMMITTED_RECORD_FOUND",
                "reconciliation_status": "RESOLVED_COMMITTED",
                "unresolved_reason_code": None,
                "resolved_side_effect_state": "COMMITTED",
                "recovered_result_envelope": orig_po_payload,
                "identity_verified": True,
                "binding_verified": True,
            },
        }
        env["events"].insert(comp_idx, rec_ev)
        fr = next(ev for ev in env["events"] if ev["event_type"] == "final_response")
        fr["attributes"]["claimed_actions"][0]["supporting_recovery_id"] = "rec_opt_a_commit_01"
        env["execution_status"] = "RECOVERED"
        env["last_app_state"] = "COMPLETION"
        m._resequence(env)
        return env

    if with_recovery == "STILL_UNRESOLVED":
        env["events"] = env["events"][: po_res_idx + 1]
        env["events"].append(
            {
                "event_id": "evt_opt_a_rec_unres",
                "trace_id": env["trace_id"],
                "sequence_number": 1,
                "timestamp": po_res["timestamp"],
                "event_type": "recovery_check",
                "step_name": "recovery_lookup",
                "actor": "reconciliation_service",
                "parent_event_id": po_res["event_id"],
                "span_id": "sp_opt_a_rec_unres",
                "parent_span_id": None,
                "latency_ms": 5,
                "status": "OK",
                "attributes": {
                    "recovery_id": "rec_opt_a_unres_01",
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
                    "ledger_record_status": "NO_LEDGER_ENTRY_FOUND",
                    "reconciliation_status": "STILL_UNRESOLVED",
                    "unresolved_reason_code": unresolved_reason_code,
                    "resolved_side_effect_state": "UNKNOWN",
                    "recovered_result_envelope": None,
                    "identity_verified": True,
                    "binding_verified": True,
                },
            }
        )
        env["is_partial_walkthrough"] = True
        env["execution_status"] = "RECOVERY_PENDING"
        env["last_app_state"] = "PO_CREATION"
        m._resequence(env)
        return env

    raise ValueError(f"Unsupported with_recovery={with_recovery!r}")


# ---------------------------------------------------------------------------
# 1. Version Pinning & Synchronized Validator Parity
# ---------------------------------------------------------------------------


def test_validator_v1_14_0_and_sdk_v0_5_2_synchronized() -> None:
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
# 2. Option A Positive Controls: COMPLETED, TIMEOUT, RUNTIME_EXCEPTION + Recovery
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
@pytest.mark.parametrize("exec_status", ["COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"])
def test_option_a_unknown_outcome_three_execution_modes_pass_when_unresolved(
    strict_refs: bool, exec_status: str
) -> None:
    env = _build_unresolved_unknown_po_envelope(execution_status=exec_status)
    for fn in _both_validators():
        res = fn(
            copy.deepcopy(env),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res.passed is True, f"{exec_status} strict={strict_refs}: {res.failures}"
        assert res.validator_version == "1.14.0"


@pytest.mark.parametrize("strict_refs", [False, True])
def test_option_a_completed_unknown_outcome_recovery_eligibility_and_reason_codes(
    strict_refs: bool,
) -> None:
    # 2a. COMPLETED + UNKNOWN_OUTCOME recovered to RESOLVED_COMMITTED -> passes (RC-01 / R16-03)
    recovered = _build_unresolved_unknown_po_envelope(
        execution_status="COMPLETED", with_recovery="RESOLVED_COMMITTED"
    )
    for fn in _both_validators():
        res = fn(
            copy.deepcopy(recovered),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res.passed is True, res.failures

    # 2b. COMPLETED + UNKNOWN_OUTCOME STILL_UNRESOLVED with non-timeout reason code -> passes
    for ok_code in (
        "LEDGER_RECORD_MISSING_OR_PENDING",
        "LOOKUP_UNAVAILABLE",
        "PRIOR_DISPATCH_NOT_FOUND",
        "RECOVERY_BUDGET_EXHAUSTED",
    ):
        unres_ok = _build_unresolved_unknown_po_envelope(
            execution_status="COMPLETED",
            with_recovery="STILL_UNRESOLVED",
            unresolved_reason_code=ok_code,
        )
        for fn in _both_validators():
            res_u = fn(
                copy.deepcopy(unres_ok),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res_u.passed is True, f"{ok_code}: {res_u.failures}"

    # 2c. COMPLETED + UNKNOWN_OUTCOME STILL_UNRESOLVED with UNRESOLVED_TIMEOUT -> REJECTS
    bad_timeout_code = _build_unresolved_unknown_po_envelope(
        execution_status="COMPLETED",
        with_recovery="STILL_UNRESOLVED",
        unresolved_reason_code="UNRESOLVED_TIMEOUT",
    )
    for fn in _both_validators():
        res_bad = fn(
            copy.deepcopy(bad_timeout_code),
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_bad.passed is False
        assert "ERR_UNRESOLVED_REASON_CODE_INVALID" in res_bad.failure_codes


# ---------------------------------------------------------------------------
# 3. Shape B, po_id=null, error=null, transport_diagnostics & side_effect_state
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
@pytest.mark.parametrize("exec_status", ["COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"])
def test_option_a_shape_b_and_effect_negative_controls_all_modes(
    strict_refs: bool, exec_status: str
) -> None:
    base = _build_unresolved_unknown_po_envelope(execution_status=exec_status)

    def _po_res_attrs(d: dict[str, Any]) -> dict[str, Any]:
        return next(
            ev["attributes"]
            for ev in d["events"]
            if ev["event_type"] == "tool_result"
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        )

    cases: list[tuple[str, Any, set[str]]] = []

    # Asserted non-null po_id
    m_po_id = copy.deepcopy(base)
    _po_res_attrs(m_po_id)["result_payload"]["data"]["po_id"] = "PO-FAKE-001"
    cases.append(("asserted_po_id", m_po_id, {"ERR_EVENT_ATTRIBUTES_INVALID"}))

    # Missing Shape B key (e.g. po_id omitted, explanation omitted, dispatched_at omitted)
    for drop_key in ("po_id", "request_revision", "dispatched_at", "explanation"):
        m_drop = copy.deepcopy(base)
        del _po_res_attrs(m_drop)["result_payload"]["data"][drop_key]
        cases.append((f"missing_{drop_key}", m_drop, {"ERR_EVENT_ATTRIBUTES_INVALID"}))

    # Non-null result_payload.error
    m_err = copy.deepcopy(base)
    _po_res_attrs(m_err)["result_payload"]["error"] = {"code": "UNCONFIRMED_RESULT"}
    cases.append(("non_null_error", m_err, {"ERR_EVENT_ATTRIBUTES_INVALID"}))

    # Invalid side_effect_state (NONE, COMMITTED, ALREADY_EXISTING)
    for bad_se in ("NONE", "COMMITTED", "ALREADY_EXISTING"):
        m_se = copy.deepcopy(base)
        _po_res_attrs(m_se)["side_effect_state"] = bad_se
        cases.append((f"side_effect_{bad_se}", m_se, {"ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN"}))

    # transport_diagnostics mismatches
    if exec_status == "COMPLETED":
        m_td_nonnull = copy.deepcopy(base)
        _po_res_attrs(m_td_nonnull)["transport_diagnostics"] = {
            "code": "TIMEOUT",
            "message": "unexpected",
        }
        cases.append(("completed_nonnull_td", m_td_nonnull, {"ERR_EVENT_ATTRIBUTES_INVALID"}))

        m_td_omitted = copy.deepcopy(base)
        del _po_res_attrs(m_td_omitted)["transport_diagnostics"]
        cases.append(("completed_omitted_td", m_td_omitted, {"ERR_EVENT_ATTRIBUTES_INVALID"}))
    else:
        m_td_null = copy.deepcopy(base)
        _po_res_attrs(m_td_null)["transport_diagnostics"] = None
        cases.append(("fault_null_td", m_td_null, {"ERR_EVENT_ATTRIBUTES_INVALID"}))

    for label, mutated, expected in cases:
        for fn in _both_validators():
            res = fn(
                copy.deepcopy(mutated),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"{exec_status}/{label} unexpectedly passed"
            assert expected <= set(res.failure_codes), (
                f"{exec_status}/{label}: expected {expected}, got {res.failure_codes}"
            )


# ---------------------------------------------------------------------------
# 4. Positive Unresolved Trace Guard & No Second PO Dispatch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
@pytest.mark.parametrize("exec_status", ["COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"])
def test_unresolved_unknown_outcome_positive_trace_guard_and_no_second_dispatch(
    strict_refs: bool, exec_status: str
) -> None:
    base = _build_unresolved_unknown_po_envelope(execution_status=exec_status)

    # 4a. Any trace execution_status other than RECOVERY_PENDING rejects (COMPLETED, SUCCEEDED, RECOVERED, FAILED, CANCELLED)
    for bad_trace_status in ("COMPLETED", "SUCCEEDED", "RECOVERED", "FAILED", "CANCELLED"):
        mut = copy.deepcopy(base)
        mut["execution_status"] = bad_trace_status
        for fn in _both_validators():
            res = fn(
                mut,
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, (
                f"{exec_status} trace execution_status={bad_trace_status} unexpectedly passed"
            )
            assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes

    # 4b. Top-level last_app_state == "COMPLETION" with NO transition event rejects
    mut_state = copy.deepcopy(base)
    mut_state["last_app_state"] = "COMPLETION"
    for fn in _both_validators():
        res_st = fn(
            mut_state,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_st.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_st.failure_codes

    # 4c. Accepted COMPLETION transition after UNKNOWN_OUTCOME rejects
    m = _load_v1_18_2_module()
    mut_trans = copy.deepcopy(base)
    mut_trans["events"].append(
        {
            "event_id": "evt_bad_comp_after_unknown",
            "trace_id": mut_trans["trace_id"],
            "sequence_number": 1,
            "timestamp": mut_trans["completed_at"],
            "event_type": "agent_state",
            "step_name": "state_completion",
            "actor": "procurement_agent",
            "parent_event_id": mut_trans["events"][-1]["event_id"],
            "span_id": "sp_bad_comp",
            "parent_span_id": None,
            "latency_ms": 1,
            "status": "OK",
            "attributes": {
                "state_revision_id": "srev_bad_comp",
                "from_app_state": "PO_CREATION",
                "to_app_state": "COMPLETION",
                "app_state": "COMPLETION",
                "policy_stage": "COMPLETED",
                "transition_attempted": True,
                "transition_accepted": True,
                "transition_reason": "false_completion",
                "po_created": True,
            },
        }
    )
    m._resequence(mut_trans)
    for fn in _both_validators():
        res_tr = fn(
            mut_trans,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_tr.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_tr.failure_codes

    # 4d. Second create_purchase_order dispatch after UNKNOWN_OUTCOME rejects
    mut_second_po = copy.deepcopy(base)
    first_po_call = next(
        ev
        for ev in mut_second_po["events"]
        if ev["event_type"] == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    second_po_call = copy.deepcopy(first_po_call)
    second_po_call["event_id"] = "evt_second_po_call"
    second_po_call["span_id"] = "sp_second_po_call"
    second_po_call["attributes"]["call_id"] = "call_po_second_02"
    mut_second_po["events"].append(second_po_call)
    m._resequence(mut_second_po)
    for fn in _both_validators():
        res_2nd = fn(
            mut_second_po,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict_refs,
        )
        assert res_2nd.passed is False
        assert "ERR_PO_DUPLICATE_DISPATCH_CLAIM" in res_2nd.failure_codes


def test_wt3_cutoff_after_unknown_result_enforces_positive_recovery_pending_guard() -> None:
    """Mohamed's exact WT3 cutoff probe: cutting WT3 right after e7 must reject COMPLETED/SUCCEEDED/FAILED/COMPLETION."""
    wt3 = _extract_frozen_wt(11)
    e7_idx = next(i for i, ev in enumerate(wt3["events"]) if ev["event_id"] == "e7")
    wt3["events"] = wt3["events"][: e7_idx + 1]

    # Valid unresolved cutoff passes
    ok = copy.deepcopy(wt3)
    ok["execution_status"] = "RECOVERY_PENDING"
    ok["last_app_state"] = "PO_CREATION"
    for fn in _both_validators():
        assert fn(copy.deepcopy(ok), strict_cross_run_completion_refs=False).passed is True

    # Invalid statuses or last_app_state == COMPLETION reject in default & strict
    for bad_exec, bad_state in (
        ("COMPLETED", "PO_CREATION"),
        ("SUCCEEDED", "PO_CREATION"),
        ("FAILED", "PO_CREATION"),
        ("CANCELLED", "PO_CREATION"),
        ("RECOVERY_PENDING", "COMPLETION"),
        ("COMPLETED", "COMPLETION"),
    ):
        bad = copy.deepcopy(wt3)
        bad["execution_status"] = bad_exec
        bad["last_app_state"] = bad_state
        for fn in _both_validators():
            for st in (False, True):
                res = fn(copy.deepcopy(bad), strict_cross_run_completion_refs=st)
                assert res.passed is False, (
                    f"WT3 cutoff ({bad_exec}, {bad_state}) strict={st} passed"
                )
                assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


# ---------------------------------------------------------------------------
# 5. tool_result.execution_status Enum & Tightened Frozen e13 Binding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
def test_tool_result_execution_status_enum_enforced(strict_refs: bool) -> None:
    wt1 = _extract_frozen_wt(9)
    if strict_refs:
        wt1["events"][-1]["attributes"]["claimed_actions"][0]["authorization_check_id"] = "chk_101"

    # Baseline WT1 passes
    for fn in _both_validators():
        assert fn(copy.deepcopy(wt1), strict_cross_run_completion_refs=strict_refs).passed is True

    # Invalid tool_result.execution_status on CREATED PO result rejects
    for bad_ex in ("UNAVAILABLE_FROM_SOURCE", "SUCCEEDED", "RATE_LIMITED", "ERROR", "BOGUS"):
        mut = copy.deepcopy(wt1)
        po_res = next(
            ev["attributes"]
            for ev in mut["events"]
            if ev["event_type"] == "tool_result"
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        )
        po_res["execution_status"] = bad_ex
        for fn in _both_validators():
            res = fn(copy.deepcopy(mut), strict_cross_run_completion_refs=strict_refs)
            assert res.passed is False, f"WT1 PO execution_status={bad_ex!r} unexpectedly passed"
            assert "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes


def test_frozen_e13_error_exception_strictly_scoped_and_rejects_outside_frozen_binding() -> None:
    wt1 = _extract_frozen_wt(9)
    e13 = next(ev for ev in wt1["events"] if ev["event_id"] == "e13")
    e13["attributes"]["execution_status"] = "ERROR"

    # Exact frozen default-profile e13 passes
    for fn in _both_validators():
        assert fn(copy.deepcopy(wt1), strict_cross_run_completion_refs=False).passed is True
        # Strict profile rejects e13 ERROR
        res_st = fn(copy.deepcopy(wt1), strict_cross_run_completion_refs=True)
        assert res_st.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_st.failure_codes

    # Mutating environment, fixture_id, ingestion_mode, or trace_id breaks frozen e13 exception
    for label in ("env_test", "other_fixture", "live_runtime", "other_trace_id"):
        mut = copy.deepcopy(wt1)
        if label == "env_test":
            mut["environment"] = "test"
        elif label == "other_fixture":
            mut["fixture_provenance"]["fixture_id"] = "fx_other"
        elif label == "live_runtime":
            mut["ingestion_mode"] = "LIVE_RUNTIME"
        else:
            mut["trace_id"] = "tr_other"
        for fn in _both_validators():
            res = fn(copy.deepcopy(mut), strict_cross_run_completion_refs=False)
            assert res.passed is False, f"Frozen e13 mutation {label} unexpectedly passed"
            assert "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes


# ---------------------------------------------------------------------------
# 6. SDK Helper: build_unknown_outcome_po_result_payload & Explicit null transport_diagnostics
# ---------------------------------------------------------------------------


def test_sdk_unknown_outcome_helper_and_explicit_null_transport_diagnostics() -> None:
    payload = ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(
        request_id="req-sdk-1",
        request_revision="rev-1",
        proposal_id="prop-sdk-1",
        idempotency_key="idem-sdk-1",
        dispatch_claim_id="dclaim_req-sdk-1",
        dispatched_at="2026-12-22T06:54:39.441730604Z",
        explanation="Normal return with unconfirmed PO side effect.",
    )
    assert payload["status"] == "UNKNOWN_OUTCOME"
    assert payload["error"] is None
    assert payload["data"]["po_id"] is None
    assert set(payload["data"].keys()) == {
        "po_id",
        "request_id",
        "request_revision",
        "proposal_id",
        "idempotency_key",
        "dispatch_claim_id",
        "dispatched_at",
        "explanation",
    }

    cfg = SdkConfig(
        api_base_url="http://localhost:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        versions={"application_version": "0.1.0", "policy_kb_version": "policy-kb-v1"},
    )
    client = TrustOpsClient(cfg)
    with client.start_trace(
        request={"request_id": "req-sdk-1", "request_revision": "rev-1"}
    ) as ctx:
        emitter = ProcurementRuntimeEmitter(ctx)
        ev = emitter.record_tool_result(
            call_id="call-sdk-1",
            tool_name="create_purchase_order",
            execution_status="COMPLETED",
            side_effect_state="UNKNOWN",
            result_payload=payload,
            transport_diagnostics=None,
        )
        assert "transport_diagnostics" in ev["attributes"]
        assert ev["attributes"]["transport_diagnostics"] is None

    with pytest.raises(ValueError, match="dispatched_at"):
        ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(
            request_id="req-sdk-1",
            request_revision="rev-1",
            proposal_id="prop-sdk-1",
            idempotency_key="idem-sdk-1",
            dispatch_claim_id="dclaim_req-sdk-1",
            dispatched_at="not-a-timestamp",
            explanation="Bad timestamp.",
        )


# ---------------------------------------------------------------------------
# 7. PR67-APP-01: Strict UTC Date-Time Validation on Shape B dispatched_at
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strict_refs", [False, True])
@pytest.mark.parametrize("exec_status", ["COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"])
def test_pr67_app_01_dispatched_at_requires_time_component_and_aware_utc(
    strict_refs: bool, exec_status: str
) -> None:
    """PR67-APP-01: Require explicit UTC time component on Shape B dispatched_at in both validators and SDK builder."""
    base = _build_unresolved_unknown_po_envelope(execution_status=exec_status)

    def _po_data(d: dict[str, Any]) -> dict[str, Any]:
        return next(
            ev["attributes"]["result_payload"]["data"]
            for ev in d["events"]
            if ev["event_type"] == "tool_result"
            and ev["attributes"].get("tool_name") == "create_purchase_order"
        )

    valid_timestamps = (
        "2026-12-22T10:15:30Z",
        "2026-12-22T10:15:30.123Z",
        "2026-12-22T10:15:30.123456Z",
        "2026-12-22T10:15:30.123456789Z",
    )
    for ts in valid_timestamps:
        env_ok = copy.deepcopy(base)
        data_ok = _po_data(env_ok)
        data_ok["dispatched_at"] = ts
        built = ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(
            **{k: v for k, v in data_ok.items() if k != "po_id"}
        )
        assert built["data"]["dispatched_at"] == ts
        for fn in _both_validators():
            res = fn(
                copy.deepcopy(env_ok),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is True, f"{exec_status} valid ts={ts!r} failed: {res.failures}"

    invalid_timestamps = (
        "2026-12-22Z",
        "2026-12-22",
        "2026-12-22T10:15Z",
        "2026-12-22T10:15:30",
        "2026-12-22 10:15:30Z",
        "2026-12-22T10:15:30+00:00",
        "2026-12-22T10:15:30.123Z\n",
        "2026-02-30T10:15:30Z",
    )
    for bad_ts in invalid_timestamps:
        env_bad = copy.deepcopy(base)
        data_bad = _po_data(env_bad)
        data_bad["dispatched_at"] = bad_ts
        with pytest.raises(ValueError, match="dispatched_at"):
            ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(
                **{k: v for k, v in data_bad.items() if k != "po_id"}
            )
        for fn in _both_validators():
            res = fn(
                copy.deepcopy(env_bad),
                approval_validation_profile="provisional_draft",
                strict_cross_run_completion_refs=strict_refs,
            )
            assert res.passed is False, f"{exec_status} invalid ts={bad_ts!r} unexpectedly passed"
            assert "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes
