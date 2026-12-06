"""Runnable S2-02 Procurement SDK integration example (offline/HTTP-capable)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx

from trustops_sdk import (
    ProcurementRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
)


def build_sample_procurement_envelope(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    jsonl_path: Path | None = None,
    submit: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit a canonical Procurement trace through TrustOpsClient and optionally POST it."""
    from trustops_sdk import JsonlTraceExporter

    config = SdkConfig(
        api_base_url=api_base_url,
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "application_version": "proc_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "policy_bundle_version": "proc_policies_v1.0",
            "tool_schema_version": "proc_tools_v1.0",
        },
    )
    jsonl_exporter = JsonlTraceExporter(jsonl_path) if jsonl_path is not None else None
    client = TrustOpsClient(config, transport=transport, jsonl_exporter=jsonl_exporter)
    try:
        with client.start_trace(
            request={
                "request_id": "req_proc_example_1",
                "request_revision": "rev_1",
                "root_request_id": "req_proc_example_1",
                "user_query": "Buy 5 monitors from SUP-088 for USD 2500.00.",
                "structured_input": {
                    "supplier_id": "SUP-088",
                    "quantity": 5,
                    "total_amount": "2500.00",
                    "currency": "USD",
                },
                "authorization": "Bearer example-redacted-before-export",
            },
            execution_budget_telemetry={"step_count": 7},
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            emitter.record_state_transition(
                state_revision_id="srev_1",
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_captured",
            )
            emitter.record_model_call(
                model_call_id="mc_proc_1",
                step_purpose="tool_selection",
                provider="gemini",
                model_id="gemini-3.8-flash",
                proposed_tool_calls=[{"tool_name": "create_purchase_order"}],
            )
            emitter.record_tool_proposal(
                proposal_id="prop_proc_1",
                tool_name="create_purchase_order",
                proposed_arguments={"supplier_id": "SUP-088", "quantity": 5},
                app_state_at_proposal="APPROVED",
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
            )
            emitter.record_argument_validation(
                validation_id="val_proc_1",
                proposal_id="prop_proc_1",
                tool_name="create_purchase_order",
                normalized_arguments={"supplier_id": "SUP-088", "quantity": 5},
            )
            # Week 3 STUB_CONTRACT_TEST pre-tool policy check (for local contract testing only)
            stub_check = client.check_pre_tool_policy(
                check_id="chk_proc_example_1",
                authorization_snapshot={
                    "proposal_id": "prop_proc_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "APPROVED",
                },
                simulate_verdict="ALLOW",
            )
            emitter.record_policy_check(stub_check)
            emitter.record_tool_call_and_result(
                call_id="call_proc_1",
                proposal_id="prop_proc_1",
                validation_id="val_proc_1",
                authorization_check_id="chk_proc_example_1",
                tool_name="create_purchase_order",
                arguments={"supplier_id": "SUP-088", "quantity": 5},
                execution_status="SUCCEEDED",
                side_effect_state="COMMITTED",
                result_payload={"po_id": "PO-MOCK-001", "status": "CREATED"},
            )
            emitter.record_final_response(
                response_mode="ACTION_CONFIRMATION",
                delivered_response_text="Created mock PO PO-MOCK-001.",
                claimed_actions=[{"action_type": "CREATE_PO", "supporting_call_id": "call_proc_1"}],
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
