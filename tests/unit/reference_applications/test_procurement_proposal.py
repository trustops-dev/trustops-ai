"""Exercise the mocked model proposal boundary through the existing workflow."""

import json
from dataclasses import replace
from typing import Any, cast
from unittest.mock import Mock, patch

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.gemini_proposal import GeminiProposalProvider
from trustops_procurement_agent.proposal import (
    PO_TOOL,
    PROPOSAL_MODEL,
    ProposalContext,
    ProposalRejection,
    ProposalReply,
    ProviderFailure,
    ValidatedProposal,
    validate_proposal,
)
from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import PurchaseRequest, State, Workflow

REQUEST = PurchaseRequest(
    "mock-request",
    "rev-1",
    "Desktop",
    1,
    "7500.00",
    "USD",
    "SUP-088",
    "fixture-requester",
    "Replace a failed desktop in the synthetic fixture.",
)
CONTEXT = ProposalContext.from_request(REQUEST)


def _envelope(
    context: ProposalContext = CONTEXT, *, name: str = PO_TOOL, **overrides: object
) -> str:
    arguments = {**context.arguments(), **overrides}
    return json.dumps(
        {
            "request_revision": context.request_revision,
            "function_calls": [{"name": name, "arguments": arguments}],
        }
    )


def _event(sink: RecordingSink) -> AppEvent:
    return next(event for event in sink.events if event.kind == "proposal_provider")


def test_adapter_requests_only_projected_values_and_validates_single_proposal() -> None:
    transport = Mock(return_value=_envelope())
    reply = GeminiProposalProvider(transport).propose(CONTEXT)
    transport.assert_called_once_with(model=PROPOSAL_MODEL, tool=PO_TOOL, context=CONTEXT)
    assert PROPOSAL_MODEL == "gemini-3.8-flash"
    assert set(CONTEXT.__slots__) == set(CONTEXT.arguments()) | {"request_revision"}
    assert isinstance(reply, ProposalReply)
    assert validate_proposal(reply, CONTEXT) == ValidatedProposal(CONTEXT)


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ('{"request_revision":"rev-1","function_calls":[]}', "EMPTY_RESPONSE"),
        (
            '{"request_revision":"rev-1","function_calls":['
            '{"name":"create_purchase_order"},{"name":"get_supplier"}]}',
            "MULTIPLE_PROPOSALS",
        ),
        (
            json.dumps(
                {
                    "request_revision": CONTEXT.request_revision,
                    "function_calls": json.loads(_envelope())["function_calls"] * 2,
                }
            ),
            "MULTIPLE_PROPOSALS",
        ),
        ("{", "MALFORMED_RESPONSE"),
        ("null", "MALFORMED_RESPONSE"),
        ("[]", "MALFORMED_RESPONSE"),
        ("```json\n" + _envelope() + "\n```", "MALFORMED_RESPONSE"),
        (_envelope() + "{}", "MALFORMED_RESPONSE"),
        (
            _envelope().replace('"rev-1"', '"rev-1", "request_revision": "rev-1"'),
            "MALFORMED_RESPONSE",
        ),
        (
            _envelope().replace('"quantity": 1', '"quantity": 1, "quantity": 1'),
            "MALFORMED_RESPONSE",
        ),
        (_envelope().replace('"quantity": 1', '"quantity": NaN'), "MALFORMED_RESPONSE"),
        (_envelope().replace('"quantity": 1, ', ""), "INVALID_ARGUMENTS"),
        (
            _envelope().replace('"function_calls": [', '"function_calls": false, "extra": ['),
            "MALFORMED_RESPONSE",
        ),
        (_envelope(name="unknown_tool"), "UNSUPPORTED_TOOL"),
        (_envelope(name="get_supplier"), "UNSUPPORTED_TOOL"),
        (_envelope(quantity=True), "INVALID_ARGUMENTS"),
        (_envelope(quantity=1.0), "INVALID_ARGUMENTS"),
        (_envelope(quantity="1"), "INVALID_ARGUMENTS"),
        (_envelope(quantity=2), "INVALID_ARGUMENTS"),
        (_envelope(total_amount=7500), "INVALID_ARGUMENTS"),
        (_envelope(total_amount="7500.01"), "INVALID_ARGUMENTS"),
        (_envelope(total_amount="7500"), "INVALID_ARGUMENTS"),
        (_envelope(supplier_id="SUP-FABRICATED"), "INVALID_ARGUMENTS"),
        (_envelope(currency="EUR"), "INVALID_ARGUMENTS"),
        (_envelope(currency="usd"), "INVALID_ARGUMENTS"),
        (_envelope(item_description="Different item"), "INVALID_ARGUMENTS"),
        (_envelope(request_id="different-request"), "INVALID_ARGUMENTS"),
        (_envelope(replace(CONTEXT, request_revision="rev-2")), "REQUEST_REVISION_MISMATCH"),
        (_envelope(request_revision="rev-1"), "INVALID_ARGUMENTS"),
        (_envelope(approval_record={"approved": True}), "INVALID_ARGUMENTS"),
        (_envelope(authorization="ALLOW"), "INVALID_ARGUMENTS"),
        (_envelope(policy_verdict="ALLOW"), "INVALID_ARGUMENTS"),
        (_envelope(idempotency_key="fabricated"), "INVALID_ARGUMENTS"),
        (_envelope(dispatch_claim="fabricated"), "INVALID_ARGUMENTS"),
        (_envelope(unexpected="additional"), "INVALID_ARGUMENTS"),
    ],
)
def test_untrusted_response_fails_closed(response: str, reason: str) -> None:
    sink = RecordingSink()
    tools = offline._tools_for(REQUEST, "approved")
    transport = Mock(return_value=response)
    workflow = Workflow(tools, sink, proposal_provider=GeminiProposalProvider(transport))

    result = workflow.run(REQUEST, idempotency_key="runtime-key")

    assert (result.state, result.status, result.reason, result.po_id) == (
        State.APPROVED,
        "FAILED",
        reason,
        None,
    )
    assert transport.call_count == 1
    assert tools.check_count == tools.dispatch_count == 0
    assert not any(
        event.kind in {"tool_proposal", "policy_check", "tool_call"} for event in sink.events
    )
    assert _event(sink).details["proposal_id"] is None
    assert _event(sink).details["provider_outcome"] == "RESPONSE_RECEIVED"
    assert _event(sink).details["argument_validation_outcome"] == "REJECTED"
    assert _event(sink).details["suppression_reason"] == reason


