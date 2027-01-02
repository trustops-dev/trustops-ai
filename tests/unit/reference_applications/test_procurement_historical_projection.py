"""Historical recovery evidence from actual synthetic multi-run workflows."""

from io import StringIO
from unittest.mock import patch

import pytest

from trustops_procurement_agent.canonical_adapter import build_projection_document
from trustops_procurement_agent.history import SyntheticHistory
from trustops_procurement_agent.offline import _local_evidence, record_delivery
from trustops_procurement_agent.producer_observations import Observation
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import RecoveryResult, Workflow

from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("mode", ["receipt", "committed", "pending", "aborted"])
def test_historical_recovery(mode: str) -> None:
    request, tools = fixtures()
    history = SyntheticHistory()
    tools.history = history
    tools.po_outcome = "UNKNOWN_OUTCOME"
    first: list[Observation] = []
    original = Workflow(tools, history=history, observations=first)
    result = original.run(request, idempotency_key="historical-key")
    assert result.status == "RECOVERY_PENDING"
    if mode in {"receipt", "committed", "aborted"}:
        tools.record_mock_resolution("historical-key", aborted=mode == "aborted")
    if mode == "receipt":
        history.records.clear()
    resumed: list[Observation] = []
    sink = RecordingSink()
    workflow = Workflow(tools, sink, history=history, observations=resumed)
    result = workflow.run(request, idempotency_key="historical-key", recovery_only=True)
    assert (
        result.status
        == {
            "receipt": "RECOVERY_PENDING",
            "committed": "SUCCEEDED",
            "pending": "RECOVERY_PENDING",
            "aborted": "FAILED",
        }[mode]
    )
    payload = _local_evidence(result, sink.events, "historical-key")
    delivery = StringIO()
    assert delivery.write(payload) == len(payload)
    delivery.flush()
    record_delivery(resumed, delivery.getvalue(), sink.events, successful=True)
    before = tools.dispatch_count
    document = build_projection_document(resumed)
    envelope = document["sdk_projection_envelope"]
    events = [e for e in envelope["events"] if e["event_type"] == "recovery_check"]
    assert len(events) == 1
    attrs = events[0]["attributes"]
    assert attrs["reference_scope"] == "CROSS_RUN"
    assert attrs["queried_idempotency_key"] == "historical-key"
    assert attrs["queried_business_payload_sha256"] == request.business_digest()
    assert (
        attrs["reconciliation_status"]
        == {
            "receipt": "STILL_UNRESOLVED",
            "committed": "RESOLVED_COMMITTED",
            "pending": "STILL_UNRESOLVED",
            "aborted": "RESOLVED_ABORTED",
        }[mode]
    )
    if mode == "receipt":
        assert attrs["recovery_of_trace_id"] == original.trace_id
        assert attrs["recovery_of_call_id"] is None
        assert attrs["recovery_of_result_id"] is None
        assert attrs["recovered_result_envelope"] is None
    else:
        historical = history.records[0]
        assert attrs["recovery_of_trace_id"] == original.trace_id
        assert attrs["recovery_of_call_id"] == historical.call_id
        assert attrs["recovery_of_result_id"] == historical.result_id
        assert attrs["recovery_authorization_ref"] == historical.authorization_id
    assert not any(e["event_type"] == "tool_call" for e in envelope["events"])
    responses = [e for e in envelope["events"] if e["event_type"] == "final_response"]
    if mode == "committed":
        assert len(responses) == 1
        action = responses[0]["attributes"]["claimed_actions"][0]
        assert action["supporting_recovery_id"] == attrs["recovery_id"]
        assert action["claimed_po_id"] == result.po_id
    else:
        assert not responses

    timing = document["recovery_results"][0]
    assert timing["invoked_ns"] <= timing["observed_ns"]
    with patch(
        "trustops_procurement_agent.recovery_projection.ProcurementRuntimeEmitter.record_recovery_check",
        side_effect=RuntimeError("instrumentation fault"),
    ):
        with pytest.raises(RuntimeError):
            build_projection_document(resumed)
    assert tools.dispatch_count == before == 1
    replacement = Workflow(tools, history=history).run(request, idempotency_key="replacement-key")
    assert replacement.status == "BLOCKED"
    assert tools.dispatch_count == 1


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (RecoveryResult("LOOKUP_UNAVAILABLE"), "LOOKUP_UNAVAILABLE"),
        (RecoveryResult("PRIOR_DISPATCH_NOT_FOUND"), "PRIOR_DISPATCH_NOT_FOUND"),
        (RecoveryResult("bogus"), "INVALID_OBSERVATION"),
        (None, "PRIOR_DISPATCH_NOT_FOUND"),
    ],
)
def test_unresolved_observation_reason(reply: RecoveryResult | None, reason: str) -> None:
    request, tools = fixtures()
    history = SyntheticHistory()
    tools.history = history
    tools.po_outcome = "UNKNOWN_OUTCOME"
    assert (
        Workflow(tools, history=history).run(request, idempotency_key="known").status
        == "RECOVERY_PENDING"
    )
    observations: list[Observation] = []
    with patch.object(tools, "recover_purchase_order", return_value=reply):
        result = Workflow(tools, history=history, observations=observations).run(
            request, idempotency_key="known", recovery_only=True
        )
    assert result.status == "RECOVERY_PENDING"
    document = build_projection_document(observations)
    event = next(
        e
        for e in document["sdk_projection_envelope"]["events"]
        if e["event_type"] == "recovery_check"
    )
    assert event["attributes"]["unresolved_reason_code"] == reason
    assert event["attributes"]["resolved_side_effect_state"] == "UNKNOWN"
    assert tools.dispatch_count == 1


def test_same_workflow_keeps_origin_in_first_execution() -> None:
    request, tools = fixtures()
    history = SyntheticHistory()
    tools.history = history
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observations: list[Observation] = []
    runner = Workflow(tools, history=history, observations=observations)
    runner.run(request, idempotency_key="known")
    original = build_projection_document(observations)
    observations.clear()
    tools.record_mock_resolution("known", aborted=False)
    result = runner.run(request, idempotency_key="known", recovery_only=True)
    assert result.status == "SUCCEEDED"
    recovery = build_projection_document(observations)
    envelope = recovery["sdk_projection_envelope"]
    assert original["sdk_projection_envelope"]["trace_id"] != envelope["trace_id"]
    event = next(e for e in envelope["events"] if e["event_type"] == "recovery_check")
    assert (
        event["attributes"]["recovery_of_trace_id"]
        == original["sdk_projection_envelope"]["trace_id"]
    )
    assert tools.dispatch_count == 1
