"""A15 controls for each retained ownership source on the same synthetic port."""

from dataclasses import fields, replace
from unittest.mock import Mock

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.history import Claim, SyntheticHistory
from trustops_procurement_agent.producer_observations import Invocation, Observation
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import Workflow

OWNERSHIP_STORES = (
    "roots",
    "reservations",
    "claims",
    "settlements",
    "_originals",
    "records",
    "witnesses",
    "contradictions",
)


@pytest.mark.parametrize("survivor", [*OWNERSHIP_STORES, "contradictory-keys"])
@pytest.mark.parametrize("explicit", [False, True])
def test_retained_dispatch_veto(survivor: str, explicit: bool) -> None:
    request = offline._purchase_request(
        "Office equipment", 1, "6000.0", "USD", "SUP-088", "Replace worn equipment."
    )
    tools = offline._tools_for(request, "unknown-outcome")
    port = Mock(wraps=tools)
    first = Workflow(port)
    original_key = "first"
    assert first.run(request, idempotency_key=original_key).status == "RECOVERY_PENDING"
    tools.record_mock_resolution(original_key, aborted=False)
    first_result = first.run(request, idempotency_key=original_key, recovery_only=True)
    assert first_result.status == "SUCCEEDED"
    history = first.history
    settled = history.settlements[original_key]
    tools.record_mock_resolution(original_key, aborted=True)
    assert (
        first.run(request, idempotency_key=original_key, recovery_only=True).status
        == "RECOVERY_PENDING"
    )
    assert history.settlements[original_key] is settled
    tools._ledger.clear()
    tools._root_keys.clear()
    tools._dispatch_sources.clear()
    keep = {"records", "contradictions"} if survivor == "contradictory-keys" else {survivor}
    for field in fields(SyntheticHistory):
        value = getattr(history, field.name)
        if isinstance(value, (dict, list)) and field.name not in keep:
            value.clear()
    if survivor == "contradictory-keys":
        [record] = history.records
        history.records[0] = replace(record, claim=replace(record.claim, key="disputed"))
    tools.po_outcome = "CREATED"
    before = (tools.check_count, port.create_purchase_order.call_count, tools.dispatch_count)
    observations: list[Observation] = []
    sink = RecordingSink()
    second = Workflow(port, sink, history=history if explicit else None, observations=observations)
    retries = port.recover_purchase_order.call_count
    for key in ("replacement", original_key, "replacement", original_key):
        for only in (False, True):
            result = second.run(request, idempotency_key=key, recovery_only=only)
            assert result.status in ("RECOVERY_PENDING", "BLOCKED")
            assert result.po_id is None
    assert 0 < port.recover_purchase_order.call_count - retries <= 8
    assert (
        tools.check_count,
        port.create_purchase_order.call_count,
        tools.dispatch_count,
    ) == before
    assert not any(isinstance(o.fact, Claim) for o in observations)
    assert not any(
        isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
        for o in observations
    )
    assert all(event.kind != "final_response" for event in sink.events)
    assert tools._sessions[original_key] is history
    if "settlements" in keep:
        assert history.settlements[original_key] is settled

    other = replace(request, request_id="independent-root", quantity=2)
    approved = offline._tools_for(other, "approved")
    tools.approval_request = approved.approval_request
    tools.submission = approved.submission
    tools.observation = approved.observation
    result = second.run(other, idempotency_key="independent")
    assert result.status == "SUCCEEDED"
    assert tools.dispatch_count == before[2] + 1