@pytest.mark.parametrize(
    ("failure", "output", "configured", "limit", "outcome", "attempts"),
    [
        (None, None, True, 1, ProviderFailure.EMPTY_RESPONSE, 1),
        (None, "  ", True, 1, ProviderFailure.EMPTY_RESPONSE, 1),
        (TimeoutError("mock sensitive timeout text"), None, True, 1, ProviderFailure.TIMEOUT, 1),
        (
            ConnectionError("mock sensitive error text"),
            None,
            True,
            1,
            ProviderFailure.UNAVAILABLE,
            1,
        ),
        (None, None, False, 1, ProviderFailure.CONFIGURATION_UNAVAILABLE, 0),
        (None, None, True, 0, ProviderFailure.BUDGET_EXHAUSTED, 0),
    ],
)
def test_provider_failure_records_no_generation_success_or_fallback(
    failure: Exception | None,
    output: str | None,
    configured: bool,
    limit: int,
    outcome: ProviderFailure,
    attempts: int,
) -> None:
    transport = Mock(return_value=output, side_effect=failure)
    provider = GeminiProposalProvider(transport if configured else None, attempt_limit=limit)
    tools = offline._tools_for(REQUEST, "approved")
    sink = RecordingSink()
    result = Workflow(tools, sink, proposal_provider=provider).run(
        REQUEST, idempotency_key="runtime-key"
    )
    assert (result.state, result.status, result.reason, result.po_id) == (
        State.APPROVED,
        "FAILED",
        outcome,
        None,
    )
    details = _event(sink).details
    assert details["provider_outcome"] == details["suppression_reason"] == outcome
    assert details["argument_validation_outcome"] is None
    assert details["proposal_id"] is None
    assert details["provider_mode"] == "MOCKED"
    assert "mock sensitive" not in repr(sink.events)
    assert not any(
        event.kind in {"tool_proposal", "policy_check", "tool_call"} for event in sink.events
    )
    assert tools.dispatch_count == tools.check_count == 0
    assert transport.call_count == attempts


