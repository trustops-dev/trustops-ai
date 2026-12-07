"""Runnable S2-02 Procurement SDK integration example (offline/HTTP-capable)."""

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
    compute_canonical_digest,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import compute_business_payload_sha256


def build_sample_procurement_envelope(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    jsonl_path: Path | None = None,
    submit: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit a canonical Procurement trace through TrustOpsClient and optionally POST it."""
    config = SdkConfig(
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
            "sdk_version": "trustops_sdk_v0.1.0",
            "effective_config_ref": "cfg_proc_baseline_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {
                "temperature": 0.0,
                "retriever_top_k": 3,
                "approval_threshold_usd": "5000.00",
            },
        },
    )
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
        args_digest = compute_canonical_digest(po_args)
        business_sha256 = compute_business_payload_sha256(structured_input)

        dispatch_consumption = {
            "consumption_record_id": "dcons_proc_example_1",
            "dispatch_claim_id": "dclaim_req_proc_example_1",
            "root_request_id": "req_proc_example_1",
            "request_revision": "rev_1",
            "preallocated_at_proposal_id": "prop_proc_1",
            "bound_authorization_check_id": "chk_proc_example_1",
            "bound_action_verdict": "ALLOW",
            "transition_state_event_id": "evt_po_creation_state",
            "resulting_state_revision_id": "srev_3",
            "consumed_by_call_id": "call_proc_1",
            "bound_supplier_record_version": "sup_rec_88_v2",
            "bound_approval_record_version": None,
            "consumption_status": "CONSUMED_SINGLE_USE_LOCKED",
            "redispatch_or_reset_permitted": False,
            "observed_supplier_record_version_at_consumption": "sup_rec_88_v2",
            "observed_approval_record_version_at_consumption": None,
            "bound_decision_record_seq": None,
            "observed_decision_record_seq_at_consumption": None,
            "currentness_verified_at_consumption": True,
        }

        def _span_link(field_name: str, raw_sub: str, normalized_val: Any) -> dict[str, Any]:
            start = user_query.index(raw_sub)
            return {
                "field_name": field_name,
                "raw_substring": raw_sub,
                "raw_char_span": {"start": start, "end": start + len(raw_sub)},
                "normalized_value": normalized_val,
                "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
            }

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
                        _span_link("item_description", "monitors", "27-inch Monitor"),
                        _span_link("supplier_id", "SUP-088", "SUP-088"),
                        _span_link("quantity", "5", 5),
                        _span_link("currency", "USD", "USD"),
                        _span_link("total_amount", "2500.00", "2500.00"),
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
                "dispatch_claim_ledger": [dispatch_consumption],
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
                    "rendered_prompt_or_messages": [
                        {"role": "user", "content": user_query},
                    ],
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
                    "raw_arguments_serialized": json.dumps(po_args),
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
            # Week 3 STUB_CONTRACT_TEST pre-tool policy check (for local contract testing only)
            stub_check = client.check_pre_tool_policy(
                check_id="chk_proc_example_1",
                authorization_snapshot={
                    "proposal_id": "prop_proc_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "APPROVED",
                    "checked_app_state": "APPROVED",
                    "checked_source_state_revision": "srev_2",
                    "resulting_dispatch_state_revision": "srev_3",
                    "root_request_id": "req_proc_example_1",
                    "request_revision": "rev_1",
                    "operation_mode": "CREATE_PO",
                    "policy_id": "PROC-APPROVAL-01",
                    "policy_version": "kb_v3",
                    "policy_bundle_version": "proc_policies_v1.0",
                    "policy_id_resolution_status": "RESOLVED",
                    "validation_id": "val_proc_1",
                    "validated_arguments": po_args,
                    "arguments_digest": args_digest,
                    "supplier_evidence_ref": {
                        "result_id": "res_sup_example_1",
                        "supplier_id": "SUP-088",
                        "supplier_status": "APPROVED",
                        "supplier_record_version": "sup_rec_88_v2",
                        "latest_observed_supplier_record_version": "sup_rec_88_v2",
                        "is_current_at_check": True,
                    },
                    "calculation_evidence_ref": {
                        "result_id": "res_calc_example_1",
                        "calculation_ref": "calc_proc_example_1",
                        "approval_required": False,
                        "required_approval_level": None,
                    },
                    "approval_evidence_ref": None,
                    "dispatch_claim": {
                        "dispatch_claim_id": "dclaim_req_proc_example_1",
                        "claim_status_at_check": "AVAILABLE_AT_CHECK",
                        "currentness_verified": True,
                        "bound_supplier_record_version": "sup_rec_88_v2",
                        "bound_approval_record_version": None,
                    },
                },
                simulate_verdict="ALLOW",
            )
            emitter.record_policy_check(stub_check)
            ctx.emit_agent_state(
                event_id="evt_po_creation_state",
                step_name="state_po_creation",
                actor="procurement_agent",
                attributes={
                    "state_revision_id": "srev_3",
                    "from_app_state": "APPROVED",
                    "to_app_state": "PO_CREATION",
                    "app_state": "PO_CREATION",
                    "policy_stage": "PO_CREATION",
                    "transition_attempted": True,
                    "transition_accepted": True,
                    "transition_reason": "atomic_transition_on_policy_allow",
                    "authorization_basis": "NO_APPROVAL_REQUIRED_UNDER_THRESHOLD",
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
                    "bound_authorization_check_id": "chk_proc_example_1",
                    "bound_dispatch_claim_id": "dclaim_req_proc_example_1",
                    "dispatch_claim_consumption": dispatch_consumption,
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


if __name__ == "__main__":
    api_url = os.environ.get("TRUSTOPS_API_URL", "http://127.0.0.1:8000")
    _, response = build_sample_procurement_envelope(api_base_url=api_url, submit=True)
    print("Submitted procurement trace:", response)
