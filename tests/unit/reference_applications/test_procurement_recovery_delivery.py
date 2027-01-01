"""M3C.4C-F01: the actual delivered recovery JSON must substantiate the claim."""

import json
from dataclasses import replace
from hashlib import sha256
from io import StringIO
from typing import Any

import pytest

from trustops_procurement_agent.canonical_adapter import build_projection_document
from trustops_procurement_agent.history import SyntheticHistory
from trustops_procurement_agent.offline import _local_evidence, record_delivery
from trustops_procurement_agent.producer_observations import Delivery, Observation, Recovery
from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import Workflow
from trustops_sdk.validate_s1_01_schema_v1_11 import validate_trace_envelope

from .test_procurement_scaffold import fixtures


class Session:
    def __init__(self, key: str = "delivery-key", *, resolve: bool = True) -> None:
        self.key = key
        self.request, self.tools = fixtures()
        self.history = SyntheticHistory()
        self.tools.history = self.history
        self.tools.po_outcome = "UNKNOWN_OUTCOME"
        source: list[Observation] = []
        first = Workflow(self.tools, history=self.history, observations=source)
        assert first.run(self.request, idempotency_key=key).status == "RECOVERY_PENDING"
        self.origin = self.history.records[0]
        self.original = build_projection_document(source)
        if resolve:
            self.tools.record_mock_resolution(key, aborted=False)
        self.observations: list[Observation] = []
        self.sink = RecordingSink()
        self.result = Workflow(
            self.tools, self.sink, history=self.history, observations=self.observations
        ).run(self.request, idempotency_key=key, recovery_only=True)
        self.settlement = self.history.settlements.get(key)
        self.payload = _local_evidence(self.result, self.sink.events, key)

    def capture(
        self, payload: str, *, successful: bool = True, events: list[AppEvent] | None = None
    ) -> list[Observation]:
        stream = StringIO()
        if successful:
            assert stream.write(payload) == len(payload)
            stream.flush()
        captured = self.observations[:]
        record_delivery(
            captured,
            stream.getvalue(),
            self.sink.events if events is None else events,
            successful=successful,
        )
        return captured

    def assert_no_additional_operations(self) -> None:
        assert self.tools.dispatch_count == self.tools.check_count == 1
        assert self.history.records == [self.origin]
        assert self.history.settlements.get(self.key) is self.settlement


def final_responses(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        event["attributes"]
        for event in document["sdk_projection_envelope"]["events"]
        if event["event_type"] == "final_response"
    ]


def changed_payload(payload: str, mode: str) -> str:
    body = json.loads(payload)
    if mode == "malformed":
        return payload[:-4]
    if mode == "duplicate-field":
        return payload.replace(
            '"status": "SUCCEEDED"', '"status": "BLOCKED", "status": "SUCCEEDED"', 1
        )
    if mode == "blocked":
        body["result"].update(
            status="BLOCKED", po_id=None, effect_status="NOT_DISPATCHED", effect_state="NONE"
        )
        body["events"] = []
    elif mode == "wrong-po":
        body["result"]["po_id"] = "unrelated-po"
        for event in body["events"]:
            event["details"]["po_id"] = "unrelated-po"
    elif mode == "blank-po":
        body["result"]["po_id"] = " "
    elif mode == "missing-po":
        del body["result"]["po_id"]
    elif mode == "missing-confirmation":
        body["events"].pop()
    elif mode == "ambiguous-confirmation":
        body["events"].append(body["events"][-1])
    elif mode == "wrong-order":
        body["events"].reverse()
    elif mode == "wrong-recovery":
        body["events"][-1]["details"]["supporting_recovery_id"] = "unrelated-recovery"
    elif mode == "wrong-call":
        body["events"][-1]["details"]["supporting_call_id"] = "unrelated-call"
    elif mode == "wrong-result":
        body["events"][-1]["details"]["supporting_result_id"] = "unrelated-result"
    elif mode == "wrong-auth":
        body["events"][-1]["details"]["authorization_check_id"] = "unrelated-check"
    elif mode == "wrong-request":
        body["events"][0]["request_id"] = "unrelated-request"
    elif mode == "wrong-revision":
        body["events"][0]["details"]["request_revision"] = "unrelated-revision"
    elif mode == "wrong-effect":
        body["result"]["effect_state"] = "UNKNOWN"
    elif mode == "bool-dispatch":
        body["result"]["po_dispatches"] = False
    elif mode == "unknown-claim":
        body["events"][-1]["details"]["other_po_id"] = "unrelated-po"
    else:
        raise AssertionError(mode)
    return json.dumps(body)