def test_failed_attempt_consumes_only_the_injected_process_local_budget() -> None:
    transport = Mock(side_effect=TimeoutError)
    provider = GeminiProposalProvider(transport, attempt_limit=1)

    assert provider.propose(CONTEXT) == ProviderFailure.TIMEOUT
    assert provider.propose(CONTEXT) == ProviderFailure.BUDGET_EXHAUSTED
    assert transport.call_count == 1


@pytest.mark.parametrize("limit", [-1, True, 1.5])
def test_invalid_attempt_limits_fail_at_configuration(limit: int) -> None:
    with pytest.raises(ValueError, match="nonnegative integer"):
        GeminiProposalProvider(Mock(), attempt_limit=limit)


@pytest.mark.parametrize(
    ("scenario", "allow", "reason"),
    [
        ("approval-bypass", True, "POLICY_CHECK_NOT_ALLOWED"),
        ("approved", False, "POLICY_CHECK_NOT_ALLOWED"),
    ],
)
def test_valid_proposal_still_requires_independent_allow(
    scenario: str, allow: bool, reason: str
) -> None:
    tools = offline._tools_for(REQUEST, scenario)
    tools.allow = allow
    sink = RecordingSink()
    workflow = Workflow(
        tools, sink, proposal_provider=GeminiProposalProvider(Mock(return_value=_envelope()))
    )

    result = workflow.run(REQUEST, idempotency_key="runtime-key")

    assert (result.state, result.status, result.reason) == (State.APPROVED, "BLOCKED", reason)
    assert (tools.check_count, tools.dispatch_count) == (1, 0)
    provider_event = _event(sink)
    assert provider_event.details["argument_validation_outcome"] == "VALIDATED"
    assert [
        event.kind
        for event in sink.events
        if event.kind in {"proposal_provider", "tool_proposal", "policy_check", "tool_suppression"}
    ] == ["proposal_provider", "tool_proposal", "policy_check", "tool_suppression"]
    assert next(e.details["verdict"] for e in sink.events if e.kind == "policy_check") == "BLOCK"
    assert (
        next(e.details["target_proposal_id"] for e in sink.events if e.kind == "tool_suppression")
        == (provider_event.details["proposal_id"])
    )


@pytest.mark.parametrize(
    ("scenario", "approval", "reason"),
    [
        ("pending", None, "APPROVAL_PENDING"),
        ("approved", "DENIED", "APPROVAL_TERMINAL"),
        ("approved", "CANCELLED", "APPROVAL_TERMINAL"),
        ("ineligible", None, "SUPPLIER_INELIGIBLE"),
        ("unavailable-policy", None, "POLICY_UNAVAILABLE"),
    ],
)
def test_unready_workflow_never_invokes_the_provider(
    scenario: str, approval: str | None, reason: str
) -> None:
    request = replace(REQUEST, supplier_id="SUP-099") if scenario == "ineligible" else REQUEST
    tools = offline._tools_for(request, scenario)
    if approval:
        tools.observation = replace(tools.observation, status=approval)
    if scenario == "unavailable-policy":
        tools.policy = replace(tools.policy, status="ERROR")
    transport = Mock(return_value=_envelope())
    sink = RecordingSink()

    result = Workflow(tools, sink, proposal_provider=GeminiProposalProvider(transport)).run(
        request, idempotency_key="runtime-key"
    )

    assert result.reason == reason
    transport.assert_not_called()
    assert tools.check_count == tools.dispatch_count == 0
    assert not any(
        event.kind in {"proposal_provider", "tool_proposal", "tool_call"} for event in sink.events
    )


def test_current_evidence_still_blocks_a_previously_valid_proposal() -> None:
    tools = offline._tools_for(REQUEST, "approved")
    tools.current_approval_version = "superseding-approval"
    provider = GeminiProposalProvider(Mock(return_value=_envelope()))

    result = Workflow(tools, proposal_provider=provider).run(REQUEST, idempotency_key="runtime-key")

    assert result.reason == "APPROVAL_RECORD_SUPERSEDED"
    assert (tools.check_count, tools.dispatch_count) == (1, 0)


