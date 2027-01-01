"""Regression controls for the original approval justification admission binding."""

from dataclasses import replace
from typing import cast
from unittest.mock import Mock

import pytest

from trustops_procurement_agent.producer_observations import Admission, Invocation, Observation
from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import Workflow

from .test_procurement_scaffold import fixtures

ORIGINAL = "  Original synthetic source reason  "
CHANGED = "Different synthetic reason"


@pytest.mark.parametrize("stage", ["search_policy", "calculate_approval_level"])
@pytest.mark.parametrize(
    ("initial", "later", "reason"),
    [
        (None, CHANGED, "APPROVAL_JUSTIFICATION_INVALID"),
        ("", CHANGED, "APPROVAL_JUSTIFICATION_INVALID"),
        (" \t\n ", CHANGED, "APPROVAL_JUSTIFICATION_INVALID"),
        (123, CHANGED, "APPROVAL_JUSTIFICATION_INVALID"),
        (ORIGINAL, CHANGED, "APPROVAL_BINDING_INVALID"),
        (ORIGINAL, None, "APPROVAL_BINDING_INVALID"),
    ],
)
@pytest.mark.parametrize("capture_enabled", [False, True])
def test_admission_cannot_be_replaced_by_a_downstream_read(
    stage: str, initial: object, later: str | None, reason: str, capture_enabled: bool
) -> None:
    request, tools = fixtures()
    request = replace(request, justification=cast(str | None, initial))
    assert tools.approval_request is None  # The unbound public mock must be safe as well.
    port = Mock(wraps=tools)
    original_read = getattr(tools, stage)

    def change_after_read(*args: object, **kwargs: object) -> object:
        result = original_read(*args, **kwargs)
        object.__setattr__(request, "justification", later)
        return result

    getattr(port, stage).side_effect = change_after_read
    sink = RecordingSink()
    observations: list[Observation] = []
    workflow = Workflow(port, sink, observations=observations if capture_enabled else None)
    outcome = workflow.run(request, idempotency_key="admission-bound")
    assert (outcome.status, outcome.reason, outcome.po_id) == ("BLOCKED", reason, None)
    assert request.justification == later
    port.request_approval.assert_not_called()
    port.check_purchase_order.assert_not_called()
    port.create_purchase_order.assert_not_called()
    assert tools.approval_submission_count == tools.dispatch_count == 0
    assert not workflow.history.approval_attempts and not workflow.history.claims
    assert all(event.kind != "final_response" for event in sink.events)
    if capture_enabled:
        admission = next(row.fact for row in observations if isinstance(row.fact, Admission))
        expected = initial if type(initial) is str and initial.strip() else None
        assert admission.approval_justification == expected
        assert not any(
            isinstance(row.fact, Invocation) and row.fact.approval is not None
            for row in observations
        )


@pytest.mark.parametrize("capture_enabled", [False, True])
def test_original_valid_admission_reaches_both_approval_calls(capture_enabled: bool) -> None:
    request, tools = fixtures()
    request = replace(request, justification=ORIGINAL)
    port = Mock(wraps=tools)
    observations: list[Observation] = []
    workflow = Workflow(port, observations=observations if capture_enabled else None)
    outcome = workflow.run(request, idempotency_key="valid-admission")
    assert outcome.status == "SUCCEEDED"
    assert tools.approval_submission_count == tools.dispatch_count == 1
    assert len(workflow.history.claims) == 1
    create, observe = [call.args[1] for call in port.request_approval.call_args_list]
    assert create.operation == "CREATE_APPROVAL_REQUEST"
    assert observe.operation == "OBSERVE_APPROVAL"
    assert create.arguments.approval_request_id is None
    assert observe.arguments.approval_request_id == tools.submission.approval_request_id
    assert create.arguments.justification == observe.arguments.justification == ORIGINAL
    assert create.trusted_context == observe.trusted_context
    if capture_enabled:
        admission = next(row.fact for row in observations if isinstance(row.fact, Admission))
        assert admission.approval_justification == ORIGINAL


def test_observation_consumer_cannot_replace_missing_authoritative_admission() -> None:
    request, tools = fixtures()
    request = replace(request, justification=None)
    port = Mock(wraps=tools)

    class MutatingSink(list[Observation]):
        def append(self, observation: Observation) -> None:
            super().append(observation)
            if isinstance(observation.fact, Admission):
                object.__setattr__(request, "justification", CHANGED)

    observations = MutatingSink()
    outcome = Workflow(port, observations=observations).run(request, idempotency_key="consumer")
    assert outcome.reason == "APPROVAL_JUSTIFICATION_INVALID"
    assert request.justification == CHANGED
    admission = observations[0].fact
    assert isinstance(admission, Admission) and admission.approval_justification is None
    port.request_approval.assert_not_called()
    port.create_purchase_order.assert_not_called()


def test_pending_transition_drift_refuses_observation_before_port_call() -> None:
    request, tools = fixtures()
    port = Mock(wraps=tools)
    observations: list[Observation] = []

    class MutatingSink(RecordingSink):
        def emit(self, event: AppEvent) -> None:
            super().emit(event)
            if (
                event.kind == "state_transition"
                and event.details.get("to_state") == "APPROVAL_PENDING"
            ):
                object.__setattr__(request, "justification", None)

    workflow = Workflow(port, MutatingSink(), observations=observations)
    outcome = workflow.run(request, idempotency_key="pending-drift")
    assert (outcome.status, outcome.reason) == ("BLOCKED", "APPROVAL_BINDING_INVALID")
    assert port.request_approval.call_count == 1
    assert port.request_approval.call_args.args[1].operation == "CREATE_APPROVAL_REQUEST"
    port.check_purchase_order.assert_not_called()
    port.create_purchase_order.assert_not_called()
    assert tools.approval_submission_count == 1 and tools.dispatch_count == 0
    assert not workflow.history.claims
    assert [
        row.fact.operation
        for row in observations
        if isinstance(row.fact, Invocation) and row.fact.approval is not None
    ] == ["CREATE_APPROVAL_REQUEST"]


def test_no_approval_path_remains_eligible_with_missing_justification() -> None:
    request, tools = fixtures()
    request = replace(request, justification=None)
    tools.calculation = replace(tools.calculation, approval_required=False, approval_level=None)
    port = Mock(wraps=tools)
    workflow = Workflow(port)
    initial = workflow.run(request, idempotency_key="legacy")
    assert initial.status == "SUCCEEDED"
    port.request_approval.assert_not_called()
    changed = replace(request, justification=CHANGED)
    assert changed == request and changed.business_digest() == request.business_digest()
    assert workflow.run(changed, idempotency_key="legacy", recovery_only=True) == initial
    assert workflow.run(changed, idempotency_key="replacement").status == "BLOCKED"
    assert tools.dispatch_count == 1 and tools.approval_submission_count == 0


def test_verified_and_receipt_only_recovery_are_independent_of_new_justification() -> None:
    request, tools = fixtures()
    workflow = Workflow(tools)
    result = workflow.run(request, idempotency_key="original")
    assert result.status == "SUCCEEDED"
    missing = replace(request, justification=None)
    assert workflow.run(missing, idempotency_key="original", recovery_only=True) == result
    sink = RecordingSink()
    resumed = Workflow(tools, sink)
    pending = resumed.run(missing, idempotency_key="original", recovery_only=True)
    assert (pending.status, pending.po_id) == ("RECOVERY_PENDING", None)
    assert resumed.run(missing, idempotency_key="replacement").status == "BLOCKED"
    assert tools.approval_submission_count == tools.dispatch_count == 1
    assert all(event.kind != "final_response" for event in sink.events)