@pytest.mark.parametrize(
    "mode",
    [
        "blocked",
        "wrong-po",
        "blank-po",
        "missing-po",
        "missing-confirmation",
        "ambiguous-confirmation",
        "wrong-order",
        "malformed",
        "duplicate-field",
        "wrong-recovery",
        "wrong-call",
        "wrong-result",
        "wrong-auth",
        "wrong-request",
        "wrong-revision",
        "wrong-effect",
        "bool-dispatch",
        "unknown-claim",
    ],
)
def test_contradictory_delivered_content_rejects_projection(mode: str) -> None:
    session = Session()
    text = changed_payload(session.payload, mode)
    captured = session.capture(text)
    delivery = captured[-1]
    assert isinstance(delivery.fact, Delivery) and delivery.fact.text == text
    assert delivery.output is not None
    assert delivery.output.text_sha256 == sha256(text.encode()).hexdigest()
    with pytest.raises(ValueError, match="Delivered"):
        build_projection_document(captured)
    session.assert_no_additional_operations()


@pytest.mark.parametrize("key", ["delivery-key", "RECOVERY"])
def test_matching_delivery_preserves_text_and_references(key: str) -> None:
    session = Session(key)
    # The PO includes the synthetic key; the local contract masks it in the actual output.
    assert json.loads(session.payload)["result"]["po_id"] == "recovered-[redacted]"
    captured = session.capture(session.payload)
    envelope = build_projection_document(captured)
    response = final_responses(envelope)
    assert len(response) == 1
    attrs = response[0]
    assert attrs["delivered_response_text"] == session.payload
    assert attrs["response_mode"] == "ACTION_CONFIRMATION"
    claim = attrs["claimed_actions"][0]
    assert claim["claimed_po_id"] == session.result.po_id
    assert claim["supporting_call_id"] == session.origin.call_id
    assert claim["supporting_result_id"] == session.origin.result_id
    assert claim["authorization_check_id"] == session.origin.authorization_id
    events = envelope["sdk_projection_envelope"]["events"]
    recovery = next(e for e in events if e["event_type"] == "recovery_check")
    final = next(e for e in events if e["event_type"] == "final_response")
    assert recovery["sequence_number"] < final["sequence_number"]
    assert recovery["attributes"]["reference_scope"] == "CROSS_RUN"
    assert recovery["attributes"]["recovery_of_trace_id"] == session.origin.claim.trace_id
    assert claim["supporting_recovery_id"] == recovery["attributes"]["recovery_id"]
    assert final_responses(build_projection_document(captured)) == response
    for strict in (False, True):
        assert validate_trace_envelope(
            envelope["sdk_projection_envelope"],
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict,
        ).passed
    session.assert_no_additional_operations()


@pytest.mark.parametrize("mode", ["missing", "failed", "pending"])
def test_unconfirmed_delivery_has_no_claim(mode: str) -> None:
    session = Session(resolve=mode != "pending")
    captured = (
        session.observations
        if mode == "missing"
        else session.capture(session.payload, successful=mode != "failed")
    )
    assert not final_responses(build_projection_document(captured))
    session.assert_no_additional_operations()


@pytest.mark.parametrize(
    "mode", ["stale-digest", "stale-references", "missing-text", "missing-events", "wrong-origin"]
)
def test_delivery_observation_cannot_be_rebound(mode: str) -> None:
    session = Session()
    captured = session.capture(session.payload, events=[] if mode == "missing-events" else None)
    observed = captured[-1]
    assert isinstance(observed.fact, Delivery)
    assert observed.output is not None
    if mode == "stale-digest":
        captured[-1] = replace(observed, fact=replace(observed.fact, text=session.payload + " "))
    elif mode == "stale-references":
        text = changed_payload(session.payload, "wrong-po")
        captured[-1] = replace(
            observed,
            fact=replace(observed.fact, text=text),
            output=replace(observed.output, text_sha256=sha256(text.encode()).hexdigest()),
        )
    elif mode == "missing-text":
        captured[-1] = replace(observed, fact=replace(observed.fact, text=None))
    elif mode == "wrong-origin":
        index = next(i for i, item in enumerate(captured) if isinstance(item.fact, Recovery))
        item = captured[index]
        assert isinstance(item.fact, Recovery) and item.fact.origin is not None
        origin = item.fact.origin
        captured[index] = replace(
            item,
            fact=replace(
                item.fact,
                origin=replace(origin, claim=replace(origin.claim, trace_id="other-trace")),
            ),
        )
    with pytest.raises(ValueError):
        build_projection_document(captured)
    session.assert_no_additional_operations()