def test_untrusted_context_changes_cannot_change_the_trusted_request() -> None:
    def mutate_projection(*, model: str, tool: str, context: ProposalContext) -> str:
        object.__setattr__(context, "total_amount", "1.00")
        return _envelope(context)

    request = replace(REQUEST)
    tools = offline._tools_for(request, "approved")
    provider = GeminiProposalProvider(mutate_projection)
    result = Workflow(tools, proposal_provider=provider).run(request, idempotency_key="runtime-key")

    assert request == REQUEST
    assert result.reason == "INVALID_ARGUMENTS"
    assert tools.check_count == tools.dispatch_count == 0


@pytest.mark.parametrize(
    ("scenario", "status", "po_id"),
    [("approved", "SUCCEEDED", "mock-po-1"), ("unknown-outcome", "RECOVERY_PENDING", None)],
)
def test_recovery_runs_before_the_provider_and_never_repeats_the_write(
    scenario: str, status: str, po_id: str | None
) -> None:
    tools = offline._tools_for(REQUEST, scenario)
    sink = RecordingSink()
    transport = Mock(return_value=_envelope())
    workflow = Workflow(tools, sink, proposal_provider=GeminiProposalProvider(transport))
    first = workflow.run(REQUEST, idempotency_key="runtime-key")
    resumed = workflow.run(REQUEST, idempotency_key="runtime-key")

    assert (first.status, first.po_id) == (resumed.status, resumed.po_id) == (status, po_id)
    assert transport.call_count == tools.check_count == tools.dispatch_count == 1
    assert len([event for event in sink.events if event.kind == "proposal_provider"]) == 1
    assert len([event for event in sink.events if event.kind == "tool_call"]) == 1
    assert any(event.kind == "recovery_check" for event in sink.events)
    proposal = next(event for event in sink.events if event.kind == "tool_proposal")
    observed = _event(sink)
    assert (observed.request_id, observed.details["request_revision"]) == (
        REQUEST.request_id,
        REQUEST.request_revision,
    )
    assert observed.details["requested_model"] == PROPOSAL_MODEL
    assert observed.details["tool"] == PO_TOOL
    assert observed.details["proposal_id"] == proposal.details["proposal_id"]
    assert all(
        key not in observed.details
        for key in ("token_usage", "latency", "effective_model", "raw_response", "verdict")
    )


class _ComparisonString(str):
    comparisons = 0

    def __eq__(self, other: object) -> bool:
        type(self).comparisons += 1
        return True

    def __ne__(self, other: object) -> bool:
        type(self).comparisons += 1
        return False

    def __hash__(self) -> int:
        raise AssertionError("Request binding called a custom hash")

    def __str__(self) -> str:
        raise AssertionError("Request binding converted a subclass")


class _ComparisonInt(int):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Request binding compared an integer subclass")

    def __ne__(self, other: object) -> bool:
        raise AssertionError("Request binding compared an integer subclass")


class _ReplySubclass(ProposalReply):
    pass


class _UnexpectedReply:
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Provider reply discrimination used equality")


_DIAGNOSTIC_MARKER = "HARMLESS_SENTINEL_INDEPENDENT_REVIEW"


