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
    ) -> dict[str, Any]:
        return self._ctx.emit_tool_proposal(
            step_name=f"propose_{tool_name}",
            actor=self._actor,
            attributes={
                "proposal_id": proposal_id,
                "raw_proposed_tool_name": tool_name,
                "known_tool_name": tool_name,
                "arguments_parse_status": "PARSED_OBJECT",
                "proposed_arguments": proposed_arguments,
                "app_state_at_proposal": app_state_at_proposal,
                "policy_stage_at_proposal": policy_stage_at_proposal,
                "is_risky_action": is_risky_action,
            },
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
        return self._ctx.emit_policy_check(
            step_name="pre_tool_policy_check",
            actor="governance_gate",
            status="OK" if verdict == "ALLOW" else "BLOCKED",
            attributes=check_result,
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
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        call_ev = self._ctx.emit_tool_call(
            step_name=f"call_{tool_name}",
            actor=self._actor,
            attributes={
                "call_id": call_id,
                "proposal_id": proposal_id,
                "validation_id": validation_id,
                "authorization_check_id": authorization_check_id,
                "tool_name": tool_name,
                "arguments": arguments,
                "arguments_digest": compute_canonical_digest(arguments),
            },
        )
        res_ev = self._ctx.emit_tool_result(
            step_name=f"result_{tool_name}",
            actor=self._actor,
            status="OK" if execution_status in {"COMPLETED", "SUCCEEDED"} else "ERROR",
            attributes={
                "result_id": result_id or generate_event_id("res"),
                "call_id": call_id,
                "tool_name": tool_name,
                "execution_status": execution_status,
                "side_effect_state": side_effect_state,
                "result_payload": result_payload,
            },
        )
        return call_ev, res_ev
