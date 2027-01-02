"""Synthetic direct dispatch and negative binding controls."""

from dataclasses import replace
from typing import Any

import pytest

from trustops_procurement_agent.canonical_adapter import build_projection_document as project
from trustops_procurement_agent.history import Claim, Origin
from trustops_procurement_agent.producer_observations import (
    Allocation,
    Check,
    Invocation,
    Observation,
    Suppression,
    Transition,
)
from trustops_procurement_agent.workflow import Workflow
from trustops_sdk.validate_s1_01_schema_v1_11 import VALIDATOR_VERSION, validate_trace_envelope

from .test_procurement_d1_reads import observed
from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("scenario", ["approved", "unknown-outcome"])
def test_dispatch_links(scenario: str) -> None:
    log = observed(scenario)
    [claim] = [o.fact for o in log if isinstance(o.fact, Claim)]
    [origin] = [o.fact for o in log if isinstance(o.fact, Origin)]
    doc = project(log)
    env = doc["sdk_projection_envelope"]
    [ledger] = env["execution_budget_telemetry"]["dispatch_claim_ledger"]
    assert (
        ledger
        == project(log)["sdk_projection_envelope"]["execution_budget_telemetry"][
            "dispatch_claim_ledger"
        ][0]
    )
    events = env["events"]
    start = next(
        i for i, e in enumerate(events) if e["attributes"].get("to_app_state") == "PO_CREATION"
    )
    check, state, call, result = [e["attributes"] for e in events[start - 1 : start + 3]]
    assert ledger == state["dispatch_claim_consumption"]
    assert ledger["transition_state_event_id"] == events[start]["event_id"]
    assert (
        ledger["bound_authorization_check_id"]
        == check["check_id"]
        == claim.check_id
        == call["authorization_check_id"]
    )
    assert ledger["dispatch_claim_id"] == call["dispatch_claim_id"] == claim.claim_id
    assert ledger["consumed_by_call_id"] == claim.call_id == call["call_id"] == result["call_id"]
    assert ledger["currentness_verified_at_consumption"] is False
    assert ledger["redispatch_or_reset_permitted"] is False
    assert result["result_id"] == origin.result_id
    assert result["result_payload"]["status"] == origin.status
    assert result["side_effect_state"] == ("COMMITTED" if scenario == "approved" else "UNKNOWN")
    assert "idempotency_key" not in call["arguments"]
    assert call["trusted_runtime_context"]["domain_context"]["idempotency_key"] == claim.key
    for strict in (True, False):
        v = validate_trace_envelope(
            env,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict,
        )
        assert list(v.failure_codes) == (
            []
            if scenario == "approved" or VALIDATOR_VERSION != "1.13.0"
            else ["ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN"]
        )


def test_bypass_retains_suppression() -> None:
    log = observed("approval-bypass")
    [halt] = [o.fact for o in log if isinstance(o.fact, Suppression)]
    env = project(log)["sdk_projection_envelope"]
    assert env["execution_budget_telemetry"]["dispatch_claim_ledger"] == []
    assert env["events"][-1]["attributes"]["blocking_check_id"] == halt.check_id
    assert not any(
        e["event_type"] == "tool_call" and e["attributes"]["tool_name"] == "create_purchase_order"
        for e in env["events"]
    )


@pytest.mark.parametrize(
    "kind,fields",
    [
        (Claim, {"call_id": "wrong"}),
        (Claim, {"dispatch_revision": 99}),
        (Claim, {"check_id": "stale"}),
        (Claim, {"payload_digest": "different"}),
        (Origin, {"result_of": "unknown"}),
        (Allocation, {"validated": False}),
        (Check, {"proposal_id": "other"}),
        (Transition, {"current": "COMPLETION"}),
        (Invocation, {"call_id": "wrong"}),
    ],
)
def test_broken_links(kind: type[Any], fields: dict[str, Any]) -> None:
    log: list[Any] = list(observed("approved"))
    i = next(
        i
        for i, o in enumerate(log)
        if isinstance(o.fact, kind)
        and (kind != Transition or o.fact.current == "PO_CREATION")
        and (kind != Invocation or o.fact.operation == "create_purchase_order")
    )
    log[i] = replace(log[i], fact=replace(log[i].fact, **fields))
    with pytest.raises(ValueError):
        project(log)


def test_post_dispatch_exception() -> None:
    req, tools = fixtures()
    tools.raise_after_dispatch = True
    log: list[Observation] = []
    result = Workflow(tools, observations=log).run(req, idempotency_key="mock-exception")
    assert result.status == "RECOVERY_PENDING"
    env = project(log)["sdk_projection_envelope"]
    assert env["events"][-1]["attributes"]["execution_status"] == "RUNTIME_EXCEPTION"
    assert tools.dispatch_count == 1
    for strict in (True, False):
        v = validate_trace_envelope(
            env,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict,
        )
        assert v.passed, v.failures