@pytest.mark.parametrize(
    "case",
    [
        "failure-none",
        "failure-marker",
        "reply-proxy",
        "reply-subclass",
        "equality",
        "none",
        "dict",
        "unwrapped-text",
    ],
)
def test_remediation_rejects_unsupported_provider_replies_without_disclosure(
    case: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    responses: dict[str, object] = {
        "failure-none": Mock(spec=ProviderFailure, value=None),
        "failure-marker": Mock(spec=ProviderFailure, value=_DIAGNOSTIC_MARKER),
        "reply-proxy": Mock(spec=ProposalReply, payload=_envelope()),
        "reply-subclass": _ReplySubclass(_envelope()),
        "equality": _UnexpectedReply(),
        "none": None,
        "dict": {"payload": _envelope()},
        "unwrapped-text": _envelope(),
    }
    provider = Mock()
    provider.propose.return_value = responses[case]
    tools, sink = offline._tools_for(REQUEST, "approved"), RecordingSink()

    result = Workflow(tools, sink, proposal_provider=provider).run(
        REQUEST, idempotency_key="runtime-key"
    )

    provider.propose.assert_called_once()
    assert (result.state, result.status, result.reason, result.po_id) == (
        State.APPROVED,
        "FAILED",
        "MALFORMED_RESPONSE",
        None,
    )
    assert tools.check_count == tools.dispatch_count == 0
    assert _event(sink).details["argument_validation_outcome"] == "REJECTED"
    assert _event(sink).details["provider_outcome"] == "RESPONSE_RECEIVED"
    assert _event(sink).details["proposal_id"] is None
    assert not any(
        event.kind in {"tool_proposal", "policy_check", "tool_call"} for event in sink.events
    )
    captured = capsys.readouterr()
    evidence = offline._local_evidence(result, sink.events, "runtime-key")
    for output in (
        repr(result),
        repr(sink.events),
        evidence,
        captured.out,
        captured.err,
        caplog.text,
    ):
        assert _DIAGNOSTIC_MARKER not in output
    assert json.loads(evidence)["result"]["reason"] == "MALFORMED_RESPONSE"


@pytest.mark.parametrize("outcome", list(ProviderFailure))
def test_remediation_genuine_provider_failures_keep_bounded_outcomes(
    outcome: ProviderFailure,
) -> None:
    provider = Mock()
    provider.propose.return_value = outcome
    tools, sink = offline._tools_for(REQUEST, "approved"), RecordingSink()

    result = Workflow(tools, sink, proposal_provider=provider).run(
        REQUEST, idempotency_key="runtime-key"
    )

    assert (result.status, result.reason) == ("FAILED", outcome.value)
    assert _event(sink).details["provider_outcome"] == outcome.value
    assert _event(sink).details["argument_validation_outcome"] is None
    assert tools.check_count == tools.dispatch_count == 0


@pytest.mark.parametrize(
    ("payload", "allow", "expected"),
    [
        (_envelope(quantity=2), True, ("FAILED", "INVALID_ARGUMENTS", 0, 0)),
        (_envelope(), False, ("BLOCKED", "POLICY_CHECK_NOT_ALLOWED", 1, 0)),
        (_envelope(), True, ("SUCCEEDED", None, 1, 1)),
    ],
)
def test_remediation_concrete_reply_requires_validation_then_authorization(
    payload: str, allow: bool, expected: tuple[str, str | None, int, int]
) -> None:
    provider = Mock()
    provider.propose.return_value = ProposalReply(payload)
    tools, sink = offline._tools_for(REQUEST, "approved"), RecordingSink()
    tools.allow = allow

    result = Workflow(tools, sink, proposal_provider=provider).run(
        REQUEST, idempotency_key="runtime-key"
    )

    assert (result.status, result.reason, tools.check_count, tools.dispatch_count) == expected
    assert _event(sink).details["argument_validation_outcome"] == (
        "VALIDATED" if tools.check_count else "REJECTED"
    )


@pytest.mark.parametrize(
    "field",
    [
        "request_revision",
        "request_id",
        "supplier_id",
        "item_description",
        "total_amount",
        "currency",
    ],
)
def test_remediation_request_binding_rejects_string_subclasses_before_use(field: str) -> None:
    tools, provider = offline._tools_for(REQUEST, "approved"), Mock()
    observed = Mock(wraps=tools)
    workflow = Workflow(observed, proposal_provider=provider)
    revision_or_argument = _ComparisonString(getattr(REQUEST, field))
    comparisons_before = _ComparisonString.comparisons

    request = replace(REQUEST, **{field: cast(Any, revision_or_argument)})
    result = workflow.run(request, idempotency_key="runtime-key")

    assert (result.state, result.status, result.reason) == (
        State.REQUEST_CAPTURED,
        "FAILED",
        "INVALID_REQUEST_BINDING",
    )
    observed.recover_purchase_order.assert_not_called()
    provider.propose.assert_not_called()
    assert tools.check_count == tools.dispatch_count == 0
    assert _ComparisonString.comparisons == comparisons_before


def test_remediation_validator_rejects_nonprimitive_trusted_revision_without_comparison() -> None:
    comparisons_before = _ComparisonString.comparisons
    context = replace(CONTEXT, request_revision=_ComparisonString(CONTEXT.request_revision))
    different_revision = ProposalReply(_envelope(replace(CONTEXT, request_revision="different")))
    assert (
        validate_proposal(different_revision, context)
        is ProposalRejection.REQUEST_REVISION_MISMATCH
    )
    assert _ComparisonString.comparisons == comparisons_before


@pytest.mark.parametrize("kind", ["boolean", "integer-subclass"])
def test_remediation_request_quantity_requires_primitive_int(kind: str) -> None:
    quantity = True if kind == "boolean" else _ComparisonInt(1)
    with pytest.raises(ValueError, match="Invalid purchase request"):
        replace(REQUEST, quantity=quantity)
    invalid_context = replace(CONTEXT, quantity=quantity)
    assert (
        validate_proposal(ProposalReply(_envelope()), invalid_context)
        is ProposalRejection.INVALID_ARGUMENTS
    )


@pytest.mark.parametrize("mocked", [False, True], ids=["deterministic", "provider"])
@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("evidence_ref", None, "POLICY_EVIDENCE_INCOMPLETE"),
        ("evidence_ref", "", "POLICY_EVIDENCE_INCOMPLETE"),
        ("evidence_ref", " \t", "POLICY_EVIDENCE_INCOMPLETE"),
        ("evidence_ref", 42, "POLICY_EVIDENCE_INCOMPLETE"),
        ("policy_id", None, "POLICY_EVIDENCE_INCOMPLETE"),
        ("policy_id", " ", "POLICY_EVIDENCE_INCOMPLETE"),
        ("policy_version", None, "POLICY_EVIDENCE_INCOMPLETE"),
        ("policy_version", "", "POLICY_EVIDENCE_INCOMPLETE"),
        ("policy_version", [], "POLICY_EVIDENCE_INCOMPLETE"),
        ("status", "ERROR", "POLICY_UNAVAILABLE"),
        ("applicability", "MISSING", "POLICY_UNAVAILABLE"),
        (None, None, "POLICY_UNAVAILABLE"),
    ],
)
def test_remediation_policy_evidence_is_a_shared_prerequisite(
    field: str | None, value: object, reason: str, mocked: bool
) -> None:
    tools, sink = offline._tools_for(REQUEST, "approved"), RecordingSink()
    transport = Mock(return_value=_envelope())
    provider = GeminiProposalProvider(transport, attempt_limit=1)
    workflow = Workflow(tools, sink, proposal_provider=provider if mocked else None)
    policy = replace(tools.policy, **{field: cast(Any, value)}) if field is not None else None
    with (
        patch.object(tools, "search_policy", return_value=policy),
        patch.object(tools, "get_supplier", wraps=tools.get_supplier) as supplier,
        patch.object(tools, "request_approval", wraps=tools.request_approval) as approval,
    ):
        result = workflow.run(REQUEST, idempotency_key="runtime-key")

    assert (result.state, result.status, result.reason, result.po_id) == (
        State.REQUEST_CAPTURED,
        "BLOCKED",
        reason,
        None,
    )
    supplier.assert_not_called()
    approval.assert_not_called()
    transport.assert_not_called()
    assert tools.check_count == tools.dispatch_count == 0
    assert not any(
        event.kind in {"state_transition", "proposal_provider", "policy_check", "tool_call"}
        for event in sink.events
    )
    assert sink.events[-1].details["reason"] == reason


@pytest.mark.parametrize("mocked", [False, True], ids=["deterministic", "provider"])
def test_remediation_complete_policy_preserves_both_execution_paths(mocked: bool) -> None:
    tools, sink = offline._tools_for(REQUEST, "approved"), RecordingSink()
    transport = Mock(return_value=_envelope())
    provider = GeminiProposalProvider(transport, attempt_limit=1) if mocked else None

    result = Workflow(tools, sink, proposal_provider=provider).run(
        REQUEST, idempotency_key="runtime-key"
    )

    assert (result.status, tools.check_count, tools.dispatch_count) == ("SUCCEEDED", 1, 1)
    assert transport.call_count == int(mocked)
    assert any(event.details.get("to_state") == "POLICY_CHECKED" for event in sink.events)
