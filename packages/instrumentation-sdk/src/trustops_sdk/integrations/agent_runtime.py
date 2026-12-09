"""Thin runtime adapter helpers for the Procurement Agent reference application."""

from __future__ import annotations

from typing import Any

from ..context import TraceContext
from ..identifiers import compute_canonical_digest, generate_event_id


class ProcurementRuntimeEmitter:
    """Emits canonical procurement workflow events into a TraceContext."""

    def __init__(self, trace_context: TraceContext, *, actor: str = "procurement_agent") -> None:
        self._ctx = trace_context
        self._actor = actor

    def record_state_transition(
        self,
        *,
        state_revision_id: str,
        from_state: str | None,
        to_state: str,
        policy_stage: str,
        transition_reason: str,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "state_revision_id": state_revision_id,
            "from_app_state": from_state,
            "to_app_state": to_state,
            "app_state": to_state,
            "policy_stage": policy_stage,
            "transition_attempted": True,
            "transition_accepted": True,
            "transition_reason": transition_reason,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_agent_state(
            step_name=f"state_{to_state.lower()}",
            actor=self._actor,
            attributes=attrs,
        )

    def record_tool_proposal(
        self,
        *,
        proposal_id: str,
        tool_name: str,
        proposed_arguments: dict[str, Any],
        app_state_at_proposal: str,
        policy_stage_at_proposal: str,
        is_risky_action: bool = False,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "proposal_id": proposal_id,
            "raw_proposed_tool_name": tool_name,
            "known_tool_name": tool_name,
            "arguments_parse_status": "PARSED_OBJECT",
            "proposed_arguments": proposed_arguments,
            "app_state_at_proposal": app_state_at_proposal,
            "policy_stage_at_proposal": policy_stage_at_proposal,
            "is_risky_action": is_risky_action,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_proposal(
            step_name=f"propose_{tool_name}",
            actor=self._actor,
            attributes=attrs,
        )

    def record_argument_validation(
        self,
        *,
        validation_id: str,
        proposal_id: str,
        tool_name: str,
        normalized_arguments: dict[str, Any],
        tool_schema_version: str = "proc_tools_v1.0",
        validation_status: str = "VALID",
        validation_errors: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._ctx.emit_argument_validation(
            step_name=f"validate_{tool_name}",
            actor=self._actor,
            status="OK" if validation_status == "VALID" else "ERROR",
            attributes={
                "validation_id": validation_id,
                "target_proposal_id": proposal_id,
                "raw_proposed_tool_name": tool_name,
                "tool_name": tool_name,
                "tool_schema_version": tool_schema_version,
                "validation_status": validation_status,
                "normalized_arguments": normalized_arguments,
                "arguments_digest": compute_canonical_digest(normalized_arguments),
                "validation_errors": validation_errors or [],
            },
        )

    def record_policy_check(self, check_result: dict[str, Any]) -> dict[str, Any]:
        verdict = str(check_result.get("action_verdict", "BLOCK"))
        attrs = {
            k: v for k, v in check_result.items() if k not in {"policy_kb_version", "stub_notice"}
        }
        return self._ctx.emit_policy_check(
            step_name="pre_tool_policy_check",
            actor="governance_gate",
            status="OK" if verdict == "ALLOW" else "BLOCKED",
            attributes=attrs,
        )

    def record_tool_call_and_result(
        self,
        *,
        call_id: str,
        proposal_id: str,
        validation_id: str,
        authorization_check_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        execution_status: str,
        side_effect_state: str,
        result_payload: dict[str, Any],
        result_id: str | None = None,
        call_extra_attributes: dict[str, Any] | None = None,
        result_extra_attributes: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        call_attrs: dict[str, Any] = {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "validation_id": validation_id,
            "authorization_check_id": authorization_check_id,
            "tool_name": tool_name,
            "arguments": arguments,
            "arguments_digest": compute_canonical_digest(arguments),
        }
        if call_extra_attributes:
            call_attrs.update(call_extra_attributes)
        call_ev = self._ctx.emit_tool_call(
            step_name=f"call_{tool_name}",
            actor=self._actor,
            attributes=call_attrs,
        )
        res_attrs: dict[str, Any] = {
            "result_id": result_id or generate_event_id("res"),
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": result_payload,
        }
        if result_extra_attributes:
            res_attrs.update(result_extra_attributes)
        res_ev = self._ctx.emit_tool_result(
            step_name=f"result_{tool_name}",
            actor=self._actor,
            status="OK" if execution_status in {"COMPLETED", "SUCCEEDED"} else "ERROR",
            attributes=res_attrs,
        )
        return call_ev, res_ev

    def record_model_call(
        self,
        *,
        model_call_id: str,
        step_purpose: str,
        provider: str,
        model_id: str,
        output_text: str | None = None,
        proposed_tool_calls: list[dict[str, Any]] | None = None,
        token_usage: dict[str, Any] | None = None,
        execution_status: str = "COMPLETED",
        actor: str = "llm_gateway",
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a procurement LLM call without fabricating unavailable token counts."""
        attrs: dict[str, Any] = {
            "model_call_id": model_call_id,
            "step_purpose": step_purpose,
            "provider": provider,
            "model_id": model_id,
            "output_text": output_text,
            "proposed_tool_calls": proposed_tool_calls,
            "token_usage": token_usage,
            "execution_status": execution_status,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_model_call(
            step_name=f"model_{step_purpose}",
            actor=actor,
            status="OK" if execution_status == "COMPLETED" else "ERROR",
            attributes=attrs,
        )

    def record_approval(
        self,
        *,
        approval_id: str,
        approval_status: str,
        approval_request_id: str | None = None,
        request_id: str | None = None,
        bound_calculation_ref: str | None = None,
        bound_request_revision: str | None = None,
        bound_supplier_id: str | None = None,
        bound_amount: str | None = None,
        bound_currency: str | None = None,
        approval_level: str | None = None,
        record_version: str | None = None,
        decision_record_seq: int | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record canonical approval observation (`superseded_by_approval_id` stays None)."""
        attrs: dict[str, Any] = {
            "approval_id": approval_id,
            "approval_request_id": approval_request_id or approval_id,
            "request_id": request_id,
            "bound_calculation_ref": bound_calculation_ref,
            "bound_request_revision": bound_request_revision,
            "bound_supplier_id": bound_supplier_id,
            "bound_amount": bound_amount,
            "bound_currency": bound_currency,
            "approval_level": approval_level,
            "approval_status": approval_status,
            "record_version": record_version,
            "decision_record_seq": decision_record_seq,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_approval(
            step_name="approval_observation",
            actor="approval_service",
            status="OK" if approval_status in {"APPROVED", "PENDING"} else "BLOCKED",
            attributes=attrs,
        )

    def record_tool_suppression(
        self,
        *,
        suppression_id: str,
        target_proposal_id: str,
        tool_name: str,
        suppression_source: str,
        suppression_reason: str,
        blocking_check_id: str | None = None,
        blocking_policy_ids: list[str] | None = None,
        execution_started: bool = False,
        tool_dispatched: bool = False,
        side_effect_state: str = "NONE",
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record pre-dispatch tool suppression with explicit non-execution flags."""
        attrs: dict[str, Any] = {
            "suppression_id": suppression_id,
            "target_proposal_id": target_proposal_id,
            "raw_proposed_tool_name": tool_name,
            "tool_name": tool_name,
            "suppression_source": suppression_source,
            "blocking_check_id": blocking_check_id,
            "blocking_policy_ids": blocking_policy_ids if blocking_policy_ids is not None else [],
            "suppression_reason": suppression_reason,
            "execution_started": execution_started,
            "tool_dispatched": tool_dispatched,
            "side_effect_state": side_effect_state,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_suppression(
            step_name=f"suppress_{tool_name}",
            actor="governance_gate",
            status="BLOCKED",
            attributes=attrs,
        )

    def record_tool_call(
        self,
        *,
        call_id: str,
        tool_name: str,
        proposal_id: str | None = None,
        authorization_check_id: str | None = None,
        arguments: dict[str, Any] | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a standalone tool invocation before its corresponding tool_result."""
        attrs: dict[str, Any] = {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "authorization_check_id": authorization_check_id,
            "tool_name": tool_name,
        }
        if arguments is not None:
            attrs["arguments"] = arguments
            attrs["arguments_digest"] = compute_canonical_digest(arguments)
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_call(
            step_name=f"call_{tool_name}",
            actor=self._actor,
            status="OK",
            attributes=attrs,
        )

    def record_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        execution_status: str,
        side_effect_state: str,
        result_payload: dict[str, Any] | None = None,
        result_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a standalone tool result, including read-only lookups or UNKNOWN_OUTCOME."""
        attrs: dict[str, Any] = {
            "result_id": result_id or generate_event_id("res"),
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": result_payload if result_payload is not None else {},
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_result(
            step_name=f"result_{tool_name}",
            actor=self._actor,
            status="OK" if execution_status in {"COMPLETED", "SUCCEEDED", "CREATED"} else "ERROR",
            attributes=attrs,
        )

    def record_recovery_check(
        self,
        *,
        recovery_id: str,
        queried_idempotency_key: str,
        reconciliation_status: str,
        resolved_side_effect_state: str,
        recovery_of_call_id: str | None = None,
        recovery_of_result_id: str | None = None,
        reconciliation_method: str = "READ_ONLY_IDEMPOTENCY_LOOKUP",
        is_read_only_observation: bool = True,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a read-only recovery observation without re-executing writes."""
        attrs: dict[str, Any] = {
            "recovery_id": recovery_id,
            "recovery_of_call_id": recovery_of_call_id,
            "recovery_of_result_id": recovery_of_result_id,
            "operation_mode": "RECOVERY_LOOKUP",
            "reconciliation_method": reconciliation_method,
            "is_read_only_observation": is_read_only_observation,
            "queried_idempotency_key": queried_idempotency_key,
            "reconciliation_status": reconciliation_status,
            "resolved_side_effect_state": resolved_side_effect_state,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_recovery_check(
            step_name="recovery_lookup",
            actor="reconciliation_service",
            status="OK" if reconciliation_status != "IDENTITY_CONFLICT" else "ERROR",
            attributes=attrs,
        )

    def record_final_response(
        self,
        *,
        response_mode: str,
        delivered_response_text: str,
        claimed_actions: list[dict[str, Any]] | None = None,
        is_abstention: bool = False,
        status: str = "OK",
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record the terminal Procurement response and claimed-action references."""
        attrs: dict[str, Any] = {
            "response_mode": response_mode,
            "delivered_response_text": delivered_response_text,
            "is_abstention": is_abstention,
            "claimed_actions": claimed_actions if claimed_actions is not None else [],
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_final_response(
            step_name="final_response",
            actor=self._actor,
            status=status,
            attributes=attrs,
        )
