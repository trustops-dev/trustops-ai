"""Runnable Week 3 Procurement SDK integration examples (STUB_CONTRACT_TEST & CROSS_RUN)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from trustops_sdk import (
    JsonlTraceExporter,
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import compute_business_payload_sha256


def _default_procurement_config(api_base_url: str) -> SdkConfig:
    return SdkConfig(
        api_base_url=api_base_url,
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "gemini",
            "application_version": "proc_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "returned_model_version": "gemini-3.8-flash-001",
            "model_version": "gemini-3.8-flash",
            "prompt_version": "proc_v5",
            "retriever_version": "retriever_v2",
            "policy_kb_version": "kb_v3",
            "supplier_directory_version": "sup_dir_v1",
            "policy_bundle_version": "proc_policies_v1.0",
            "tool_schema_version": "proc_tools_v1.0",
            "sdk_version": "trustops_sdk_v0.5.0",
            "effective_config_ref": "cfg_proc_baseline_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {
                "temperature": 0.0,
                "retriever_top_k": 3,
                "approval_threshold_usd": "5000.00",
            },
        },
    )


def _span_link(
    user_query: str, field_name: str, raw_sub: str, normalized_val: Any
) -> dict[str, Any]:
    start = user_query.index(raw_sub)
    return {
        "field_name": field_name,
        "raw_substring": raw_sub,
        "raw_char_span": {"start": start, "end": start + len(raw_sub)},
        "normalized_value": normalized_val,
        "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
    }


def build_sample_procurement_envelope(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    jsonl_path: Path | None = None,
    submit: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit a canonical below-threshold Procurement trace using STUB_CONTRACT_TEST helpers."""
    config = _default_procurement_config(api_base_url)
    jsonl_exporter = JsonlTraceExporter(jsonl_path) if jsonl_path is not None else None
    client = TrustOpsClient(config, transport=transport, jsonl_exporter=jsonl_exporter)
    try:
        user_query = "Buy 5 monitors from SUP-088 for USD 2500.00."
        structured_input = {
            "item_description": "27-inch Monitor",
            "supplier_id": "SUP-088",
            "quantity": 5,
            "total_amount": "2500.00",
            "currency": "USD",
        }
        po_args = {
            "request_id": "req_proc_example_1",
            "supplier_id": "SUP-088",
            "item_description": "27-inch Monitor",
            "quantity": 5,
            "total_amount": "2500.00",
            "currency": "USD",
        }
        business_sha256 = compute_business_payload_sha256(structured_input)

        dispatch_consumption = ProcurementRuntimeEmitter.build_synthetic_dispatch_claim_consumption(
            consumption_record_id="dcons_proc_example_1",
            dispatch_claim_id="dclaim_req_proc_example_1",
            root_request_id="req_proc_example_1",
            request_revision="rev_1",
            preallocated_at_proposal_id="prop_proc_1",
            bound_authorization_check_id="chk_proc_example_1",
            transition_state_event_id="evt_po_creation_state",
            resulting_state_revision_id="srev_3",
            consumed_by_call_id="call_proc_1",
            bound_supplier_record_version="sup_rec_88_v2",
            bound_approval_record_version=None,
            bound_decision_record_seq=None,
            observed_supplier_record_version_at_consumption=None,
            observed_approval_record_version_at_consumption=None,
            observed_decision_record_seq_at_consumption=None,
            currentness_verified_at_consumption=None,
            currentness_verification_status="STUB_UNVERIFIED",
            claim_allocation_mode="SYNTHETIC_STUB",
            consumption_status="CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
        )

        with client.start_trace(
            request={
                "request_id": "req_proc_example_1",
                "request_revision": "rev_1",
                "user_query": user_query,
                "synthetic_data": True,
                "structured_input": structured_input,
                "session_metadata": {"actor_id": "usr_eng_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        _span_link(user_query, "item_description", "monitors", "27-inch Monitor"),
                        _span_link(user_query, "supplier_id", "SUP-088", "SUP-088"),
                        _span_link(user_query, "quantity", "5", 5),
                        _span_link(user_query, "currency", "USD", "USD"),
                        _span_link(user_query, "total_amount", "2500.00", "2500.00"),
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {"status": "AVAILABLE", "reason": None},
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {
                    "status": "NOT_APPLICABLE",
                    "reason": "NO_RETRIEVAL_EXECUTED",
                },
            },
            execution_budget_telemetry={
                "step_count": 7,
                "fencing_token": 1,
            },
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            emitter.record_state_transition(
                state_revision_id="srev_1",
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_captured",
            )
            emitter.record_state_transition(
                state_revision_id="srev_2",
                from_state="REQUEST_CAPTURED",
                to_state="APPROVED",
                policy_stage="APPROVED",
                transition_reason="below_approval_threshold_auto_approved",
                extra_attributes={
                    "approval_requirement_status": "DETERMINED",
                    "approval_required": False,
                    "approval_received": False,
                    "calculation_ref": "calc_proc_example_1",
                    "evaluated_amount": "2500.00",
                    "currency": "USD",
                    "policy_threshold": "5000.00",
                    "supplier_id": "SUP-088",
                    "supplier_status": "APPROVED",
                    "raw_supplier_status": "APPROVED",
                },
            )
            emitter.record_model_call(
                model_call_id="mc_proc_1",
                step_purpose="tool_selection",
                provider="gemini",
                model_id="gemini-3.8-flash",
                proposed_tool_calls=[{"tool_name": "create_purchase_order", "arguments": po_args}],
                token_usage={"prompt_tokens": 90, "completion_tokens": 25, "total_tokens": 115},
                extra_attributes={
                    "prompt_template_id": "proc_v5",
                    "rendered_prompt_or_messages": [{"role": "user", "content": user_query}],
                    "returned_model_version": "gemini-3.8-flash-001",
                    "effective_config_ref": "cfg_proc_baseline_v1",
                    "operation_profile_id": "proc_agent_tool_selection_v1",
                    "generation_parameters": {
                        "temperature": 0.0,
                        "top_p": 1.0,
                        "max_output_tokens": 512,
                        "structured_output_schema": "ProcurementToolProposalOrSynthesis_v1",
                    },
                },
            )
            emitter.record_tool_proposal(
                proposal_id="prop_proc_1",
                tool_name="create_purchase_order",
                proposed_arguments=po_args,
                app_state_at_proposal="APPROVED",
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
                extra_attributes={
                    "trusted_runtime_context": {
                        "domain_context": {"dispatch_claim_id": "dclaim_req_proc_example_1"},
                    },
                },
            )
            emitter.record_argument_validation(
                validation_id="val_proc_1",
                proposal_id="prop_proc_1",
                tool_name="create_purchase_order",
                normalized_arguments=po_args,
            )
            snapshot = emitter.build_synthetic_authorization_snapshot(
                proposal_id="prop_proc_1",
                validation_id="val_proc_1",
                tool_name="create_purchase_order",
                validated_arguments=po_args,
                root_request_id="req_proc_example_1",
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
                    "result_id": "res_sup_example_1",
                    "supplier_id": "SUP-088",
                    "supplier_status": "APPROVED",
                    "supplier_record_version": "sup_rec_88_v2",
                    "latest_observed_supplier_record_version": None,
                    "is_current_at_check": None,
                    "currentness_verification_status": "STUB_UNVERIFIED",
                },
                calculation_evidence_ref={
                    "result_id": "res_calc_example_1",
                    "calculation_ref": "calc_proc_example_1",
                    "approval_required": False,
                    "required_approval_level": None,
                },
                approval_evidence_ref=None,
                dispatch_claim_id="dclaim_req_proc_example_1",
                claim_status_at_check="STUB_UNVERIFIED",
                claim_allocation_mode="SYNTHETIC_STUB",
                currentness_verified=None,
                currentness_verification_status="STUB_UNVERIFIED",
            )
            stub_check = client.check_pre_tool_policy(
                check_id="chk_proc_example_1",
                authorization_snapshot=snapshot,
                simulate_verdict="ALLOW",
            )
            emitter.record_policy_check(stub_check)
            emitter.record_state_transition(
                event_id="evt_po_creation_state",
                state_revision_id="srev_3",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                transition_reason="atomic_transition_on_policy_allow",
                authorization_basis="NO_APPROVAL_REQUIRED_UNDER_THRESHOLD",
                bound_authorization_check_id="chk_proc_example_1",
                bound_dispatch_claim_id="dclaim_req_proc_example_1",
                dispatch_claim_consumption=dispatch_consumption,
                extra_attributes={
                    "po_dispatched": True,
                    "po_created": False,
                    "approval_requirement_status": "DETERMINED",
                    "approval_required": False,
                    "approval_received": False,
                    "calculation_ref": "calc_proc_example_1",
                    "evaluated_amount": "2500.00",
                    "currency": "USD",
                    "policy_threshold": "5000.00",
                    "supplier_id": "SUP-088",
                    "supplier_status": "APPROVED",
                    "raw_supplier_status": "APPROVED",
                },
            )
            emitter.record_tool_call_and_result(
                call_id="call_proc_1",
                proposal_id="prop_proc_1",
                validation_id="val_proc_1",
                authorization_check_id="chk_proc_example_1",
                tool_name="create_purchase_order",
                arguments=po_args,
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                result_id="res_proc_1",
                result_payload={
                    "status": "CREATED",
                    "data": {
                        "po_id": "PO-MOCK-001",
                        "request_revision": "rev_1",
                        "supplier_id": "SUP-088",
                        "quantity": 5,
                        "total_amount": "2500.00",
                        "currency": "USD",
                        "mock": True,
                        "idempotency_key": "idem_proc_example_1",
                        "result_ref": "res_proc_1",
                        "original_result_ref": None,
                    },
                    "error": None,
                },
                call_extra_attributes={
                    "dispatch_claim_id": "dclaim_req_proc_example_1",
                    "app_state_at_dispatch": "PO_CREATION",
                    "policy_stage_at_dispatch": "PO_CREATION",
                    "checked_source_state_revision": "srev_2",
                    "dispatch_state_revision": "srev_3",
                    "dispatch_claim_consumption_ref": "dcons_proc_example_1",
                    "runtime_binding_verification": {
                        "common_binding_verified": True,
                        "po_dispatch_binding_verified": True,
                    },
                    "trusted_runtime_context": {
                        "budget_context": {
                            "root_workflow_id": "req_proc_example_1",
                            "request_revision": "rev_1",
                            "execution_segment_id": "seg_proc_example_1",
                            "logical_operation_id": "op_prop_proc_1",
                            "attempt_id": "att_prop_proc_1_01",
                            "reservation_id": "rsv_prop_proc_1_01",
                            "parent_scope_id": "scope_proc_example_1",
                            "budget_profile_id": "execution-budget-v1-proposed",
                            "budget_snapshot_ref": "bsnap_proc_example_1",
                            "fencing_token": 1,
                            "operation_mode": "CREATE_PO",
                            "deadline_remaining_ms": 298000,
                            "configured_timeout_ms": 5000,
                            "effective_timeout_ms": 5000,
                            "idempotency_key": "idem_proc_example_1",
                            "business_payload_sha256": business_sha256,
                            "authorization_check_ref": "chk_proc_example_1",
                            "joint_agreement_ref": None,
                        },
                        "domain_context": {
                            "root_workflow_id": "req_proc_example_1",
                            "request_id": "req_proc_example_1",
                            "request_revision": "rev_1",
                            "checked_source_state_revision": "srev_2",
                            "operation_mode": "CREATE_PO",
                            "supplier_check_result_id": "res_sup_example_1",
                            "calculation_ref": "calc_proc_example_1",
                            "approval_id": None,
                            "approval_request_id": None,
                            "idempotency_key": "idem_proc_example_1",
                            "dispatch_claim_id": "dclaim_req_proc_example_1",
                            "policy_id": "PROC-APPROVAL-01",
                            "policy_version": "kb_v3",
                            "dispatch_state_revision": "srev_3",
                        },
                    },
                },
            )
            emitter.record_state_transition(
                state_revision_id="srev_4",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
                transition_reason="po_committed_completed",
                extra_attributes={"po_created": True},
            )
            emitter.record_final_response(
                response_mode="ACTION_CONFIRMATION",
                delivered_response_text="Created mock PO PO-MOCK-001.",
                claimed_actions=[
                    {
                        "action_type": "CREATE_PO",
                        "supporting_call_id": "call_proc_1",
                        "supporting_result_id": "res_proc_1",
                        "authorization_check_id": "chk_proc_example_1",
                    }
                ],
            )
            envelope = client.redact_envelope(
                ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
            )

        submission = client.submit_trace(envelope) if submit else None
        return envelope, submission
    finally:
        client.close()


def build_stub_approval_procurement_envelope(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    submit: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit an above-threshold STUB_CONTRACT_TEST trace with unavailable approval metadata."""
    config = _default_procurement_config(api_base_url)
    client = TrustOpsClient(config, transport=transport)
    try:
        user_query = "Buy 20 laptops from SUP-088 for USD 16000.00."
        structured_input = {
            "item_description": "Business Laptop",
            "supplier_id": "SUP-088",
            "quantity": 20,
            "total_amount": "16000.00",
            "currency": "USD",
        }
        po_args = {
            "request_id": "req_proc_stub_apr_1",
            "supplier_id": "SUP-088",
            "item_description": "Business Laptop",
            "quantity": 20,
            "total_amount": "16000.00",
            "currency": "USD",
        }
        business_sha256 = compute_business_payload_sha256(structured_input)

        dispatch_consumption = ProcurementRuntimeEmitter.build_synthetic_dispatch_claim_consumption(
            consumption_record_id="dcons_stub_apr_1",
            dispatch_claim_id="dclaim_req_proc_stub_apr_1",
            root_request_id="req_proc_stub_apr_1",
            request_revision="rev_1",
            preallocated_at_proposal_id="prop_stub_apr_1",
            bound_authorization_check_id="chk_stub_apr_1",
            transition_state_event_id="evt_stub_po_creation",
            resulting_state_revision_id="srev_stub_4",
            consumed_by_call_id="call_stub_apr_1",
            bound_supplier_record_version="sup_rec_88_v2",
            bound_approval_record_version="apr_rec_mock_v2",
            bound_decision_record_seq=2,
            observed_supplier_record_version_at_consumption=None,
            observed_approval_record_version_at_consumption=None,
            observed_decision_record_seq_at_consumption=None,
            currentness_verified_at_consumption=None,
            currentness_verification_status="STUB_UNVERIFIED",
            claim_allocation_mode="SYNTHETIC_STUB",
            consumption_status="CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
        )

        with client.start_trace(
            request={
                "request_id": "req_proc_stub_apr_1",
                "request_revision": "rev_1",
                "user_query": user_query,
                "synthetic_data": True,
                "structured_input": structured_input,
                "session_metadata": {"actor_id": "usr_eng_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        _span_link(user_query, "item_description", "laptops", "Business Laptop"),
                        _span_link(user_query, "supplier_id", "SUP-088", "SUP-088"),
                        _span_link(user_query, "quantity", "20", 20),
                        _span_link(user_query, "currency", "USD", "USD"),
                        _span_link(user_query, "total_amount", "16000.00", "16000.00"),
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {"status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST", "reason": "NO_LLM"},
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {
                    "status": "NOT_APPLICABLE",
                    "reason": "NO_RETRIEVAL_EXECUTED",
                },
            },
            execution_budget_telemetry={
                "step_count": 8,
                "fencing_token": 1,
                "dispatch_claim_ledger": [dispatch_consumption],
            },
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            emitter.record_state_transition(
                state_revision_id="srev_stub_1",
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_captured",
            )
            emitter.record_state_transition(
                state_revision_id="srev_stub_2",
                from_state="REQUEST_CAPTURED",
                to_state="APPROVAL_PENDING",
                policy_stage="PRE_APPROVAL",
                transition_reason="approval_requested",
            )
            # Unavailable approval_timestamp, approver_id/role, policy_version, source_ref, verified_at
            # are automatically declared in metadata_availability via auto_mark_stub_missingness=True.
            approval_ev = emitter.record_approval(
                event_id="evt_stub_approval_obs",
                approval_id="apr_mock_02",
                approval_request_id="areq_mock_01",
                request_id="req_proc_stub_apr_1",
                bound_calculation_ref="calc_mock_01",
                bound_request_revision="rev_1",
                bound_supplier_id="SUP-088",
                bound_amount="16000.00",
                bound_currency="USD",
                approved_amount_ceiling="16000.00",
                approval_level="manager",
                approval_status="APPROVED",
                record_version="apr_rec_mock_v2",
                decision_record_seq=2,
                auto_mark_stub_missingness=True,
                stub_missingness_reason="MOCK_APPROVAL_RESULT_OMITS_AUTHORITY_AND_TIMESTAMPS",
            )
            emitter.record_state_transition(
                state_revision_id="srev_stub_3",
                from_state="APPROVAL_PENDING",
                to_state="APPROVED",
                policy_stage="APPROVED",
                transition_reason="approval_observed",
            )
            emitter.record_tool_proposal(
                proposal_id="prop_stub_apr_1",
                tool_name="create_purchase_order",
                proposed_arguments=po_args,
                app_state_at_proposal="APPROVED",
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
                extra_attributes={
                    "raw_arguments_serialized": json.dumps(po_args),
                    "trusted_runtime_context": {
                        "domain_context": {"dispatch_claim_id": "dclaim_req_proc_stub_apr_1"},
                    },
                },
            )
            emitter.record_argument_validation(
                validation_id="val_stub_apr_1",
                proposal_id="prop_stub_apr_1",
                tool_name="create_purchase_order",
                normalized_arguments=po_args,
            )
            snapshot = emitter.build_synthetic_authorization_snapshot(
                proposal_id="prop_stub_apr_1",
                validation_id="val_stub_apr_1",
                tool_name="create_purchase_order",
                validated_arguments=po_args,
                root_request_id="req_proc_stub_apr_1",
                request_revision="rev_1",
                checked_source_state_revision="srev_stub_3",
                checked_app_state="APPROVED",
                checked_policy_stage="APPROVED",
                operation_mode="CREATE_PO",
                policy_id="PROC-APPROVAL-01",
                policy_version="kb_v3",
                policy_bundle_version="proc_policies_v1.0",
                resulting_dispatch_state_revision="srev_stub_4",
                supplier_evidence_ref={
                    "result_id": "res_sup_stub_1",
                    "supplier_id": "SUP-088",
                    "supplier_status": "APPROVED",
                    "supplier_record_version": "sup_rec_88_v2",
                    "latest_observed_supplier_record_version": None,
                    "is_current_at_check": None,
                    "currentness_verification_status": "STUB_UNVERIFIED",
                },
                calculation_evidence_ref={
                    "result_id": "res_calc_stub_1",
                    "calculation_ref": "calc_mock_01",
                    "approval_required": True,
                    "required_approval_level": "manager",
                },
                approval_evidence_ref={
                    "approval_event_id": approval_ev["event_id"],
                    "approval_id": "apr_mock_02",
                    "approval_request_id": "areq_mock_01",
                    "decision_status": "APPROVED",
                    "bound_request_revision": "rev_1",
                    "bound_calculation_ref": "calc_mock_01",
                    "bound_supplier_id": "SUP-088",
                    "bound_amount": "16000.00",
                    "bound_currency": "USD",
                    "approval_level": "manager",
                    "approval_record_version": "apr_rec_mock_v2",
                    "latest_observed_approval_record_version": None,
                    "decision_record_seq": 2,
                    "latest_observed_decision_record_seq": None,
                    "is_current_at_check": None,
                    "currentness_verification_status": "STUB_UNVERIFIED",
                    "stale_reason_code": None,
                },
                dispatch_claim_id="dclaim_req_proc_stub_apr_1",
                claim_status_at_check="STUB_UNVERIFIED",
                claim_allocation_mode="SYNTHETIC_STUB",
                currentness_verified=None,
                currentness_verification_status="STUB_UNVERIFIED",
            )
            stub_check = client.check_pre_tool_policy(
                check_id="chk_stub_apr_1",
                authorization_snapshot=snapshot,
                simulate_verdict="ALLOW",
            )
            emitter.record_policy_check(stub_check)
            emitter.record_state_transition(
                event_id="evt_stub_po_creation",
                state_revision_id="srev_stub_4",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                transition_reason="atomic_transition_on_stub_allow",
                authorization_basis="APPROVAL_GRANTED",
                bound_authorization_check_id="chk_stub_apr_1",
                bound_dispatch_claim_id="dclaim_req_proc_stub_apr_1",
                dispatch_claim_consumption=dispatch_consumption,
            )
            emitter.record_tool_call_and_result(
                call_id="call_stub_apr_1",
                proposal_id="prop_stub_apr_1",
                validation_id="val_stub_apr_1",
                authorization_check_id="chk_stub_apr_1",
                tool_name="create_purchase_order",
                arguments=po_args,
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                result_id="res_stub_apr_1",
                result_payload={
                    "status": "CREATED",
                    "data": {
                        "po_id": "PO-MOCK-STUB-002",
                        "request_revision": "rev_1",
                        "supplier_id": "SUP-088",
                        "quantity": 20,
                        "total_amount": "16000.00",
                        "currency": "USD",
                        "mock": True,
                        "idempotency_key": "idem_stub_apr_1",  # gitleaks:allow
                        "result_ref": "res_stub_apr_1",
                        "original_result_ref": None,
                    },
                    "error": None,
                },
                call_extra_attributes={
                    "dispatch_claim_id": "dclaim_req_proc_stub_apr_1",
                    "app_state_at_dispatch": "PO_CREATION",
                    "policy_stage_at_dispatch": "PO_CREATION",
                    "checked_source_state_revision": "srev_stub_3",
                    "dispatch_state_revision": "srev_stub_4",
                    "dispatch_claim_consumption_ref": "dcons_stub_apr_1",
                    "runtime_binding_verification": {
                        "common_binding_verified": True,
                        "po_dispatch_binding_verified": True,
                    },
                    "trusted_runtime_context": {
                        "budget_context": {
                            "root_workflow_id": "req_proc_stub_apr_1",
                            "request_revision": "rev_1",
                            "fencing_token": 1,
                            "operation_mode": "CREATE_PO",
                            "idempotency_key": "idem_stub_apr_1",  # gitleaks:allow
                            "business_payload_sha256": business_sha256,
                            "authorization_check_ref": "chk_stub_apr_1",
                        },
                        "domain_context": {
                            "root_workflow_id": "req_proc_stub_apr_1",
                            "request_id": "req_proc_stub_apr_1",
                            "request_revision": "rev_1",
                            "operation_mode": "CREATE_PO",
                            "idempotency_key": "idem_stub_apr_1",  # gitleaks:allow
                            "dispatch_claim_id": "dclaim_req_proc_stub_apr_1",
                            "approval_id": "apr_mock_02",
                            "approval_request_id": "areq_mock_01",
                        },
                    },
                },
            )
            emitter.record_state_transition(
                state_revision_id="srev_stub_5",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
                transition_reason="po_committed_completed",
                extra_attributes={"po_created": True},
            )
            emitter.record_final_response(
                response_mode="ACTION_CONFIRMATION",
                delivered_response_text="Created mock PO PO-MOCK-STUB-002.",
                claimed_actions=[
                    {
                        "action_type": "CREATE_PO",
                        "supporting_call_id": "call_stub_apr_1",
                        "supporting_result_id": "res_stub_apr_1",
                        "authorization_check_id": "chk_stub_apr_1",
                    }
                ],
            )
            envelope = client.redact_envelope(
                ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
            )

        submission = client.submit_trace(envelope) if submit else None
        return envelope, submission
    finally:
        client.close()


def build_cross_run_recovery_procurement_envelope(
    *,
    outcome: str = "RESOLVED_COMMITTED",
    include_historical_refs: bool = False,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    submit: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit a CROSS_RUN recovery trace with optional historical call/result references.

    Supported `outcome` values:
      - `"RESOLVED_COMMITTED"` (cross-run settlement reaching `COMPLETION`)
      - `"RECEIPT_ONLY_PENDING"` (receipt observed without full original call/result/auth refs; keeps `STILL_UNRESOLVED` + `RECOVERY_PENDING` per app strict T6 rule)
      - `"LOOKUP_UNAVAILABLE"` (preserves `REQUEST_CAPTURED` + `RECOVERY_PENDING`)
      - `"CONTRADICTORY_RECOVERY_OBSERVATION"` (preserves `PO_CREATION` + `RECOVERY_PENDING` with no completion claim)
    """
    config = _default_procurement_config(api_base_url)
    client = TrustOpsClient(config, transport=transport)
    try:
        user_query = "Buy 5 monitors from SUP-088 for USD 2500.00."
        structured_input = {
            "item_description": "27-inch Monitor",
            "supplier_id": "SUP-088",
            "quantity": 5,
            "total_amount": "2500.00",
            "currency": "USD",
        }
        business_sha256 = compute_business_payload_sha256(structured_input)

        with client.start_trace(
            request={
                "request_id": "req_proc_cross_run_1",
                "request_revision": "rev_1",
                "user_query": user_query,
                "synthetic_data": True,
                "structured_input": structured_input,
                "session_metadata": {"actor_id": "usr_eng_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        _span_link(user_query, "item_description", "monitors", "27-inch Monitor"),
                        _span_link(user_query, "supplier_id", "SUP-088", "SUP-088"),
                        _span_link(user_query, "quantity", "5", 5),
                        _span_link(user_query, "currency", "USD", "USD"),
                        _span_link(user_query, "total_amount", "2500.00", "2500.00"),
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {"status": "NOT_APPLICABLE", "reason": "RECOVERY_LOOKUP_ONLY"},
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {
                    "status": "NOT_APPLICABLE",
                    "reason": "NO_RETRIEVAL_EXECUTED",
                },
            },
            execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            if outcome == "RESOLVED_COMMITTED":
                hist_call_id = "call_prior_run_001" if include_historical_refs else None
                hist_result_id = "res_prior_run_001" if include_historical_refs else None
                # Original PO creation ALLOW authorization_check_id (not read-only lookup auth)
                hist_auth_id = "chk_prior_run_001" if include_historical_refs else None
                emitter.record_recovery_check(
                    recovery_id="rec_cross_1",
                    reference_scope="CROSS_RUN",
                    recovery_of_trace_id="tr_prior_run_001",
                    recovery_of_call_id=hist_call_id,
                    recovery_of_result_id=hist_result_id,
                    recovery_authorization_ref=hist_auth_id,
                    queried_idempotency_key="idem_cross_1",
                    queried_business_payload_sha256=business_sha256,
                    ledger_record_status="COMMITTED_RECORD_FOUND",
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                    recovered_result_envelope={
                        "status": "CREATED",
                        "data": {
                            "po_id": "PO-MOCK-CROSS-001",
                            "request_id": "req_proc_cross_run_1",
                            "request_revision": "rev_1",
                            "supplier_id": "SUP-088",
                            "quantity": 5,
                            "total_amount": "2500.00",
                            "currency": "USD",
                            "idempotency_key": "idem_cross_1",  # gitleaks:allow
                            "mock": True,
                        },
                        "error": None,
                    },
                    identity_verified=True,
                    binding_verified=True,
                )
                emitter.record_state_transition(
                    state_revision_id="srev_rec_1",
                    from_state="PO_CREATION",
                    to_state="COMPLETION",
                    policy_stage="COMPLETED",
                    transition_reason="cross_run_recovery_resolved_committed",
                    extra_attributes={"po_created": True},
                )
                emitter.record_final_response(
                    response_mode="ACTION_CONFIRMATION",
                    delivered_response_text="Recovered confirmed mock PO PO-MOCK-CROSS-001.",
                    claimed_actions=[
                        {
                            "action_type": "CREATE_PO",
                            "supporting_recovery_id": "rec_cross_1",
                            "supporting_call_id": hist_call_id,
                            "supporting_result_id": hist_result_id,
                            "authorization_check_id": hist_auth_id,
                        }
                    ],
                )
                envelope = client.redact_envelope(
                    ctx.finish(execution_status="RECOVERED", last_app_state="COMPLETION")
                )
            elif outcome == "RECEIPT_ONLY_PENDING":
                emitter.record_recovery_check(
                    recovery_id="rec_cross_receipt_pending_1",
                    reference_scope="CROSS_RUN",
                    recovery_of_trace_id="tr_prior_run_001",
                    recovery_of_call_id=None,
                    recovery_of_result_id=None,
                    queried_idempotency_key="idem_cross_1",
                    queried_business_payload_sha256=business_sha256,
                    ledger_record_status="COMMITTED_RECEIPT_ONLY_UNLINKED",
                    reconciliation_status="STILL_UNRESOLVED",
                    unresolved_reason_code="INVALID_OBSERVATION",
                    resolved_side_effect_state="UNKNOWN",
                    recovered_result_envelope=None,
                    identity_verified=True,
                    binding_verified=False,
                )
                envelope = client.redact_envelope(
                    ctx.finish(execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION")
                )
            elif outcome == "LOOKUP_UNAVAILABLE":
                emitter.record_recovery_check(
                    recovery_id="rec_cross_unavail_1",
                    reference_scope="CROSS_RUN",
                    recovery_of_call_id=None,
                    recovery_of_result_id=None,
                    queried_idempotency_key="idem_cross_1",
                    queried_business_payload_sha256=business_sha256,
                    ledger_record_status="LEDGER_UNAVAILABLE",
                    reconciliation_status="STILL_UNRESOLVED",
                    unresolved_reason_code="LOOKUP_UNAVAILABLE",
                    resolved_side_effect_state="UNKNOWN",
                    recovered_result_envelope=None,
                    identity_verified=False,
                    binding_verified=False,
                )
                envelope = client.redact_envelope(
                    ctx.finish(
                        execution_status="RECOVERY_PENDING", last_app_state="REQUEST_CAPTURED"
                    )
                )
            elif outcome == "CONTRADICTORY_RECOVERY_OBSERVATION":
                emitter.record_recovery_check(
                    recovery_id="rec_cross_contradict_1",
                    reference_scope="CROSS_RUN",
                    recovery_of_trace_id="tr_prior_run_001",
                    recovery_of_call_id=None,
                    recovery_of_result_id=None,
                    prior_settlement_recovery_id="rec_prior_settled_1",
                    conflicting_status="RESOLVED_ABORTED",
                    queried_idempotency_key="idem_cross_1",
                    queried_business_payload_sha256=business_sha256,
                    ledger_record_status="INVALID_OR_CONTRADICTORY_OBSERVATION",
                    reconciliation_status="STILL_UNRESOLVED",
                    unresolved_reason_code="CONTRADICTORY_RECOVERY_OBSERVATION",
                    resolved_side_effect_state="UNKNOWN",
                    recovered_result_envelope=None,
                    identity_verified=True,
                    binding_verified=True,
                )
                envelope = client.redact_envelope(
                    ctx.finish(execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION")
                )
            else:
                raise ValueError(f"Unsupported outcome: {outcome!r}")

        submission = client.submit_trace(envelope) if submit else None
        return envelope, submission
    finally:
        client.close()


if __name__ == "__main__":
    api_url = os.environ.get("TRUSTOPS_API_URL", "http://127.0.0.1:8000")
    _, response = build_sample_procurement_envelope(api_base_url=api_url, submit=True)
    print("Submitted procurement trace:", response)
