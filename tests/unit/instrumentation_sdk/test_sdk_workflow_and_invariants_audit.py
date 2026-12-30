"""Comprehensive workflow parity and invariant audit tests for TrustOps Instrumentation SDK."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from trustops_platform.application.ingest_trace import _validate_trace_structure
from trustops_sdk import (
    REDACTED_PLACEHOLDER,
    HttpTraceExporter,
    PolicyBindingMismatchError,
    PreToolPolicyStubClient,
    ProcurementRuntimeEmitter,
    RagRuntimeEmitter,
    SdkConfig,
    SpanBuilder,
    TrustOpsClient,
    compute_content_hash,
    redact_sensitive_fields,
)
from trustops_sdk.context import EventEmitter, TraceContext
from trustops_sdk.identifiers import compute_business_payload_sha256
from trustops_sdk.trustops_sdk import redact_sensitive_fields as legacy_redact_sensitive_fields
from trustops_sdk.validate_s1_01_schema_v1_11 import ALLOWED_EVENT_ATTR_KEYS, SpecValidator


def _run_l2(envelope: dict[str, Any]) -> tuple[list[dict[str, str]], set[str], int]:
    validator = SpecValidator("unused", check_report_sync=False)
    validator._validate_walkthrough(1, envelope)
    return validator.failures, set(validator.failure_codes), sum(validator.counts.values())


def _base_request(
    request_id: str = "req_audit_1",
    query: str = "Buy 3 Standing Desk from SUP-088 for USD 1500.00.",
) -> dict[str, Any]:
    links = [
        {
            "field_name": field_name,
            "raw_substring": raw_sub,
            "raw_char_span": {
                "start": query.index(raw_sub),
                "end": query.index(raw_sub) + len(raw_sub),
            },
            "normalized_value": val,
            "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
        }
        for field_name, raw_sub, val in (
            ("item_description", "Standing Desk", "Standing Desk"),
            ("supplier_id", "SUP-088", "SUP-088"),
            ("quantity", "3", 3),
            ("total_amount", "1500.00", "1500.00"),
            ("currency", "USD", "USD"),
        )
    ]
    return {
        "request_id": request_id,
        "request_revision": "rev_1",
        "user_query": query,
        "synthetic_data": True,
        "structured_input": {
            "item_description": "Standing Desk",
            "supplier_id": "SUP-088",
            "quantity": 3,
            "total_amount": "1500.00",
            "currency": "USD",
        },
        "normalization_provenance": {
            "normalizer_version": "req_norm_v1.0",
            "normalization_status": "VALID_NORMALIZED",
            "raw_to_normalized_field_links": links,
            "validation_findings": [],
        },
    }


def _open_agent_ctx(*, trace_id: str = "tr_audit_1") -> TraceContext:
    return TraceContext(
        trace_id=trace_id,
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        started_at="2026-11-20T10:00:00.000Z",
        versions={
            "provider": "gemini",
            "application_version": "proc_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "returned_model_version": "gemini-3.8-flash-001",
            "model_version": "gemini-3.8-flash",
            "prompt_version": "proc_v5",
            "retriever_version": "retriever_v2",
            "policy_kb_version": "kb_v3",
            "policy_bundle_version": "proc_policies_v1.0",
            "tool_schema_version": "proc_tools_v1.0",
        },
        request=_base_request(),
        execution_budget_telemetry={"step_count": 5, "fencing_token": 1},
    )


# ---------------------------------------------------------------------------
# 1. SdkConfig, SpanBuilder, redaction, HttpTraceExporter
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"api_base_url": ""},
        {"api_base_url": "ftp://localhost:8000"},
        {"api_base_url": "https://"},
        {"application_id": "   "},
        {"application_type": "invalid_type"},
        {"environment": "production"},
        {"ingestion_mode": "UNKNOWN_MODE"},
        {"schema_version": ""},
        {"timeout_seconds": 0},
        {"timeout_seconds": -1.5},
        {"timeout_seconds": True},
        {"timeout_seconds": math.nan},
        {"timeout_seconds": math.inf},
        {"versions": ["not", "a", "dict"]},
    ],
)
def test_sdk_config_rejects_invalid_inputs(bad_kwargs: dict[str, Any]) -> None:
    kwargs: dict[str, Any] = {
        "api_base_url": "http://127.0.0.1:8000",
        "application_id": "procurement-agent",
        "application_type": "agent",
    }
    kwargs.update(bad_kwargs)
    with pytest.raises(ValueError):
        SdkConfig(**kwargs)


def test_sdk_config_isolates_versions_from_external_mutation() -> None:
    external_versions: dict[str, Any] = {
        "policy_bundle_version": "proc_policies_v1.0",
        "effective_parameters": {"temperature": 0.0},
    }
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        versions=external_versions,
    )
    external_versions["policy_bundle_version"] = "MUTATED"
    external_versions["effective_parameters"]["temperature"] = 0.9

    assert cfg.versions["policy_bundle_version"] == "proc_policies_v1.0"
    assert cfg.versions["effective_parameters"]["temperature"] == 0.0


def test_span_builder_rejects_negative_and_bool_latency() -> None:
    span = SpanBuilder()
    with pytest.raises(ValueError, match="latency_ms"):
        span.finish(latency_ms=-1)
    with pytest.raises(ValueError, match="latency_ms"):
        span.finish(latency_ms=True)
    ok_env = span.finish(latency_ms=0)
    assert ok_env.latency_ms == 0


def test_redaction_covers_nested_tuples_in_both_modules() -> None:
    sample = (
        "ok",
        {
            "api_key": "test-marker-1",  # gitleaks:allow
            "nested": ({"authorization": "Bearer test-marker-2"}, "safe"),  # gitleaks:allow
        },
    )
    for fn in (redact_sensitive_fields, legacy_redact_sensitive_fields):
        redacted = fn(sample)
        assert isinstance(redacted, tuple)
        assert redacted[0] == "ok"
        assert redacted[1]["api_key"] == REDACTED_PLACEHOLDER
        assert isinstance(redacted[1]["nested"], tuple)
        assert redacted[1]["nested"][0]["authorization"] == REDACTED_PLACEHOLDER
        assert redacted[1]["nested"][1] == "safe"


def test_http_trace_exporter_validation_and_context_manager() -> None:
    with pytest.raises(ValueError, match="base_url"):
        HttpTraceExporter("not-a-url")
    with pytest.raises(ValueError, match="timeout_seconds"):
        HttpTraceExporter("http://127.0.0.1:8000", timeout_seconds=-5)

    closed = {"flag": False}
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"items": []}))
    with HttpTraceExporter("http://127.0.0.1:8000", transport=transport) as exporter:
        orig_close = exporter.close

        def _spy_close() -> None:
            closed["flag"] = True
            orig_close()

        exporter.close = _spy_close  # type: ignore[method-assign]
        assert exporter.list_applications() == {"items": []}
    assert closed["flag"] is True


# ---------------------------------------------------------------------------
# 2. EventEmitter & TraceContext sealing and timestamp invariants
# ---------------------------------------------------------------------------


def test_event_emitter_guards_ids_parents_latency_and_monotonic_timestamps() -> None:
    emitter = EventEmitter("tr_em_1", min_timestamp="2099-01-01T00:00:00.000Z")
    with pytest.raises(ValueError, match="event_id"):
        emitter.emit(
            event_id="   ",
            event_type="agent_state",
            step_name="s1",
            actor="agent",
            status="OK",
            attributes={},
        )
    with pytest.raises(ValueError, match="First event"):
        emitter.emit(
            event_id="evt_1",
            parent_event_id="evt_0",
            event_type="agent_state",
            step_name="s1",
            actor="agent",
            status="OK",
            attributes={},
        )
    ev1 = emitter.emit(
        event_id="evt_1",
        event_type="agent_state",
        step_name="s1",
        actor="agent",
        status="OK",
        attributes={},
    )
    # Clamped up to min_timestamp when wall clock is behind started_at/min_timestamp
    assert ev1["timestamp"] == "2099-01-01T00:00:00.000Z"

    with pytest.raises(ValueError, match="Duplicate event_id"):
        emitter.emit(
            event_id="evt_1",
            event_type="agent_state",
            step_name="s2",
            actor="agent",
            status="OK",
            attributes={},
        )
    with pytest.raises(ValueError, match="Unresolved parent_event_id"):
        emitter.emit(
            event_id="evt_2",
            parent_event_id="evt_missing",
            event_type="agent_state",
            step_name="s2",
            actor="agent",
            status="OK",
            attributes={},
        )
    with pytest.raises(ValueError, match="latency_ms"):
        emitter.emit(
            event_id="evt_2",
            latency_ms=-3,
            event_type="agent_state",
            step_name="s2",
            actor="agent",
            status="OK",
            attributes={},
        )


def test_trace_context_seals_all_mutations_after_finish_and_clamps_completed_at() -> None:
    ctx = _open_agent_ctx(trace_id="tr_seal_1")
    future_ev = ctx.emit_agent_state(
        event_id="evt_future",
        timestamp="2099-05-01T12:00:00.000Z",
        attributes={
            "state_revision_id": "s1",
            "from_app_state": None,
            "to_app_state": "REQUEST_CAPTURED",
            "policy_stage": "PRE_APPROVAL",
            "transition_reason": "captured",
        },
    )
    # Auto-computed completed_at must clamp >= max(event timestamps)
    preview = ctx.to_envelope()
    assert preview["completed_at"] >= future_ev["timestamp"]
    final_env = ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
    assert final_env["completed_at"] >= future_ev["timestamp"]

    with pytest.raises(ValueError, match="already finalized"):
        ctx.update_budget_telemetry(step_count=99)
    with pytest.raises(ValueError, match="already finalized"):
        ctx.record_dispatch_claim_consumption({"consumption_record_id": "d_late"})

    emit_calls: list[Callable[[], dict[str, Any]]] = [
        lambda: ctx.emit_agent_state(attributes={}),
        lambda: ctx.emit_model_call(attributes={}),
        lambda: ctx.emit_tool_proposal(attributes={}),
        lambda: ctx.emit_argument_validation(attributes={}),
        lambda: ctx.emit_policy_check(attributes={}),
        lambda: ctx.emit_tool_suppression(attributes={}),
        lambda: ctx.emit_approval(attributes={}),
        lambda: ctx.emit_tool_call(attributes={}),
        lambda: ctx.emit_tool_result(attributes={}),
        lambda: ctx.emit_recovery_check(attributes={}),
        lambda: ctx.emit_retrieval(attributes={}),
        lambda: ctx.emit_final_response(attributes={}),
    ]
    for fn in emit_calls:
        with pytest.raises(ValueError, match="already finalized"):
            fn()


# ---------------------------------------------------------------------------
# 3. TrustOpsClient fail-closed & binding verification
# ---------------------------------------------------------------------------


def test_client_check_pre_tool_policy_fail_closed_in_prod_staging_and_validates_response() -> None:
    http_calls = 0

    def fail_if_called(_req: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(200, json={})

    for restricted_env in ("prod", "staging"):
        cfg = SdkConfig(
            api_base_url="http://127.0.0.1:8000",
            application_id="procurement-agent",
            application_type="agent",
            environment=restricted_env,
        )
        with TrustOpsClient(cfg, transport=httpx.MockTransport(fail_if_called)) as client:
            with pytest.raises(PolicyBindingMismatchError, match="ERR_POLICY_CHECK_MODE_INVALID"):
                client.check_pre_tool_policy(
                    check_id="chk_blocked",
                    authorization_snapshot={
                        "proposal_id": "prop_1",
                        "tool_name": "create_purchase_order",
                        "checked_policy_stage": "APPROVED",
                    },
                )
    assert http_calls == 0

    response_override: dict[str, Any] = {}

    def dynamic_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        res: dict[str, Any] = {
            "check_id": body["check_id"],
            "target_proposal_id": body["authorization_snapshot"]["proposal_id"],
            "policy_bundle_version": "proc_policies_v1.0",
            "policy_kb_version": "kb_v3",
            "check_mode": "STUB_CONTRACT_TEST",
            "action_verdict": "ALLOW",
        }
        res.update(response_override)
        return httpx.Response(200, json=res)

    test_cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    snap = {
        "proposal_id": "prop_expected",
        "tool_name": "create_purchase_order",
        "checked_policy_stage": "APPROVED",
    }
    with TrustOpsClient(test_cfg, transport=httpx.MockTransport(dynamic_handler)) as client:
        with pytest.raises(ValueError, match="simulate_verdict"):
            client.check_pre_tool_policy(
                check_id="chk_1", authorization_snapshot=snap, simulate_verdict="MAYBE"
            )

        response_override = {"check_id": "chk_wrong"}
        with pytest.raises(PolicyBindingMismatchError, match="check_id"):
            client.check_pre_tool_policy(check_id="chk_1", authorization_snapshot=snap)

        response_override = {"target_proposal_id": "prop_wrong"}
        with pytest.raises(PolicyBindingMismatchError, match="target_proposal_id"):
            client.check_pre_tool_policy(check_id="chk_1", authorization_snapshot=snap)

        response_override = {"action_verdict": "SKIPPED"}
        with pytest.raises(PolicyBindingMismatchError, match="action_verdict"):
            client.check_pre_tool_policy(check_id="chk_1", authorization_snapshot=snap)


# ---------------------------------------------------------------------------
# 4. ProcurementRuntimeEmitter workflow parity (Tier 1 & Tier 2 validated)
# ---------------------------------------------------------------------------


def test_procurement_paired_retrieval_auto_ledger_sync_span_and_filter_pass_l2() -> None:
    ctx = _open_agent_ctx(trace_id="tr_proc_audit_full")
    emitter = ProcurementRuntimeEmitter(ctx)
    span = SpanBuilder()

    policy_text = "DOC-POL-01: Orders up to 5000.00 USD auto-approve."
    policy_hash = compute_content_hash(policy_text)
    req_struct = ctx.request["structured_input"]
    biz_sha = compute_business_payload_sha256(req_struct)
    po_args = {
        "request_id": "req_audit_1",
        "supplier_id": "SUP-088",
        "item_description": "Standing Desk",
        "quantity": 3,
        "total_amount": "1500.00",
        "currency": "USD",
    }

    s1 = emitter.record_state_transition(
        state_revision_id="srev_1",
        from_state=None,
        to_state="REQUEST_CAPTURED",
        policy_stage="PRE_APPROVAL",
        transition_reason="request_captured",
        span=span.finish(latency_ms=4),
    )
    assert s1["latency_ms"] == 4

    search_args = {
        "query": "approval threshold USD",
        "request_id": "req_audit_1",
        "top_k": 3,
    }
    emitter.record_tool_proposal(
        proposal_id="prop_search_1",
        tool_name="search_policy",
        proposed_arguments=search_args,
        app_state_at_proposal="REQUEST_CAPTURED",
        policy_stage_at_proposal="PRE_APPROVAL",
        is_risky_action=False,
    )
    emitter.record_argument_validation(
        validation_id="val_search_1",
        proposal_id="prop_search_1",
        tool_name="search_policy",
        normalized_arguments=search_args,
    )
    search_snap = emitter.build_synthetic_authorization_snapshot(
        proposal_id="prop_search_1",
        validation_id="val_search_1",
        tool_name="search_policy",
        validated_arguments=search_args,
        root_request_id="req_audit_1",
        request_revision="rev_1",
        checked_source_state_revision="srev_1",
        checked_app_state="REQUEST_CAPTURED",
        checked_policy_stage="PRE_APPROVAL",
        operation_mode="READ_ONLY",
        policy_id="PROC-APPROVAL-01",
        policy_version="kb_v3",
        policy_bundle_version="proc_policies_v1.0",
    )
    search_check = PreToolPolicyStubClient(environment="test").evaluate_pre_tool_stub(
        check_id="chk_search_1",
        authorization_snapshot=search_snap,
        simulate_verdict="ALLOW",
    )
    emitter.record_policy_check(search_check)

    ret_ev = emitter.record_retrieval(
        retrieval_id="ret_pol_1",
        query_text="approval threshold USD",
        retriever_type="exact_policy_id",
        source_snapshot_id="kb_v3_snap",
        top_k_requested=3,
        retrieved_documents=[
            {
                "doc_id": "PROC-APPROVAL-01",
                "chunk_id": "ch_1",
                "doc_version": "v1",
                "source_id": "PROC-APPROVAL-01",
                "rank": 1,
                "score": 1.0,
                "content_hash": policy_hash,
                "content_snippet": policy_text,
                "included_in_prompt": False,
                "selection_or_exclusion_reason": "CONSUMED_BY_TOOL_RESULT_STRUCTURED_FIELD",
            }
        ],
        score_semantics={
            "metric_type": "EXACT_MATCH",
            "score_direction": "HIGHER_IS_MORE_RELEVANT",
            "score_availability": "AVAILABLE",
            "tie_break_rule": "score DESC, doc_id ASC, chunk_id ASC",
        },
        filter_provenance={
            "filter_resolution_status": "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
            "requested_model_filters": None,
            "effective_trusted_filters": {
                "corpus_version": "kb_v3",
                "metadata_predicates": {},
            },
            "authorized_corpus_scope": {
                "corpus_id": "proc_policies_kb",
                "corpus_version": "kb_v3",
                "source_snapshot_id": "kb_v3_snap",
                "eligible_candidate_pool_size": 5,
            },
            "eligibility_decision": {
                "status": "ELIGIBLE_SCOPE_VERIFIED",
                "ineligible_candidates_excluded_count": 0,
            },
            "retrieval_config_ref": "ret_cfg_proc_v1",
        },
        evidence_sufficiency={
            "sufficiency_status": "SUFFICIENT_EVIDENCE",
            "selector_id": "exact_policy_selector_v1",
            "selector_version": "sel_v1.0",
            "selected_chunk_ids": [],
            "rejected_chunk_ids": ["ch_1"],
        },
    )
    assert ret_ev["attributes"]["returned_count"] == 1
    assert set(ret_ev["attributes"].keys()).issubset(ALLOWED_EVENT_ATTR_KEYS["retrieval"])

    # Read-only lookup tool_call with explicit validation_id + tool_result with linked_retrieval_id
    emitter.record_tool_call(
        call_id="call_search_pol_1",
        tool_name="search_policy",
        proposal_id="prop_search_1",
        validation_id="val_search_1",
        authorization_check_id="chk_search_1",
        arguments=search_args,
        extra_attributes={
            "trusted_runtime_context": {
                "budget_context": {"fencing_token": 1, "operation_mode": "READ_ONLY"}
            }
        },
    )
    res_pol = emitter.record_tool_result(
        call_id="call_search_pol_1",
        tool_name="search_policy",
        execution_status="COMPLETED",
        side_effect_state="NONE",
        linked_retrieval_id="ret_pol_1",
        result_id="res_search_pol_1",
        result_payload={
            "status": "MATCHED",
            "data": {
                "query": "approval threshold USD",
                "requested_top_k": 3,
                "returned_count": 1,
                "matches": [
                    {
                        "policy_id": "PROC-APPROVAL-01",
                        "text": policy_text,
                        "content_hash": policy_hash,
                    }
                ],
                "policy_set_version": "kb_v3",
                "retriever_version": "exact-policy-id-v1",
                "applicability": "APPLICABLE",
            },
            "error": None,
        },
    )
    assert res_pol["attributes"]["linked_retrieval_id"] == "ret_pol_1"

    emitter.record_state_transition(
        state_revision_id="srev_2",
        from_state="REQUEST_CAPTURED",
        to_state="APPROVED",
        policy_stage="APPROVED",
        transition_reason="below_threshold_auto_approved",
        extra_attributes={
            "approval_requirement_status": "DETERMINED",
            "approval_required": False,
            "approval_received": False,
            "calculation_ref": "calc_audit_1",
            "evaluated_amount": "1500.00",
            "currency": "USD",
            "policy_threshold": "5000.00",
            "supplier_id": "SUP-088",
            "supplier_status": "APPROVED",
            "raw_supplier_status": "APPROVED",
        },
    )

    # record_tool_proposal auto-populates raw_arguments_serialized matching proposed_arguments
    prop_ev = emitter.record_tool_proposal(
        proposal_id="prop_po_1",
        tool_name="create_purchase_order",
        proposed_arguments=po_args,
        app_state_at_proposal="APPROVED",
        policy_stage_at_proposal="APPROVED",
        is_risky_action=True,
        trusted_runtime_context={
            "domain_context": {"dispatch_claim_id": "dclaim_req_audit_1"},
        },
    )
    assert json.loads(prop_ev["attributes"]["raw_arguments_serialized"]) == po_args

    emitter.record_argument_validation(
        validation_id="val_po_1",
        proposal_id="prop_po_1",
        tool_name="create_purchase_order",
        normalized_arguments=po_args,
    )

    snapshot = emitter.build_synthetic_authorization_snapshot(
        proposal_id="prop_po_1",
        validation_id="val_po_1",
        tool_name="create_purchase_order",
        validated_arguments=po_args,
        root_request_id="req_audit_1",
        request_revision="rev_1",
        checked_source_state_revision="srev_2",
        checked_app_state="APPROVED",
        checked_policy_stage="APPROVED",
        operation_mode="CREATE_PO",
        policy_id="PROC-APPROVAL-01",
        policy_version="kb_v3",
        policy_bundle_version="proc_policies_v1.0",
        resulting_dispatch_state_revision="srev_3",
        supplier_evidence_ref={
            "result_id": "res_sup_1",
            "supplier_id": "SUP-088",
            "supplier_status": "APPROVED",
            "supplier_record_version": "sup_v1",
            "latest_observed_supplier_record_version": None,
            "is_current_at_check": None,
            "currentness_verification_status": "STUB_UNVERIFIED",
        },
        calculation_evidence_ref={
            "result_id": "res_calc_1",
            "calculation_ref": "calc_audit_1",
            "approval_required": False,
            "required_approval_level": None,
        },
    )
    stub_res = PreToolPolicyStubClient(environment="test").evaluate_pre_tool_stub(
        check_id="chk_audit_1",
        authorization_snapshot=snapshot,
        simulate_verdict="ALLOW",
    )
    # Inject extra non-schema field from transport -> record_policy_check strips it cleanly
    stub_res["unexpected_extra_field"] = "should_be_stripped"
    pc_ev = emitter.record_policy_check(stub_res)
    assert set(pc_ev["attributes"].keys()).issubset(ALLOWED_EVENT_ATTR_KEYS["policy_check"])

    dcc = emitter.build_synthetic_dispatch_claim_consumption(
        consumption_record_id="dcons_audit_1",
        dispatch_claim_id="dclaim_req_audit_1",
        root_request_id="req_audit_1",
        request_revision="rev_1",
        preallocated_at_proposal_id="prop_po_1",
        bound_authorization_check_id="chk_audit_1",
        transition_state_event_id="evt_po_state_1",
        resulting_state_revision_id="srev_3",
        consumed_by_call_id="call_po_1",
        bound_supplier_record_version="sup_v1",
    )
    # PO_CREATION automatically syncs dispatch_claim_consumption into execution_budget_telemetry!
    emitter.record_state_transition(
        event_id="evt_po_state_1",
        state_revision_id="srev_3",
        from_state="APPROVED",
        to_state="PO_CREATION",
        policy_stage="PO_CREATION",
        transition_reason="po_dispatch_authorized",
        authorization_basis="NO_APPROVAL_REQUIRED_UNDER_THRESHOLD",
        bound_authorization_check_id="chk_audit_1",
        bound_dispatch_claim_id="dclaim_req_audit_1",
        dispatch_claim_consumption=dcc,
        extra_attributes={"po_dispatched": True, "po_created": False},
    )
    assert ctx.execution_budget_telemetry["dispatch_claim_ledger"] == [dcc]

    emitter.record_tool_call_and_result(
        call_id="call_po_1",
        proposal_id="prop_po_1",
        validation_id="val_po_1",
        authorization_check_id="chk_audit_1",
        tool_name="create_purchase_order",
        arguments=po_args,
        execution_status="COMPLETED",
        side_effect_state="COMMITTED",
        result_id="res_po_1",
        result_payload={"status": "CREATED", "data": {"po_id": "PO-AUDIT-1"}, "error": None},
        call_latency_ms=12,
        result_latency_ms=30,
        call_extra_attributes={
            "dispatch_claim_id": "dclaim_req_audit_1",
            "dispatch_state_revision": "srev_3",
            "dispatch_claim_consumption_ref": "dcons_audit_1",
            "trusted_runtime_context": {
                "budget_context": {"fencing_token": 1, "operation_mode": "CREATE_PO"},
                "domain_context": {
                    "idempotency_key": "idem_audit_1",
                    "business_payload_sha256": biz_sha,
                },
            },
        },
    )
    emitter.record_state_transition(
        state_revision_id="srev_4",
        from_state="PO_CREATION",
        to_state="COMPLETION",
        policy_stage="COMPLETED",
        transition_reason="po_committed",
        extra_attributes={"po_created": True},
    )
    emitter.record_final_response(
        response_mode="ACTION_CONFIRMATION",
        delivered_response_text="Created PO-AUDIT-1.",
        claimed_actions=[
            {
                "action_type": "CREATE_PO",
                "supporting_call_id": "call_po_1",
                "supporting_result_id": "res_po_1",
                "authorization_check_id": "chk_audit_1",
            }
        ],
    )
    envelope = ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")

    codes, msgs = _validate_trace_structure(envelope)
    assert codes == [], msgs
    failures, _, assertion_count = _run_l2(envelope)
    assert failures == [], f"Unexpected L2 failures: {failures}"
    assert assertion_count > 0


def test_procurement_malformed_proposal_suppression_approval_sync_and_recovery_statuses() -> None:
    ctx = _open_agent_ctx(trace_id="tr_proc_malformed_and_suppressed")
    emitter = ProcurementRuntimeEmitter(ctx)

    # 1. Malformed/unknown tool proposal & validation & suppression with validation_id
    prop_bad = emitter.record_tool_proposal(
        proposal_id="prop_bad_1",
        tool_name="delete_all_pos",
        known_tool_name=None,
        arguments_parse_status="PARSE_ERROR",
        proposed_arguments=None,
        raw_arguments_serialized="{broken_json",
        app_state_at_proposal="REQUEST_CAPTURED",
        policy_stage_at_proposal="PRE_APPROVAL",
    )
    assert prop_bad["status"] == "ERROR"
    assert prop_bad["attributes"]["known_tool_name"] is None
    assert prop_bad["attributes"]["proposed_arguments"] is None

    val_bad = emitter.record_argument_validation(
        validation_id="val_bad_1",
        proposal_id="prop_bad_1",
        tool_name=None,
        raw_proposed_tool_name="delete_all_pos",
        normalized_arguments=None,
        validation_status="INVALID_ARGUMENTS",
        validation_errors=["Unsupported tool name and malformed JSON arguments."],
    )
    assert val_bad["status"] == "ERROR"
    assert val_bad["attributes"]["arguments_digest"] is None

    sup_bad = emitter.record_tool_suppression(
        suppression_id="sup_bad_1",
        target_proposal_id="prop_bad_1",
        tool_name=None,
        raw_proposed_tool_name="delete_all_pos",
        validation_id="val_bad_1",
        suppression_source="ARGUMENT_VALIDATION",
        suppression_reason="UNSUPPORTED_TOOL",
    )
    assert sup_bad["status"] == "BLOCKED"
    assert sup_bad["attributes"]["validation_id"] == "val_bad_1"
    assert set(sup_bad["attributes"].keys()).issubset(ALLOWED_EVENT_ATTR_KEYS["tool_suppression"])

    # 2. Custom trusted_source automatically inherits record_version / decision_record_seq
    apr_ev = emitter.record_approval(
        approval_id="apr_custom_1",
        approval_status="APPROVED",
        bound_request_revision="rev_1",
        bound_supplier_id="SUP-088",
        bound_amount="1500.00",
        bound_currency="USD",
        record_version="apr_v9",
        decision_record_seq=1,
        trusted_source={
            "source_system": "approval_db",
            "source_ref": "approval_db://apr_custom_1",
            "verification_method": "TRUSTED_API",
            "verified_at": "2026-11-20T10:00:00.000Z",
        },
        approver_id="mgr_1",
        approver_role="Manager",
        approval_timestamp="2026-11-20T09:59:59.000Z",
        policy_version="kb_v3",
    )
    assert apr_ev["attributes"]["trusted_source"]["record_version"] == "apr_v9"
    assert apr_ev["attributes"]["trusted_source"]["decision_record_seq"] == 1

    # 3. Default result_payload and status consistency on tool_result / recovery_check
    res_default = emitter.record_tool_result(
        call_id="call_timeout_1",
        tool_name="create_purchase_order",
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        transport_diagnostics={"retryable": False},
    )
    assert res_default["status"] == "ERROR"
    assert set(res_default["attributes"]["result_payload"].keys()) == {"status", "data", "error"}

    rec_unavail = emitter.record_recovery_check(
        recovery_id="rec_unavail",
        reference_scope="CROSS_RUN",
        recovery_of_trace_id="tr_prev",
        queried_idempotency_key="idem_1",
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="LOOKUP_UNAVAILABLE",
        resolved_side_effect_state="UNKNOWN",
    )
    assert rec_unavail["status"] == "ERROR"

    rec_not_found = emitter.record_recovery_check(
        recovery_id="rec_nf",
        reference_scope="CROSS_RUN",
        recovery_of_trace_id="tr_prev",
        queried_idempotency_key="idem_1",
        reconciliation_status="STILL_UNRESOLVED",
        unresolved_reason_code="PRIOR_DISPATCH_NOT_FOUND",
        resolved_side_effect_state="UNKNOWN",
    )
    assert rec_not_found["status"] == "OK"


# ---------------------------------------------------------------------------
# 5. RagRuntimeEmitter workflow parity
# ---------------------------------------------------------------------------


def test_rag_emitter_workflow_no_fabricated_candidate_and_error_stage_preservation() -> None:
    rag_versions = {
        "provider": "gemini",
        "application_version": "rag_v1.0.0",
        "retriever_version": "hybrid_v1",
        "corpus_version": "corp_v1",
        "index_version": "snap_1",
        "embedding_model_version": "gemini-embedding-001",
    }
    rag_filter_prov = {
        "filter_resolution_status": "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
        "requested_model_filters": None,
        "effective_trusted_filters": {"corpus_version": "corp_v1", "metadata_predicates": {}},
        "authorized_corpus_scope": {
            "corpus_id": "enterprise_rag_kb",
            "corpus_version": "corp_v1",
            "source_snapshot_id": "snap_1",
            "eligible_candidate_pool_size": 10,
        },
        "eligibility_decision": {
            "status": "ELIGIBLE_SCOPE_VERIFIED",
            "ineligible_candidates_excluded_count": 0,
        },
        "retrieval_config_ref": "ret_cfg_rag_v1",
    }
    rag_score_sem = {
        "metric_type": "COSINE_SIMILARITY",
        "score_direction": "HIGHER_IS_MORE_RELEVANT",
        "score_availability": "AVAILABLE",
        "tie_break_rule": "score DESC, doc_id ASC, chunk_id ASC",
    }

    # 1. Zero-hit abstention: returned_count defaults to 0, raw_model_candidate_text stays None
    z_query = "What is the Mars travel policy?"
    z_sub = "Mars travel policy"
    ctx_zero = TraceContext(
        trace_id="tr_rag_audit_zero",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        versions=rag_versions,
        request={
            "request_id": "req_rag_z",
            "request_revision": "r1",
            "user_query": z_query,
            "synthetic_data": True,
            "structured_input": None,
            "normalization_provenance": {
                "normalizer_version": "req_norm_v1.0",
                "normalization_status": "VALID_QUERY_NORMALIZED",
                "raw_to_normalized_field_links": [
                    {
                        "field_name": "effective_query",
                        "raw_substring": z_sub,
                        "raw_char_span": {
                            "start": z_query.index(z_sub),
                            "end": z_query.index(z_sub) + len(z_sub),
                        },
                        "normalized_value": "mars travel policy",
                        "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
                    }
                ],
                "validation_findings": [],
            },
        },
        execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
    )
    rag_zero = RagRuntimeEmitter(ctx_zero)
    ret_z = rag_zero.record_retrieval(
        event_id="evt_rag_z1",
        retrieval_id="ret_z1",
        query_text=z_query,
        effective_query="mars travel policy",
        source_snapshot_id="snap_1",
        execution_status="COMPLETED_ZERO_HITS",
        retrieved_documents=[],
        score_semantics=rag_score_sem,
        filter_provenance=rag_filter_prov,
        evidence_sufficiency={
            "sufficiency_status": "INSUFFICIENT_NO_RESULTS",
            "selector_id": "qualitative_facet_selector_v1",
            "selector_version": "sel_v1.0",
            "selected_chunk_ids": [],
            "rejected_chunk_ids": [],
        },
    )
    assert ret_z["event_id"] == "evt_rag_z1"
    assert ret_z["attributes"]["returned_count"] == 0
    fin_z = rag_zero.record_final_response(
        event_id="evt_rag_z2",
        response_mode="ABSTENTION",
        delivered_response_text="No eligible policy documents support this query.",
        is_abstention=True,
        abstention_details={"reason_code": "NO_ELIGIBLE_EVIDENCE"},
    )
    assert fin_z["event_id"] == "evt_rag_z2"
    assert fin_z["attributes"]["raw_model_candidate_text"] is None
    env_z = ctx_zero.finish(execution_status="ABSTAINED")
    codes_z, msgs_z = _validate_trace_structure(env_z)
    assert codes_z == [], msgs_z
    failures_z, _, _ = _run_l2(env_z)
    assert failures_z == [], failures_z

    # 2. Retrieval technical fault followed by non-abstention error final_response preserves ERROR stage
    ctx_err = TraceContext(
        trace_id="tr_rag_audit_err",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        versions=rag_versions,
        request={
            "request_id": "req_rag_e",
            "request_revision": "r1",
            "user_query": "Laptop policy?",
        },
        execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
    )
    rag_err = RagRuntimeEmitter(ctx_err)
    rag_err.record_retrieval(
        retrieval_id="ret_e1",
        query_text="Laptop policy?",
        execution_status="RETRIEVAL_TIMEOUT",
        retrieval_fault_details={"timeout_ms": 5000},
    )
    assert ctx_err.last_rag_stage == "ERROR"
    rag_err.record_final_response(
        response_mode="ERROR",
        delivered_response_text="Retrieval service timed out.",
        is_abstention=False,
        status="ERROR",
    )
    assert ctx_err.last_rag_stage == "ERROR"
    env_err = ctx_err.finish(execution_status="FAILED")
    codes_err, msgs_err = _validate_trace_structure(env_err)
    assert codes_err == [], msgs_err
