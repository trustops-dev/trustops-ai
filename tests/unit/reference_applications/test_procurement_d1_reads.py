"""Exercise partial SDK read events with live synthetic producer observations."""

from dataclasses import replace
from typing import Any

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.canonical_adapter import build_projection_document
from trustops_procurement_agent.producer_observations import Invocation, Observation, Return
from trustops_procurement_agent.workflow import Workflow
from trustops_sdk.identifiers import compute_canonical_digest

from .test_procurement_scaffold import fixtures


def observed(scenario: str) -> list[Observation]:
    log: list[Observation] = []
    offline.main([scenario], observations=log)
    return log


@pytest.mark.parametrize("scenario", offline.SCENARIOS)
def test_sdk_read_pairs(scenario: str) -> None:
    log = observed(scenario)
    doc = build_projection_document(log)
    env = doc["sdk_projection_envelope"]
    expected = ["search_policy", "get_supplier"]
    if scenario != "ineligible":
        expected.append("calculate_approval_level")
    assert env["is_partial_walkthrough"] is True
    assert [r["tool_name"] for r in doc["read_results"]] == expected
    events = [
        ev
        for ev in env["events"]
        if ev["event_type"] in ("tool_call", "tool_result")
        and ev["attributes"]["tool_name"] != "create_purchase_order"
    ]
    assert [e["event_type"] for e in events] == ["tool_call", "tool_result"] * (
        len(expected) + (0 if scenario == "ineligible" else 2)
    )
    events = events[: 2 * len(expected)]
    for row, start, end in zip(doc["read_results"], events[::2], events[1::2], strict=True):
        call = start["attributes"]
        result = end["attributes"]
        original = log[row["invocation_sequence"] - 1]
        reply = log[row["result_sequence"] - 1]
        assert isinstance(original.fact, Invocation) and isinstance(reply.fact, Return)
        assert original.fact == reply.fact.call
        assert call["call_id"] == original.fact.call_id == result["call_id"] == row["call_id"]
        assert result["result_id"] == row["result_id"]
        assert row["invoked_ns"] == original.observed_ns and row["returned_ns"] == reply.observed_ns
        assert row["elapsed_ns"] == reply.fact.elapsed_ns
        assert call["tool_name"] == result["tool_name"] == original.fact.operation
        assert call["arguments"] == dict(original.fact.read_inputs)
        assert call["arguments_digest"] == compute_canonical_digest(call["arguments"])
        assert call["authorization_check_id"] is None
        assert call["authorization_check_status"] == "NOT_PERFORMED_READ_ONLY"
        assert (
            call["trusted_runtime_context"]["budget_context"]["operation_mode"]
            == "READ_ONLY_LOOKUP"
        )
        assert result["side_effect_state"] == "NONE" and result["execution_status"] == "COMPLETED"
        assert result.get("linked_retrieval_id") is None
        assert result["result_payload"] == row["result_payload"]
        assert (
            "calculation_ref" not in call["arguments"] and "justification" not in call["arguments"]
        )
    assert len(env["execution_budget_telemetry"]["dispatch_claim_ledger"]) == int(
        scenario in ("approved", "unknown-outcome")
    )


@pytest.mark.parametrize(
    "defect", ["orphan", "unfinished", "repeat", "duration", "inputs", "wrong_type"]
)
def test_reject_incoherent_evidence(defect: str) -> None:
    log = observed("pending")
    i = next(
        i
        for i, o in enumerate(log)
        if isinstance(o.fact, Invocation) and o.fact.operation == "get_supplier"
    )
    call = log[i].fact
    reply = log[i + 1].fact
    assert isinstance(call, Invocation) and isinstance(reply, Return)
    if defect == "orphan":
        log[i + 1] = replace(
            log[i + 1], fact=replace(reply, call=replace(call, call_id="unrelated"))
        )
    elif defect == "unfinished":
        log = log[: i + 1]
    elif defect == "repeat":
        log.append(replace(log[i], sequence=len(log) + 1))
    elif defect == "duration":
        log[i + 1] = replace(log[i + 1], fact=replace(reply, elapsed_ns=-1))
    elif defect == "inputs":
        bad = replace(call, read_inputs=(("request_id", "other"), ("supplier_id", "other")))
        log[i] = replace(log[i], fact=bad)
        log[i + 1] = replace(log[i + 1], fact=replace(reply, call=bad))
    else:
        log[i + 1] = replace(log[i + 1], fact=replace(reply, value=None))
    with pytest.raises(ValueError):
        build_projection_document(log)


def test_repeat_projection_has_no_business_effects() -> None:
    req, tools = fixtures()
    log: list[Observation] = []
    Workflow(tools, observations=log).run(req, idempotency_key="synthetic-key")
    before = (len(log), tools.dispatch_count)
    a = build_projection_document(log)
    b = build_projection_document(log)
    assert a["read_results"] == b["read_results"]
    assert before == (len(log), tools.dispatch_count)


def test_failed_read_is_not_successfully_projected(monkeypatch: pytest.MonkeyPatch) -> None:
    req, tools = fixtures()

    def fail(*args: Any) -> None:
        raise RuntimeError("never export this detail")

    monkeypatch.setattr(tools, "get_supplier", fail)
    log: list[Observation] = []
    Workflow(tools, observations=log).run(req, idempotency_key="synthetic-key")
    doc = build_projection_document(log)
    assert doc["read_results"][-1]["mapping"] == "UNMAPPED_RETURN"
    assert "UNMAPPED_RETURNS" in doc["pending_mapping"]
    assert len(doc["sdk_projection_envelope"]["events"]) == 2
    assert "never export this detail" not in str(doc)
