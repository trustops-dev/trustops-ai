"""PR #63 Round-6 exhaustive paired, adversarial, mutation, and I01-I12 invariant tests.

Every case validates exact 3-way parity across:
1. Installed SDK (`trustops_sdk.validate_trace_envelope`)
2. Checkout SDK (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py`)
3. Standalone validator (`scripts/schema_validation/validate_s1_01_schema_v1_11.py`)
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from trustops_sdk import (
    PreToolPolicyStubClient,
    compute_canonical_digest,
    validate_trace_envelope,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import compute_business_payload_sha256

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_module_from_path(name: str, rel_path: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, _REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_CHECKOUT_SDK_VALIDATOR = _load_module_from_path(
    "checkout_sdk_val_r6",
    "packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py",
)
_STANDALONE_VALIDATOR = _load_module_from_path(
    "standalone_val_r6",
    "scripts/schema_validation/validate_s1_01_schema_v1_11.py",
)
_PROC_EXAMPLE = _load_module_from_path(
    "procurement_sdk_example_r6",
    "docs/examples/procurement_sdk_example.py",
)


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
        return httpx.Response(404, json={"detail": "not found"})

    return httpx.MockTransport(handler)


def _validate_three_way(
    envelope: dict[str, Any],
    *,
    strict_cross_run_completion_refs: bool = True,
    approval_validation_profile: str = "provisional_draft",
) -> Any:
    """Run all three validator surfaces and assert exact result parity."""
    r_inst = validate_trace_envelope(
        envelope,
        approval_validation_profile=approval_validation_profile,
        strict_cross_run_completion_refs=strict_cross_run_completion_refs,
    )
    r_chk = _CHECKOUT_SDK_VALIDATOR.validate_trace_envelope(
        envelope,
        approval_validation_profile=approval_validation_profile,
        strict_cross_run_completion_refs=strict_cross_run_completion_refs,
    )
    r_std = _STANDALONE_VALIDATOR.validate_trace_envelope(
        envelope,
        approval_validation_profile=approval_validation_profile,
        strict_cross_run_completion_refs=strict_cross_run_completion_refs,
    )
    for other in (r_chk, r_std):
        assert r_inst.passed == other.passed
        assert r_inst.validator_version == other.validator_version
        assert r_inst.approval_validation_profile == other.approval_validation_profile
        assert r_inst.strict_cross_run_completion_refs == other.strict_cross_run_completion_refs
        assert r_inst.failure_codes == other.failure_codes
        assert r_inst.failures == other.failures
        assert r_inst.assertion_counts == other.assertion_counts
        assert r_inst.total_assertions == other.total_assertions
    return r_inst


def _find_event(
    env: dict[str, Any], event_type: str, *, tool_name: str | None = None
) -> dict[str, Any]:
    for ev in env["events"]:
        if not isinstance(ev, dict) or ev.get("event_type") != event_type:
            continue
        if tool_name is not None and ev["attributes"].get("tool_name") != tool_name:
            continue
        return ev
    raise AssertionError(f"Event not found: {event_type} (tool_name={tool_name})")


def _reindex_events(env: dict[str, Any]) -> None:
    events = env["events"]
    for idx, ev in enumerate(events, 1):
        ev["sequence_number"] = idx
        ev["parent_event_id"] = None if idx == 1 else events[idx - 2]["event_id"]


def _build_valid_cross_run_abort() -> dict[str, Any]:
    raw_env, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    env: dict[str, Any] = copy.deepcopy(raw_env)
    env["events"] = [copy.deepcopy(_find_event(env, "recovery_check"))]
    _reindex_events(env)
    rec = env["events"][0]["attributes"]
    rec["recovery_id"] = "rec_cross_abort_1"
    rec["reconciliation_status"] = "RESOLVED_ABORTED"
    rec["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    rec["resolved_side_effect_state"] = "NONE"
    rec["recovered_result_envelope"] = None
    rec["unresolved_reason_code"] = None
    rec["conflicting_status"] = None
    rec["identity_verified"] = True
    rec["binding_verified"] = True
    env["execution_status"] = "FAILED"
    env["last_app_state"] = "PO_CREATION"
    return env


def _set_request_quantity(env: dict[str, Any], quantity: Any) -> None:
    env["request"]["structured_input"]["quantity"] = quantity
    q_str = str(quantity)
    if (
        isinstance(env["request"].get("user_query"), str)
        and "Buy 5 " in env["request"]["user_query"]
    ):
        env["request"]["user_query"] = env["request"]["user_query"].replace(
            "Buy 5 ", f"Buy {q_str} ", 1
        )
    norm_prov = env["request"].get("normalization_provenance")
    links = norm_prov.get("raw_to_normalized_field_links") if isinstance(norm_prov, dict) else None
    if isinstance(links, list):
        for entry in links:
            if isinstance(entry, dict) and entry.get("field_name") == "quantity":
                entry["normalized_value"] = quantity
                entry["raw_substring"] = q_str


def _build_valid_same_trace_abort(*, quantity: int = 1) -> dict[str, Any]:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    env: dict[str, Any] = copy.deepcopy(base_env)
    _set_request_quantity(env, quantity)
    biz_sha = compute_business_payload_sha256(env["request"]["structured_input"])

    env["events"] = [
        copy.deepcopy(ev)
        for ev in env["events"]
        if not (
            ev.get("event_type") == "final_response"
            or (
                ev.get("event_type") == "agent_state"
                and ev["attributes"].get("to_app_state") == "COMPLETION"
            )
        )
    ]
    po_prop = next(
        ev
        for ev in env["events"]
        if ev.get("event_type") == "tool_proposal"
        and ev["attributes"].get("known_tool_name") == "create_purchase_order"
    )
    po_prop["attributes"]["proposed_arguments"]["quantity"] = quantity
    po_prop["attributes"]["raw_arguments_serialized"] = json.dumps(
        po_prop["attributes"]["proposed_arguments"], separators=(",", ":"), sort_keys=True
    )

    po_val = next(
        ev
        for ev in env["events"]
        if ev.get("event_type") == "argument_validation"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    po_val["attributes"]["normalized_arguments"]["quantity"] = quantity
    new_digest = compute_canonical_digest(po_val["attributes"]["normalized_arguments"])
    po_val["attributes"]["arguments_digest"] = new_digest

    po_chk = next(
        ev
        for ev in env["events"]
        if ev.get("event_type") == "policy_check"
        and ev["attributes"]["authorization_snapshot"].get("tool_name") == "create_purchase_order"
    )
    po_chk["attributes"]["authorization_snapshot"]["validated_arguments"]["quantity"] = quantity
    po_chk["attributes"]["authorization_snapshot"]["arguments_digest"] = new_digest

    po_call = _find_event(env, "tool_call", tool_name="create_purchase_order")
    po_call["attributes"]["arguments"]["quantity"] = quantity
    po_call["attributes"]["arguments_digest"] = new_digest
    po_call["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ] = biz_sha
    po_call["attributes"]["trusted_runtime_context"]["domain_context"][
        "business_payload_sha256"
    ] = biz_sha

    po_res = _find_event(env, "tool_result", tool_name="create_purchase_order")
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]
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
            "request_id": env["request"]["request_id"],
            "request_revision": env["request"]["request_revision"],
            "proposal_id": po_call["attributes"]["proposal_id"],
            "idempotency_key": po_dom["idempotency_key"],
            "dispatch_claim_id": po_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": po_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    env["events"].append(
        {
            "event_id": "evt_r6_st_abort",
            "parent_event_id": po_res["event_id"],
            "sequence_number": len(env["events"]) + 1,
            "event_type": "recovery_check",
            "timestamp": env["completed_at"],
            "latency_ms": 11,
            "attributes": {
                "recovery_id": "rec_r6_st_abort",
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
    env["execution_status"] = "FAILED"
    env["last_app_state"] = "PO_CREATION"
    return env


def _build_valid_same_trace_committed_recovery() -> dict[str, Any]:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    env: dict[str, Any] = copy.deepcopy(base_env)
    po_call = _find_event(env, "tool_call", tool_name="create_purchase_order")
    po_res = _find_event(env, "tool_result", tool_name="create_purchase_order")
    orig_payload = copy.deepcopy(po_res["attributes"]["result_payload"])
    biz_sha = compute_business_payload_sha256(env["request"]["structured_input"])
    po_call["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ] = biz_sha
    po_dom = po_call["attributes"]["trusted_runtime_context"]["domain_context"]

    # Turn original tool_result into UNKNOWN_OUTCOME and recover it via SAME_TRACE recovery_check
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
            "request_id": env["request"]["request_id"],
            "request_revision": env["request"]["request_revision"],
            "proposal_id": po_call["attributes"]["proposal_id"],
            "idempotency_key": po_dom["idempotency_key"],
            "dispatch_claim_id": po_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": po_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    comp_idx = next(
        i
        for i, ev in enumerate(env["events"])
        if ev.get("event_type") == "agent_state"
        and ev["attributes"].get("to_app_state") == "COMPLETION"
    )
    rec_ev = {
        "event_id": "evt_r6_st_commit",
        "parent_event_id": po_res["event_id"],
        "sequence_number": 1,
        "event_type": "recovery_check",
        "timestamp": po_res["timestamp"],
        "latency_ms": 9,
        "attributes": {
            "recovery_id": "rec_r6_st_commit",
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
            "recovered_result_envelope": orig_payload,
            "identity_verified": True,
            "binding_verified": True,
        },
    }
    env["events"].insert(comp_idx, rec_ev)
    _reindex_events(env)
    fr = _find_event(env, "final_response")
    fr["attributes"]["claimed_actions"][0]["supporting_recovery_id"] = "rec_r6_st_commit"
    env["execution_status"] = "RECOVERED"
    return env


# =============================================================================
# GROUP A — F04: Mandatory Request Identity & Type-Safe Binding (I01, I02, I03, I07)
# =============================================================================


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize("field_name", ["request_id", "request_revision"])
@pytest.mark.parametrize(
    "bad_val",
    ["__OMIT__", None, "", "   ", 123, True, False, ["req_1"], {"id": "req_1"}],
)
def test_r6_f04_cross_run_abort_rejects_missing_or_malformed_request_identity(
    strict_mode: bool, field_name: str, bad_val: Any
) -> None:
    good = _build_valid_cross_run_abort()
    assert _validate_three_way(good, strict_cross_run_completion_refs=strict_mode).passed is True

    mut = copy.deepcopy(good)
    if bad_val == "__OMIT__":
        mut["request"].pop(field_name, None)
    else:
        mut["request"][field_name] = bad_val
    res = _validate_three_way(mut, strict_cross_run_completion_refs=strict_mode)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize("field_name", ["request_id", "request_revision"])
@pytest.mark.parametrize("bad_val", ["__OMIT__", None, "", "   ", 42, True])
def test_r6_f04_same_trace_abort_rejects_missing_or_malformed_request_identity(
    strict_mode: bool, field_name: str, bad_val: Any
) -> None:
    good = _build_valid_same_trace_abort(quantity=1)
    assert _validate_three_way(good, strict_cross_run_completion_refs=strict_mode).passed is True

    mut = copy.deepcopy(good)
    if bad_val == "__OMIT__":
        mut["request"].pop(field_name, None)
    else:
        mut["request"][field_name] = bad_val
    res = _validate_three_way(mut, strict_cross_run_completion_refs=strict_mode)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize(
    "bad_qty",
    [True, False, "1", 1.0, None, 0, -1, [1], {"q": 1}, "__OMIT__"],
)
def test_r6_f04_same_trace_abort_rejects_boolean_and_non_int_quantity_even_with_resealed_digest(
    strict_mode: bool, bad_qty: Any
) -> None:
    good = _build_valid_same_trace_abort(quantity=1)
    assert _validate_three_way(good, strict_cross_run_completion_refs=strict_mode).passed is True

    mut = copy.deepcopy(good)
    po_call = _find_event(mut, "tool_call", tool_name="create_purchase_order")
    if bad_qty == "__OMIT__":
        po_call["attributes"]["arguments"].pop("quantity", None)
    else:
        po_call["attributes"]["arguments"]["quantity"] = bad_qty
    # Recompute canonical digest where float-free canonical domain allows it (e.g., True, "1", None, 0)
    if not isinstance(bad_qty, float):
        po_call["attributes"]["arguments_digest"] = compute_canonical_digest(
            po_call["attributes"]["arguments"]
        )
    res = _validate_three_way(mut, strict_cross_run_completion_refs=strict_mode)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


def test_r6_f04_hash_over_boolean_structured_input_quantity_rejected_for_both_abort_and_commit() -> (
    None
):
    # Recomputing canonical SHA-256 over semantically invalid quantity=True must NOT pass
    abort_env = _build_valid_cross_run_abort()
    abort_env["request"]["structured_input"]["quantity"] = True
    bad_sha = compute_business_payload_sha256(abort_env["request"]["structured_input"])
    _find_event(abort_env, "recovery_check")["attributes"]["queried_business_payload_sha256"] = (
        bad_sha
    )
    res_ab = _validate_three_way(abort_env, strict_cross_run_completion_refs=True)
    assert res_ab.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_ab.failure_codes

    commit_env, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    _set_request_quantity(commit_env, 1)
    good_sha = compute_business_payload_sha256(commit_env["request"]["structured_input"])
    rec = _find_event(commit_env, "recovery_check")["attributes"]
    rec["queried_business_payload_sha256"] = good_sha
    rec["recovered_result_envelope"]["data"]["quantity"] = 1
    assert _validate_three_way(commit_env, strict_cross_run_completion_refs=True).passed is True

    # Mutate recovered quantity to boolean True (True == 1 in Python) -> MUST FAIL
    bool_commit = copy.deepcopy(commit_env)
    _find_event(bool_commit, "recovery_check")["attributes"]["recovered_result_envelope"]["data"][
        "quantity"
    ] = True
    res_bc = _validate_three_way(bool_commit, strict_cross_run_completion_refs=True)
    assert res_bc.passed is False
    assert "ERR_PO_RESULT_REQUEST_MISMATCH" in res_bc.failure_codes


@pytest.mark.parametrize("bad_field", ["request_id", "supplier_id", "total_amount", "currency"])
@pytest.mark.parametrize("bad_val", [True, 123, "", "   ", None])
def test_r6_f04_same_trace_abort_rejects_malformed_string_call_arguments_with_resealed_digest(
    bad_field: str, bad_val: Any
) -> None:
    mut = _build_valid_same_trace_abort(quantity=1)
    po_call = _find_event(mut, "tool_call", tool_name="create_purchase_order")
    po_call["attributes"]["arguments"][bad_field] = bad_val
    po_call["attributes"]["arguments_digest"] = compute_canonical_digest(
        po_call["attributes"]["arguments"]
    )
    res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


# =============================================================================
# GROUP B — F08: Complete Transaction Correlation & Chronological Availability (I04, I05, I06)
# =============================================================================


@pytest.mark.parametrize(
    "omitted_fields",
    [
        ("recovery_of_trace_id",),
        ("recovery_of_call_id",),
        ("recovery_of_result_id",),
        ("recovery_authorization_ref",),
        ("queried_business_payload_sha256",),
        ("recovery_of_trace_id", "recovery_of_call_id", "recovery_of_result_id"),
    ],
)
def test_r6_f08_shared_idempotency_key_with_incomplete_identity_cannot_preserve_commit_or_abort(
    omitted_fields: tuple[str, ...],
) -> None:
    # 1. Post-commit contradiction missing identity fields while sharing queried_idempotency_key
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    orig_rec = _find_event(strict_commit, "recovery_check")
    late_contra = copy.deepcopy(orig_rec)
    late_contra["event_id"] = "evt_r6_late_contra"
    late_contra["timestamp"] = strict_commit["completed_at"]
    late_contra["attributes"]["recovery_id"] = "rec_r6_late_contra"
    late_contra["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    late_contra["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    late_contra["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    late_contra["attributes"]["prior_settlement_recovery_id"] = orig_rec["attributes"][
        "recovery_id"
    ]
    late_contra["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    late_contra["attributes"]["recovered_result_envelope"] = None
    late_contra["attributes"]["identity_verified"] = False
    late_contra["attributes"]["binding_verified"] = False

    # Positive control: complete matching identity passes
    pos_commit = copy.deepcopy(strict_commit)
    pos_commit["events"].append(copy.deepcopy(late_contra))
    _reindex_events(pos_commit)
    assert _validate_three_way(pos_commit, strict_cross_run_completion_refs=True).passed is True

    # Negative control: drop mandatory identity field(s) while keeping queried_idempotency_key
    neg_commit = copy.deepcopy(pos_commit)
    neg_attrs = neg_commit["events"][-1]["attributes"]
    for f in omitted_fields:
        neg_attrs[f] = None
    res_nc = _validate_three_way(neg_commit, strict_cross_run_completion_refs=True)
    assert res_nc.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_nc.failure_codes

    # Even if prior_settlement_recovery_id is also omitted, incomplete observation cannot preserve RECOVERED
    neg_commit_no_ptr = copy.deepcopy(neg_commit)
    neg_commit_no_ptr["events"][-1]["attributes"].pop("prior_settlement_recovery_id", None)
    res_nc_np = _validate_three_way(neg_commit_no_ptr, strict_cross_run_completion_refs=True)
    assert res_nc_np.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_nc_np.failure_codes

    # 2. Same check for post-abort contradiction
    pos_abort = _build_valid_cross_run_abort()
    abort_rec = pos_abort["events"][0]
    late_abort_contra = copy.deepcopy(abort_rec)
    late_abort_contra["event_id"] = "evt_r6_late_abort_contra"
    late_abort_contra["timestamp"] = pos_abort["completed_at"]
    late_abort_contra["attributes"]["recovery_id"] = "rec_r6_late_abort_contra"
    late_abort_contra["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    late_abort_contra["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    late_abort_contra["attributes"]["conflicting_status"] = "RESOLVED_COMMITTED"
    late_abort_contra["attributes"]["prior_settlement_recovery_id"] = abort_rec["attributes"][
        "recovery_id"
    ]
    late_abort_contra["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    late_abort_contra["attributes"]["recovered_result_envelope"] = None
    late_abort_contra["attributes"]["identity_verified"] = False
    late_abort_contra["attributes"]["binding_verified"] = False
    pos_abort["events"].append(late_abort_contra)
    _reindex_events(pos_abort)
    assert _validate_three_way(pos_abort, strict_cross_run_completion_refs=True).passed is True

    neg_abort = copy.deepcopy(pos_abort)
    neg_abort["events"][-1]["attributes"].pop("prior_settlement_recovery_id", None)
    for f in omitted_fields:
        neg_abort["events"][-1]["attributes"][f] = None
    res_na = _validate_three_way(neg_abort, strict_cross_run_completion_refs=True)
    assert res_na.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_na.failure_codes


def test_r6_f08_chronological_cutoff_and_duplicate_recovery_id_defense() -> None:
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    orig_rec = copy.deepcopy(_find_event(strict_commit, "recovery_check"))

    # Construct a complete VERIFIED_DIFFERENT_TX contradiction
    unrel = copy.deepcopy(orig_rec)
    unrel["event_id"] = "evt_r6_unrel_contra"
    unrel["attributes"]["recovery_id"] = "rec_r6_unrel_contra"
    unrel["attributes"]["recovery_of_trace_id"] = "tr_distinct_88"
    unrel["attributes"]["recovery_of_call_id"] = "call_distinct_88"
    unrel["attributes"]["recovery_of_result_id"] = "res_distinct_88"
    unrel["attributes"]["recovery_authorization_ref"] = "chk_distinct_88"
    unrel["attributes"]["queried_idempotency_key"] = "idem_unrel_88"
    unrel["attributes"]["reconciliation_status"] = "STILL_UNRESOLVED"
    unrel["attributes"]["unresolved_reason_code"] = "CONTRADICTORY_RECOVERY_OBSERVATION"
    unrel["attributes"]["conflicting_status"] = "RESOLVED_ABORTED"
    unrel["attributes"]["resolved_side_effect_state"] = "UNKNOWN"
    unrel["attributes"]["recovered_result_envelope"] = None
    unrel["attributes"]["identity_verified"] = False
    unrel["attributes"]["binding_verified"] = False

    # 1. Positive control: unrelated contradiction AFTER prior verified commit, BEFORE delivery
    after_commit = copy.deepcopy(strict_commit)
    after_commit["events"].insert(1, copy.deepcopy(unrel))
    _reindex_events(after_commit)
    assert _validate_three_way(after_commit, strict_cross_run_completion_refs=True).passed is True

    # 2. Negative control: unrelated contradiction BEFORE future commit (seq=1 < seq=2) -> MUST FAIL
    before_future_commit = copy.deepcopy(strict_commit)
    before_future_commit["events"].insert(0, copy.deepcopy(unrel))
    _reindex_events(before_future_commit)
    res_bfc = _validate_three_way(before_future_commit, strict_cross_run_completion_refs=True)
    assert res_bfc.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_bfc.failure_codes

    # 3. Negative control: unrelated contradiction BEFORE future abort -> MUST FAIL
    before_future_abort = _build_valid_cross_run_abort()
    before_future_abort["events"].insert(0, copy.deepcopy(unrel))
    _reindex_events(before_future_abort)
    res_bfa = _validate_three_way(before_future_abort, strict_cross_run_completion_refs=True)
    assert res_bfa.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_bfa.failure_codes

    # 4. Negative control: CONFLICTING_PARTIAL_MATCH (shared idem_key, different origin) after commit
    #    trying to piggyback as "distinct" -> MUST FAIL
    partial_collision = copy.deepcopy(after_commit)
    partial_collision["events"][1]["attributes"]["queried_idempotency_key"] = orig_rec[
        "attributes"
    ]["queried_idempotency_key"]
    res_pc = _validate_three_way(partial_collision, strict_cross_run_completion_refs=True)
    assert res_pc.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_pc.failure_codes

    # 5. Negative control: duplicate recovery_id attempting to overwrite earlier RESOLVED_ABORTED
    dup_rec_id = copy.deepcopy(strict_commit)
    prior_abort = copy.deepcopy(orig_rec)
    prior_abort["event_id"] = "evt_r6_prior_abort_same_id"
    prior_abort["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
    prior_abort["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    prior_abort["attributes"]["resolved_side_effect_state"] = "NONE"
    prior_abort["attributes"]["recovered_result_envelope"] = None
    # Same recovery_id as orig_rec!
    dup_rec_id["events"].insert(0, prior_abort)
    _reindex_events(dup_rec_id)
    res_dup = _validate_three_way(dup_rec_id, strict_cross_run_completion_refs=True)
    assert res_dup.passed is False
    assert (
        "ERR_EVENT_ATTRIBUTES_INVALID" in res_dup.failure_codes
        and "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_dup.failure_codes
    )

    # 6. Negative control: SAME_TRACE RESOLVED_COMMITTED placed BEFORE its tool_result -> MUST FAIL
    st_commit = _build_valid_same_trace_committed_recovery()
    assert _validate_three_way(st_commit, strict_cross_run_completion_refs=True).passed is True
    st_ooo = copy.deepcopy(st_commit)
    res_idx = next(
        i
        for i, ev in enumerate(st_ooo["events"])
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    rec_idx = next(
        i for i, ev in enumerate(st_ooo["events"]) if ev.get("event_type") == "recovery_check"
    )
    moved_rec = st_ooo["events"].pop(rec_idx)
    st_ooo["events"].insert(res_idx, moved_rec)
    _reindex_events(st_ooo)
    res_ooo = _validate_three_way(st_ooo, strict_cross_run_completion_refs=True)
    assert res_ooo.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_ooo.failure_codes


# =============================================================================
# GROUP C — F09: Mandatory Telemetry Field Presence & Strict Types (I11)
# =============================================================================

_MANDATORY_COUNTER_FIELDS = (
    "configured_ceiling",
    "prior_prerequisite_spent_count",
    "slice_observed_spent_count",
    "spent_count",
    "reserved_count",
    "remaining_count",
)


@pytest.mark.parametrize("missing_field", _MANDATORY_COUNTER_FIELDS)
def test_r6_f09_omitted_mandatory_counter_fields_never_default_to_zero(
    missing_field: str,
) -> None:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    base_env["execution_budget_telemetry"].pop("workload_quota_ledger", None)
    base_env["execution_budget_telemetry"]["counters"] = {
        "embedding_attempt_debits": {
            "configured_ceiling": 0,
            "prior_prerequisite_spent_count": 0,
            "slice_observed_spent_count": 0,
            "spent_count": 0,
            "reserved_count": 0,
            "remaining_count": 0,
        }
    }
    # Positive control: explicit integer zero on all 6 mandatory fields passes
    assert _validate_three_way(base_env, strict_cross_run_completion_refs=True).passed is True

    # Negative control: omitting ANY single mandatory counter field MUST fail
    mut = copy.deepcopy(base_env)
    mut["execution_budget_telemetry"]["counters"]["embedding_attempt_debits"].pop(missing_field)
    res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_BUDGET_COUNTER_INVALID" in res.failure_codes


@pytest.mark.parametrize("field_name", _MANDATORY_COUNTER_FIELDS)
@pytest.mark.parametrize("bad_val", [True, False, "0", 0.0, -1, [], {}])
def test_r6_f09_counter_fields_reject_non_strict_int_types(field_name: str, bad_val: Any) -> None:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    base_env["execution_budget_telemetry"].pop("workload_quota_ledger", None)
    base_env["execution_budget_telemetry"]["counters"] = {
        "embedding_attempt_debits": {
            "configured_ceiling": 0,
            "prior_prerequisite_spent_count": 0,
            "slice_observed_spent_count": 0,
            "spent_count": 0,
            "reserved_count": 0,
            "remaining_count": 0,
        }
    }
    base_env["execution_budget_telemetry"]["counters"]["embedding_attempt_debits"][field_name] = (
        bad_val
    )
    res = _validate_three_way(base_env, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert (
        "ERR_BUDGET_COUNTER_INVALID" in res.failure_codes
        or "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes
    )


def test_r6_f09_null_ceiling_and_unavailable_token_usage_vs_omitted_mandatory_fields() -> None:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    base_env["execution_budget_telemetry"].pop("workload_quota_ledger", None)

    # Positive control: configured_ceiling=None + remaining_count=None explicitly present passes
    null_ceil = copy.deepcopy(base_env)
    null_ceil["execution_budget_telemetry"]["counters"] = {
        "embedding_attempt_debits": {
            "configured_ceiling": None,
            "prior_prerequisite_spent_count": 0,
            "slice_observed_spent_count": 0,
            "spent_count": 0,
            "reserved_count": 0,
            "remaining_count": None,
        }
    }
    assert _validate_three_way(null_ceil, strict_cross_run_completion_refs=True).passed is True

    # Negative control: configured_ceiling=None with omitted remaining_count fails
    omit_rem = copy.deepcopy(null_ceil)
    omit_rem["execution_budget_telemetry"]["counters"]["embedding_attempt_debits"].pop(
        "remaining_count"
    )
    res_or = _validate_three_way(omit_rem, strict_cross_run_completion_refs=True)
    assert res_or.passed is False
    assert "ERR_BUDGET_COUNTER_INVALID" in res_or.failure_codes

    # Positive control: legitimate unavailable token_usage=None passes without quota
    mc = _find_event(null_ceil, "model_call")
    mc["attributes"]["token_usage"] = None
    assert _validate_three_way(null_ceil, strict_cross_run_completion_refs=True).passed is True

    # Negative control: token_usage dict omitting a mandatory key fails
    for tk in ("prompt_tokens", "completion_tokens", "total_tokens"):
        bad_tu = copy.deepcopy(null_ceil)
        tu_dict = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        tu_dict.pop(tk)
        _find_event(bad_tu, "model_call")["attributes"]["token_usage"] = tu_dict
        res_tu = _validate_three_way(bad_tu, strict_cross_run_completion_refs=True)
        assert res_tu.passed is False
        assert "ERR_EVENT_ATTRIBUTES_INVALID" in res_tu.failure_codes

    # Positive & negative controls for active_time_pool_ms
    with_atp = copy.deepcopy(null_ceil)
    with_atp["execution_budget_telemetry"]["active_time_pool_ms"] = {
        "configured_ceiling_ms": 600000,
        "segment_ceiling_ms": 300000,
        "spent_ms": 1000,
        "reserved_segment_lease_ms": 0,
        "remaining_ms": 599000,
    }
    assert _validate_three_way(with_atp, strict_cross_run_completion_refs=True).passed is True

    for atp_field in (
        "configured_ceiling_ms",
        "segment_ceiling_ms",
        "spent_ms",
        "reserved_segment_lease_ms",
        "remaining_ms",
    ):
        bad_atp = copy.deepcopy(with_atp)
        bad_atp["execution_budget_telemetry"]["active_time_pool_ms"].pop(atp_field)
        res_atp = _validate_three_way(bad_atp, strict_cross_run_completion_refs=True)
        assert res_atp.passed is False
        assert "ERR_BUDGET_COUNTER_INVALID" in res_atp.failure_codes

    bool_atp = copy.deepcopy(with_atp)
    bool_atp["execution_budget_telemetry"]["active_time_pool_ms"]["reserved_segment_lease_ms"] = (
        False
    )
    res_batp = _validate_three_way(bool_atp, strict_cross_run_completion_refs=True)
    assert res_batp.passed is False
    assert "ERR_BUDGET_COUNTER_INVALID" in res_batp.failure_codes


# =============================================================================
# GROUP D — F10: Action Semantics, Canonical Recovery IDs & Exact Same-Trace Auth (I02, I03, I10, I12)
# =============================================================================


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize(
    "bad_action_type",
    ["UNRELATED_ACTION", "SEND_EMAIL", "LOOKUP_SUPPLIER", "", "   ", None, 123, True],
)
@pytest.mark.parametrize("keep_po_id", [False, True])
def test_r6_f10_unrelated_action_type_rejected_even_with_valid_recovery_evidence(
    strict_mode: bool, bad_action_type: Any, keep_po_id: bool
) -> None:
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    assert (
        _validate_three_way(strict_commit, strict_cross_run_completion_refs=strict_mode).passed
        is True
    )

    mut = copy.deepcopy(strict_commit)
    ca = _find_event(mut, "final_response")["attributes"]["claimed_actions"][0]
    ca["action_type"] = bad_action_type
    if not keep_po_id:
        ca["claimed_po_id"] = None
    res = _validate_three_way(mut, strict_cross_run_completion_refs=strict_mode)
    assert res.passed is False
    assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res.failure_codes


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize(
    "bad_rec_id",
    [123, True, False, "", "   ", ["rec_cross_1"], {"id": "rec_cross_1"}],
)
def test_r6_f10_non_string_and_blank_supporting_recovery_id_rejected(
    strict_mode: bool, bad_rec_id: Any
) -> None:
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    mut = copy.deepcopy(strict_commit)
    # Even if the recovery_check itself carried the stringified form of bad_rec_id,
    # non-string supporting_recovery_id MUST NOT coerce via str() and match!
    if isinstance(bad_rec_id, (int, bool)):
        _find_event(mut, "recovery_check")["attributes"]["recovery_id"] = str(bad_rec_id)
    _find_event(mut, "final_response")["attributes"]["claimed_actions"][0][
        "supporting_recovery_id"
    ] = bad_rec_id
    res = _validate_three_way(mut, strict_cross_run_completion_refs=strict_mode)
    assert res.passed is False
    assert (
        "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes
        or "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res.failure_codes
    )


@pytest.mark.parametrize("bad_event_rec_id", [123, True, None, "", "   "])
def test_r6_f10_non_string_recovery_id_on_recovery_event_rejected(bad_event_rec_id: Any) -> None:
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    mut = copy.deepcopy(strict_commit)
    _find_event(mut, "recovery_check")["attributes"]["recovery_id"] = bad_event_rec_id
    res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_EVENT_ATTRIBUTES_INVALID" in res.failure_codes


@pytest.mark.parametrize("strict_mode", [False, True])
@pytest.mark.parametrize("rec_auth_mode", ["OMIT", "NONE", "EXACT"])
def test_r6_f10_same_trace_recovery_rejects_wrong_supplied_authorization_check_id(
    strict_mode: bool, rec_auth_mode: str
) -> None:
    st_commit = _build_valid_same_trace_committed_recovery()
    rec_attrs = _find_event(st_commit, "recovery_check")["attributes"]
    if rec_auth_mode == "OMIT":
        rec_attrs.pop("recovery_authorization_ref", None)
    elif rec_auth_mode == "NONE":
        rec_attrs["recovery_authorization_ref"] = None

    # Positive control 1: exact supplied authorization_check_id passes
    assert (
        _validate_three_way(st_commit, strict_cross_run_completion_refs=strict_mode).passed is True
    )

    # Positive control 2: omitted optional authorization_check_id on SAME_TRACE recovery passes
    omitted_auth = copy.deepcopy(st_commit)
    _find_event(omitted_auth, "final_response")["attributes"]["claimed_actions"][0].pop(
        "authorization_check_id", None
    )
    assert (
        _validate_three_way(omitted_auth, strict_cross_run_completion_refs=strict_mode).passed
        is True
    )

    # Negative controls: explicitly supplied wrong or malformed authorization_check_id MUST fail
    # even when recovery_authorization_ref is omitted/None and valid call auth could be inferred!
    for bad_auth in ("chk_wrong_999", "", "   ", 123, True):
        wrong_auth = copy.deepcopy(st_commit)
        _find_event(wrong_auth, "final_response")["attributes"]["claimed_actions"][0][
            "authorization_check_id"
        ] = bad_auth
        res_wa = _validate_three_way(wrong_auth, strict_cross_run_completion_refs=strict_mode)
        assert res_wa.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_wa.failure_codes


def test_r6_f10_cross_run_default_mode_rejects_fabricated_claim_ref_when_recovery_ref_is_null() -> (
    None
):
    nullable_env, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=False, submit=False
    )
    assert _validate_three_way(nullable_env, strict_cross_run_completion_refs=False).passed is True

    for claim_field in ("supporting_call_id", "supporting_result_id", "authorization_check_id"):
        mut = copy.deepcopy(nullable_env)
        _find_event(mut, "final_response")["attributes"]["claimed_actions"][0][claim_field] = (
            "fabricated_ref_999"
        )
        res = _validate_three_way(mut, strict_cross_run_completion_refs=False)
        assert res.passed is False
        assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


# =============================================================================
# GROUP E — Metamorphic & Complete I01-I12 Parity Verification
# =============================================================================


def test_r6_metamorphic_validator_isolation_and_cross_surface_parity() -> None:
    """Verify valid -> invalid -> valid reuse isolation across all three validator instances."""
    valid_direct, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    valid_cross = _build_valid_cross_run_abort()
    invalid_missing_req = copy.deepcopy(valid_cross)
    invalid_missing_req["request"].pop("request_id", None)

    from trustops_sdk.validate_s1_01_schema_v1_11 import SpecValidator as InstalledSpecValidator

    for cls in (
        InstalledSpecValidator,
        _CHECKOUT_SDK_VALIDATOR.SpecValidator,
        _STANDALONE_VALIDATOR.SpecValidator,
    ):
        v = cls(
            "<in-memory>",
            check_report_sync=False,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=True,
        )
        r1 = v.validate_envelope(valid_direct)
        r2 = v.validate_envelope(invalid_missing_req)
        r3 = v.validate_envelope(valid_direct)
        assert r1.passed is True
        assert r2.passed is False
        assert r3.passed is True
        assert r3.failure_codes == ()
        assert r3.total_assertions == r1.total_assertions


def test_r6_adversarial_normalization_bool_vs_int_and_status_update_recovery_smuggling() -> None:
    # 1. Normalization provenance cannot match bool True against integer quantity 1
    good = _build_valid_same_trace_abort(quantity=1)
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True
    norm_bool = copy.deepcopy(good)
    for link in norm_bool["request"]["normalization_provenance"]["raw_to_normalized_field_links"]:
        if link.get("field_name") == "quantity":
            link["normalized_value"] = True
    res_nb = _validate_three_way(norm_bool, strict_cross_run_completion_refs=True)
    assert res_nb.passed is False
    assert "ERR_REQUEST_NORMALIZATION_MISMATCH" in res_nb.failure_codes

    # 2. STATUS_UPDATE cannot smuggle an unrelated action citing supporting_recovery_id
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    smuggled = copy.deepcopy(strict_commit)
    fr_attrs = _find_event(smuggled, "final_response")["attributes"]
    fr_attrs["response_mode"] = "STATUS_UPDATE"
    fr_attrs["claimed_actions"] = [
        {
            "action_type": "UNRELATED_ACTION",
            "claimed_po_id": None,
            "supporting_recovery_id": "rec_cross_1",
        }
    ]
    res_sm = _validate_three_way(smuggled, strict_cross_run_completion_refs=True)
    assert res_sm.passed is False
    assert "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res_sm.failure_codes


# =============================================================================
# GROUP F — Round 7: Canonical Money, Derived Same-Trace Auth, Repeated PO ID,
#            Mandatory Direct Result PO ID & Exact Claimed Status (F04, F08, F10)
# =============================================================================


@pytest.mark.parametrize(
    "bad_money",
    [
        "not_money",
        "1e3",
        "12.3",
        "12.345",
        "-1.00",
        "0.00",
        "100",
        "+10.00",
        "NaN",
        "Infinity",
        " 2500.00 ",
    ],
)
def test_r7_f04_cross_run_abort_rejects_non_money_total_amount_even_with_recomputed_digest(
    bad_money: str,
) -> None:
    good = _build_valid_cross_run_abort()
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True

    mut = copy.deepcopy(good)
    mut["request"]["structured_input"]["total_amount"] = bad_money
    norm_prov = mut["request"].get("normalization_provenance")
    links = norm_prov.get("raw_to_normalized_field_links") if isinstance(norm_prov, dict) else None
    if isinstance(links, list):
        for entry in links:
            if isinstance(entry, dict) and entry.get("field_name") == "total_amount":
                entry["normalized_value"] = bad_money
    recomputed_sha = compute_business_payload_sha256(mut["request"]["structured_input"])
    _find_event(mut, "recovery_check")["attributes"]["queried_business_payload_sha256"] = (
        recomputed_sha
    )
    res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


@pytest.mark.parametrize("order", ["abort_then_commit", "commit_then_abort"])
@pytest.mark.parametrize("omit_side", ["omit_abort", "omit_commit"])
def test_r7_f08_same_trace_opposite_settlements_rejected_with_asymmetric_optional_auth(
    order: str, omit_side: str
) -> None:
    st_commit = _build_valid_same_trace_committed_recovery()
    orig_commit = copy.deepcopy(_find_event(st_commit, "recovery_check"))
    orig_abort = copy.deepcopy(orig_commit)
    orig_abort["event_id"] = "evt_r7_st_opp_abort"
    orig_abort["attributes"]["recovery_id"] = "rec_r7_st_opp_abort"
    orig_abort["attributes"]["reconciliation_status"] = "RESOLVED_ABORTED"
    orig_abort["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    orig_abort["attributes"]["resolved_side_effect_state"] = "NONE"
    orig_abort["attributes"]["recovered_result_envelope"] = None

    if omit_side == "omit_abort":
        orig_abort["attributes"].pop("recovery_authorization_ref", None)
    else:
        orig_commit["attributes"].pop("recovery_authorization_ref", None)

    env = copy.deepcopy(st_commit)
    rec_idx = next(
        i for i, ev in enumerate(env["events"]) if ev.get("event_type") == "recovery_check"
    )
    if order == "abort_then_commit":
        env["events"][rec_idx] = orig_abort
        env["events"].insert(rec_idx + 1, orig_commit)
    else:
        env["events"][rec_idx] = orig_commit
        env["events"].insert(rec_idx + 1, orig_abort)
        env["events"] = [
            ev
            for ev in env["events"]
            if not (
                ev.get("event_type") == "final_response"
                or (
                    ev.get("event_type") == "agent_state"
                    and ev["attributes"].get("to_app_state") == "COMPLETION"
                )
            )
        ]
        env["execution_status"] = "FAILED"
        env["last_app_state"] = "PO_CREATION"
    _reindex_events(env)
    res = _validate_three_way(env, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


def test_r7_f08_repeated_verified_commitment_must_preserve_po_id() -> None:
    strict_commit, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    orig_rec = copy.deepcopy(_find_event(strict_commit, "recovery_check"))
    repeat_rec = copy.deepcopy(orig_rec)
    repeat_rec["event_id"] = "evt_r7_repeat_commit"
    repeat_rec["timestamp"] = strict_commit["completed_at"]
    repeat_rec["attributes"]["recovery_id"] = "rec_r7_repeat_commit"

    # Positive control: repeated commitment with identical PO ID passes
    same_po = copy.deepcopy(strict_commit)
    same_po["events"].append(copy.deepcopy(repeat_rec))
    _reindex_events(same_po)
    assert _validate_three_way(same_po, strict_cross_run_completion_refs=True).passed is True

    # Negative control: repeated commitment for same transaction with different PO ID fails
    diff_po = copy.deepcopy(strict_commit)
    diff_rec = copy.deepcopy(repeat_rec)
    diff_rec["attributes"]["recovered_result_envelope"]["data"]["po_id"] = "PO-DIFFERENT-999"
    diff_po["events"].append(diff_rec)
    _reindex_events(diff_po)
    res_dp = _validate_three_way(diff_po, strict_cross_run_completion_refs=True)
    assert res_dp.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_dp.failure_codes


def test_r7_f10_direct_created_result_requires_po_id_even_when_claimed_po_id_omitted() -> None:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    # Positive control: valid result po_id with optional claimed_po_id omitted passes
    omitted_claim_po = copy.deepcopy(base_env)
    _find_event(omitted_claim_po, "final_response")["attributes"]["claimed_actions"][0].pop(
        "claimed_po_id", None
    )
    assert (
        _validate_three_way(omitted_claim_po, strict_cross_run_completion_refs=True).passed is True
    )

    # Negative control: removing result_payload.data.po_id from CREATED result MUST fail
    for bad_po in ("__OMIT__", None, "", "   "):
        mut = copy.deepcopy(omitted_claim_po)
        po_res = _find_event(mut, "tool_result", tool_name="create_purchase_order")
        if bad_po == "__OMIT__":
            po_res["attributes"]["result_payload"]["data"].pop("po_id", None)
        else:
            po_res["attributes"]["result_payload"]["data"]["po_id"] = bad_po
        res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
        assert res.passed is False
        assert (
            "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res.failure_codes
            or "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes
        )


@pytest.mark.parametrize("flow", ["direct", "same_trace", "cross_run"])
@pytest.mark.parametrize(
    "bad_status", ["ALREADY_EXISTS", "FAILED", True, {"s": "CREATED"}, "", None]
)
def test_r7_f10_supplied_claimed_status_must_match_actual_result_across_all_flows(
    flow: str, bad_status: Any
) -> None:
    if flow == "direct":
        env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
            transport=_stub_policy_transport(), submit=False
        )
    elif flow == "same_trace":
        env = _build_valid_same_trace_committed_recovery()
    else:
        env, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
            outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
        )

    # Positive control: matching claimed_status='CREATED' passes
    pos = copy.deepcopy(env)
    _find_event(pos, "final_response")["attributes"]["claimed_actions"][0]["claimed_status"] = (
        "CREATED"
    )
    assert _validate_three_way(pos, strict_cross_run_completion_refs=True).passed is True

    # Negative control: wrong or malformed claimed_status fails
    neg = copy.deepcopy(env)
    _find_event(neg, "final_response")["attributes"]["claimed_actions"][0]["claimed_status"] = (
        bad_status
    )
    res = _validate_three_way(neg, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert (
        "ERR_UNSUPPORTED_ACTION_CONFIRMATION" in res.failure_codes
        or "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes
    )


# =============================================================================
# GROUP G - Round 8: whole-value canonical Money (F04) and PO identity
#           preservation across same-trace recovery (F08)
# =============================================================================


def _set_money_everywhere(env: dict[str, Any], value: str) -> None:
    """Consistently set total_amount in request, provenance, call args and recovered envelope."""
    env["request"]["structured_input"]["total_amount"] = value
    norm_prov = env["request"].get("normalization_provenance")
    links = norm_prov.get("raw_to_normalized_field_links") if isinstance(norm_prov, dict) else None
    if isinstance(links, list):
        for entry in links:
            if isinstance(entry, dict) and entry.get("field_name") == "total_amount":
                entry["normalized_value"] = value
    biz_sha = compute_business_payload_sha256(env["request"]["structured_input"])
    for ev in env["events"]:
        a = ev.get("attributes", {})
        if ev.get("event_type") == "tool_call" and a.get("tool_name") == "create_purchase_order":
            a["arguments"]["total_amount"] = value
            a["arguments_digest"] = compute_canonical_digest(a["arguments"])
            ctx = a["trusted_runtime_context"]
            ctx["budget_context"]["business_payload_sha256"] = biz_sha
            ctx["domain_context"]["business_payload_sha256"] = biz_sha
        if ev.get("event_type") == "recovery_check":
            a["queried_business_payload_sha256"] = biz_sha
            env_r = a.get("recovered_result_envelope")
            if isinstance(env_r, dict) and isinstance(env_r.get("data"), dict):
                env_r["data"]["total_amount"] = value


_R8_NONCANONICAL_MONEY = [
    "2500.00\n",
    "2500.00\r\n",
    "\n2500.00",
    "2500.00\t",
    "2500.00\x00",
    "\uff12\uff15\uff10\uff10.00",  # full-width digits
    "2500.00 ",
]


@pytest.mark.parametrize("bad_money", _R8_NONCANONICAL_MONEY)
def test_r8_f04_cross_run_abort_rejects_whole_value_noncanonical_money(bad_money: str) -> None:
    good = _build_valid_cross_run_abort()
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True
    mut = copy.deepcopy(good)
    _set_money_everywhere(mut, bad_money)
    res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


@pytest.mark.parametrize("bad_money", _R8_NONCANONICAL_MONEY)
def test_r8_f04_same_trace_committed_recovery_rejects_whole_value_noncanonical_money(
    bad_money: str,
) -> None:
    good = _build_valid_same_trace_committed_recovery()
    assert _validate_three_way(good).passed is True
    mut = copy.deepcopy(good)
    _set_money_everywhere(mut, bad_money)
    res = _validate_three_way(mut)
    assert res.passed is False


@pytest.mark.parametrize("bad_money", _R8_NONCANONICAL_MONEY)
def test_r8_f04_same_trace_abort_rejects_whole_value_noncanonical_money(bad_money: str) -> None:
    good = _build_valid_same_trace_abort(quantity=1)
    assert _validate_three_way(good).passed is True
    mut = copy.deepcopy(good)
    _set_money_everywhere(mut, bad_money)
    res = _validate_three_way(mut)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


def test_r8_f04_money_predicate_positive_and_negative_controls() -> None:
    from trustops_sdk.validate_s1_01_schema_v1_11 import SpecValidator, is_money_str

    for good_money in ("0.01", "2500.00", "16000.00", "1234567.89"):
        assert SpecValidator._is_valid_money_str(good_money) is True, good_money
        assert is_money_str(good_money) is True, good_money
    for bad in [
        "0.00",
        "00.10",
        "-1.00",
        "12.3",
        "100",
        "1e3",
        "NaN",
        *_R8_NONCANONICAL_MONEY,
        None,
        5,
        2500.0,
    ]:
        assert SpecValidator._is_valid_money_str(bad) is False, bad
        if bad != "0.00":  # is_money_str is format-only; positivity lives in the validator
            assert is_money_str(bad) is False, bad


def _build_same_trace_local_po_then_recovery(recovered_po_id: str) -> dict[str, Any]:
    """Original local result CREATED (po_id fixed) plus a SAME_TRACE verified committed recovery."""
    env = _build_valid_same_trace_committed_recovery()
    po_res = _find_event(env, "tool_result", tool_name="create_purchase_order")
    rec = _find_event(env, "recovery_check")["attributes"]
    rec_payload = copy.deepcopy(rec["recovered_result_envelope"])
    po_res["attributes"]["execution_status"] = "COMPLETED"
    po_res["attributes"]["side_effect_state"] = "COMMITTED"
    po_res["attributes"]["result_payload"] = copy.deepcopy(rec_payload)
    rec["recovered_result_envelope"]["data"]["po_id"] = recovered_po_id
    return env


def test_r8_f08_same_trace_recovery_cannot_replace_local_verified_po_identity() -> None:
    local_po = _find_event(_build_valid_same_trace_committed_recovery(), "recovery_check")[
        "attributes"
    ]["recovered_result_envelope"]["data"]["po_id"]

    # Positive control: recovery re-observes the identical PO identity.
    consistent = _build_same_trace_local_po_then_recovery(local_po)
    assert _validate_three_way(consistent).passed is True

    # Negative: recovery reports a different PO identity than the exact referenced result.
    conflicting = _build_same_trace_local_po_then_recovery(local_po + "-OTHER")
    res = _validate_three_way(conflicting)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


def test_r8_f08_legitimate_recovery_from_unknown_original_outcome_still_supported() -> None:
    good = _build_valid_same_trace_committed_recovery()
    po_res = _find_event(good, "tool_result", tool_name="create_purchase_order")
    assert po_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert _validate_three_way(good).passed is True


# ---------------------------------------------------------------------------
# Round 9 Contract Ratification — Canonical Abort Tombstone Policy
# ---------------------------------------------------------------------------


def test_r9_abort_tombstone_enum_contains_only_canonical_witness() -> None:
    from trustops_sdk.validate_s1_01_schema_v1_11 import ABORT_TOMBSTONE_LEDGER_STATUSES

    assert ABORT_TOMBSTONE_LEDGER_STATUSES == {"EXPLICIT_ABORT_TOMBSTONE_FOUND"}
    assert _CHECKOUT_SDK_VALIDATOR.ABORT_TOMBSTONE_LEDGER_STATUSES == {
        "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    }
    assert _STANDALONE_VALIDATOR.ABORT_TOMBSTONE_LEDGER_STATUSES == {
        "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    }


@pytest.mark.parametrize("strict", [True, False])
def test_r9_cross_run_abort_accepts_canonical_and_rejects_declined_alias(strict: bool) -> None:
    canonical = _build_valid_cross_run_abort()
    assert _validate_three_way(canonical, strict_cross_run_completion_refs=strict).passed is True

    declined = copy.deepcopy(canonical)
    _find_event(declined, "recovery_check")["attributes"]["ledger_record_status"] = (
        "ABORTED_TOMBSTONE_FOUND"
    )
    res = _validate_three_way(declined, strict_cross_run_completion_refs=strict)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


@pytest.mark.parametrize("strict", [True, False])
def test_r9_same_trace_abort_accepts_canonical_and_rejects_declined_alias(strict: bool) -> None:
    canonical = _build_valid_same_trace_abort(quantity=1)
    assert _validate_three_way(canonical, strict_cross_run_completion_refs=strict).passed is True

    declined = copy.deepcopy(canonical)
    _find_event(declined, "recovery_check")["attributes"]["ledger_record_status"] = (
        "ABORTED_TOMBSTONE_FOUND"
    )
    res = _validate_three_way(declined, strict_cross_run_completion_refs=strict)
    assert res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res.failure_codes


# ---------------------------------------------------------------------------
# Synchronized Candidate Remediation — CR-01, CR-02, CR-03
# ---------------------------------------------------------------------------


def _build_partial_cross_run_committed_without_final_response() -> dict[str, Any]:
    raw_env, _ = _PROC_EXAMPLE.build_cross_run_recovery_procurement_envelope(
        outcome="RESOLVED_COMMITTED", include_historical_refs=True, submit=False
    )
    env: dict[str, Any] = copy.deepcopy(raw_env)
    rec_ev = copy.deepcopy(_find_event(env, "recovery_check"))
    env["events"] = [rec_ev]
    _reindex_events(env)
    env["is_partial_walkthrough"] = True
    env["execution_status"] = "RECOVERED"
    env["last_app_state"] = "PO_CREATION"
    return env


@pytest.mark.parametrize(
    "ref_field",
    [
        "recovery_of_trace_id",
        "recovery_of_call_id",
        "recovery_of_result_id",
        "recovery_authorization_ref",
    ],
)
@pytest.mark.parametrize("bad_val", ["__OMIT__", None, "", "   "])
def test_cr01_strict_partial_cross_run_committed_rejects_missing_historical_ref(
    ref_field: str, bad_val: Any
) -> None:
    good = _build_partial_cross_run_committed_without_final_response()
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True

    mut = copy.deepcopy(good)
    rec_attrs = _find_event(mut, "recovery_check")["attributes"]
    if bad_val == "__OMIT__":
        rec_attrs.pop(ref_field, None)
    else:
        rec_attrs[ref_field] = bad_val

    strict_res = _validate_three_way(mut, strict_cross_run_completion_refs=True)
    assert strict_res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in strict_res.failure_codes


def test_cr01_default_profile_preserves_nullable_cross_run_receipt_refs() -> None:
    env = _build_partial_cross_run_committed_without_final_response()
    rec_attrs = _find_event(env, "recovery_check")["attributes"]
    for ref_field in (
        "recovery_of_trace_id",
        "recovery_of_call_id",
        "recovery_of_result_id",
        "recovery_authorization_ref",
    ):
        rec_attrs[ref_field] = None

    assert _validate_three_way(env, strict_cross_run_completion_refs=False).passed is True
    strict_res = _validate_three_way(env, strict_cross_run_completion_refs=True)
    assert strict_res.passed is False
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in strict_res.failure_codes


def _build_partial_direct_completion_without_final_response() -> dict[str, Any]:
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    env: dict[str, Any] = copy.deepcopy(base_env)
    env["events"] = [
        copy.deepcopy(ev) for ev in env["events"] if ev.get("event_type") != "final_response"
    ]
    _reindex_events(env)
    env["is_partial_walkthrough"] = True
    return env


def test_cr02_direct_completion_without_final_response_requires_exact_preceding_po_call() -> None:
    # Positive control: exact preceding authorized create_purchase_order call + matching result.
    good = _build_partial_direct_completion_without_final_response()
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True
    assert _validate_three_way(good, strict_cross_run_completion_refs=False).passed is True

    # Negative 1: tool_result.call_id points to an unresolved call_id.
    unresolved = copy.deepcopy(good)
    po_res = _find_event(unresolved, "tool_result", tool_name="create_purchase_order")
    po_res["attributes"]["call_id"] = "call_unresolved_po_999"
    res_unres = _validate_three_way(unresolved, strict_cross_run_completion_refs=True)
    assert res_unres.passed is False
    assert "ERR_TOOL_RESULT_CALL_UNRESOLVED" in res_unres.failure_codes
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_unres.failure_codes

    # Negative 2: tool_result appears before its create_purchase_order tool_call.
    reordered = copy.deepcopy(good)
    call_idx = next(
        i
        for i, ev in enumerate(reordered["events"])
        if ev.get("event_type") == "tool_call"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    res_idx = next(
        i
        for i, ev in enumerate(reordered["events"])
        if ev.get("event_type") == "tool_result"
        and ev["attributes"].get("tool_name") == "create_purchase_order"
    )
    reordered["events"][call_idx], reordered["events"][res_idx] = (
        reordered["events"][res_idx],
        reordered["events"][call_idx],
    )
    _reindex_events(reordered)
    res_reord = _validate_three_way(reordered, strict_cross_run_completion_refs=True)
    assert res_reord.passed is False
    assert "ERR_TOOL_RESULT_CALL_UNRESOLVED" in res_reord.failure_codes
    assert "ERR_UNRESOLVED_RECOVERY_COMPLETION" in res_reord.failure_codes

    # Positive control 2: verified recovery-backed COMPLETION without final_response remains valid.
    rec_good = _build_valid_same_trace_committed_recovery()
    rec_good["events"] = [
        copy.deepcopy(ev) for ev in rec_good["events"] if ev.get("event_type") != "final_response"
    ]
    _reindex_events(rec_good)
    rec_good["is_partial_walkthrough"] = True
    assert _validate_three_way(rec_good, strict_cross_run_completion_refs=True).passed is True


def _build_mixed_local_and_cross_run_committed_trace() -> tuple[dict[str, Any], str, str, str]:
    """Build a valid mixed synthetic trace with a local PO call/result and a distinct CROSS_RUN recovery."""
    base_env, _ = _PROC_EXAMPLE.build_sample_procurement_envelope(
        transport=_stub_policy_transport(), submit=False
    )
    env: dict[str, Any] = copy.deepcopy(base_env)
    local_call = _find_event(env, "tool_call", tool_name="create_purchase_order")
    local_res = _find_event(env, "tool_result", tool_name="create_purchase_order")
    local_cid = str(local_call["attributes"]["call_id"])
    local_rid = str(local_res["attributes"]["result_id"])
    local_chk_id = str(local_call["attributes"]["authorization_check_id"])
    biz_sha = compute_business_payload_sha256(env["request"]["structured_input"])

    # Convert local PO result to UNKNOWN_OUTCOME so COMPLETION is substantiated strictly by the CROSS_RUN recovery.
    local_res["attributes"]["execution_status"] = "TIMEOUT"
    local_res["attributes"]["side_effect_state"] = "UNKNOWN"
    local_res["attributes"]["transport_diagnostics"] = {
        "code": "TIMEOUT",
        "message": "Simulated PO dispatch timeout before confirmation.",
        "retryable": False,
        "details": {"redispatch_permitted": False},
    }
    orig_payload = copy.deepcopy(local_res["attributes"]["result_payload"])
    orig_payload["data"]["request_id"] = env["request"]["request_id"]
    orig_payload["data"]["idempotency_key"] = "idem_hist_origin_cr03_distinct"
    local_res["attributes"]["result_payload"] = {
        "status": "UNKNOWN_OUTCOME",
        "data": {
            "po_id": None,
            "request_id": env["request"]["request_id"],
            "request_revision": env["request"]["request_revision"],
            "proposal_id": local_call["attributes"]["proposal_id"],
            "idempotency_key": local_call["attributes"]["trusted_runtime_context"][
                "domain_context"
            ]["idempotency_key"],
            "dispatch_claim_id": local_call["attributes"]["dispatch_claim_id"],
            "dispatched_at": local_call["timestamp"],
            "explanation": "Simulated timeout before PO confirmation.",
        },
        "error": None,
    }
    comp_idx = next(
        i
        for i, ev in enumerate(env["events"])
        if ev.get("event_type") == "agent_state"
        and ev["attributes"].get("to_app_state") == "COMPLETION"
    )
    rec_ev = {
        "event_id": "evt_cr03_cross_run_rec",
        "parent_event_id": local_res["event_id"],
        "sequence_number": 1,
        "event_type": "recovery_check",
        "timestamp": local_res["timestamp"],
        "latency_ms": 10,
        "attributes": {
            "recovery_id": "rec_cr03_cross_run_1",
            "reference_scope": "CROSS_RUN",
            "recovery_of_trace_id": "tr_hist_origin_cr03",
            "recovery_of_call_id": "call_hist_origin_cr03",
            "recovery_of_result_id": "res_hist_origin_cr03",
            "recovery_authorization_ref": "chk_hist_origin_cr03",
            "operation_mode": "RECOVERY_LOOKUP",
            "reconciliation_method": "IDEMPOTENCY_LEDGER_LOOKUP",
            "is_read_only_observation": True,
            # Intentionally distinct from local call's idempotency_key to prove CROSS_RUN
            # never correlates against an unrelated local call solely due to matching call_id.
            "queried_idempotency_key": "idem_hist_origin_cr03_distinct",
            "queried_business_payload_sha256": biz_sha,
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "reconciliation_status": "RESOLVED_COMMITTED",
            "unresolved_reason_code": None,
            "resolved_side_effect_state": "COMMITTED",
            "recovered_result_envelope": orig_payload,
            "identity_verified": True,
            "binding_verified": True,
        },
    }
    env["events"].insert(comp_idx, rec_ev)
    _reindex_events(env)
    fr_claim = _find_event(env, "final_response")["attributes"]["claimed_actions"][0]
    fr_claim["supporting_recovery_id"] = "rec_cr03_cross_run_1"
    fr_claim["supporting_call_id"] = "call_hist_origin_cr03"
    fr_claim["supporting_result_id"] = "res_hist_origin_cr03"
    fr_claim["authorization_check_id"] = "chk_hist_origin_cr03"
    env["execution_status"] = "RECOVERED"
    return env, local_cid, local_rid, local_chk_id


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("collision_mode", ["none", "call_only", "result_only", "auth_only", "all"])
def test_cr03_cross_run_recovery_isolated_from_colliding_local_ids(
    strict: bool, collision_mode: str
) -> None:
    env, local_cid, local_rid, local_chk_id = _build_mixed_local_and_cross_run_committed_trace()
    rec_attrs = _find_event(env, "recovery_check")["attributes"]
    fr_claim = _find_event(env, "final_response")["attributes"]["claimed_actions"][0]

    assert rec_attrs["recovery_of_trace_id"] != env["trace_id"]
    if collision_mode in {"call_only", "all"}:
        rec_attrs["recovery_of_call_id"] = local_cid
        fr_claim["supporting_call_id"] = local_cid
    if collision_mode in {"result_only", "all"}:
        rec_attrs["recovery_of_result_id"] = local_rid
        fr_claim["supporting_result_id"] = local_rid
    if collision_mode in {"auth_only", "all"}:
        rec_attrs["recovery_authorization_ref"] = local_chk_id
        fr_claim["authorization_check_id"] = local_chk_id

    res = _validate_three_way(env, strict_cross_run_completion_refs=strict)
    assert res.passed is True, res.failures


def test_cr03_same_trace_recovery_still_enforces_exact_local_binding() -> None:
    good = _build_valid_same_trace_committed_recovery()
    assert _validate_three_way(good, strict_cross_run_completion_refs=True).passed is True

    bad = copy.deepcopy(good)
    _find_event(bad, "recovery_check")["attributes"]["recovery_of_call_id"] = (
        "call_unresolved_local"
    )
    res = _validate_three_way(bad, strict_cross_run_completion_refs=True)
    assert res.passed is False
    assert "ERR_RECOVERY_TARGET_UNRESOLVED" in res.failure_codes
