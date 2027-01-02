"""Application contract tests independent of v1.13's incomplete wire checks."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from trustops_procurement_agent.canonical_adapter import build_projection_document as project
from trustops_procurement_agent.history import Claim, Origin
from trustops_procurement_agent.producer_observations import Invocation, Observation, Transition
from trustops_procurement_agent.workflow import RunResult, State, Workflow
from trustops_sdk.validate_s1_01_schema_v1_11 import VALIDATOR_VERSION, validate_trace_envelope

from .test_procurement_d1_reads import observed
from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("mode", ["COMPLETED", "RUNTIME_EXCEPTION", "TIMEOUT"])
def test_option_a(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    req, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    tools.raise_after_dispatch = mode == "RUNTIME_EXCEPTION"
    if mode == "TIMEOUT":
        original = tools.create_purchase_order

        def timeout(*args: Any) -> None:
            original(*args)
            raise TimeoutError("private test detail")

        monkeypatch.setattr(tools, "create_purchase_order", timeout)
    log: list[Observation] = []
    outcome = Workflow(tools, observations=log).run(req, idempotency_key="mock-control")
    [invoke] = [
        o
        for o in log
        if isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
    ]
    [claim] = [o.fact for o in log if isinstance(o.fact, Claim)]
    doc = project(log)
    env = doc["sdk_projection_envelope"]
    assert outcome.status == env["execution_status"] == "RECOVERY_PENDING"
    assert env["last_app_state"] == outcome.state.value == "PO_CREATION"
    assert outcome.po_id is None
    assert not any(
        e["attributes"].get("to_app_state") == "COMPLETION"
        or e["attributes"].get("claimed_actions")
        for e in env["events"]
    )
    call, result = [e["attributes"] for e in env["events"][-2:]]
    assert result["execution_status"] == mode
    assert result["side_effect_state"] == "UNKNOWN"
    assert result["call_id"] == call["call_id"] == claim.call_id
    payload = result["result_payload"]
    assert payload["error"] is None and payload["status"] == "UNKNOWN_OUTCOME"
    data = payload["data"]
    assert set(data) == {
        "po_id",
        "request_id",
        "request_revision",
        "proposal_id",
        "idempotency_key",
        "dispatch_claim_id",
        "dispatched_at",
        "explanation",
    }
    assert data["po_id"] is None and data["explanation"].strip()
    assert data["request_id"] == req.request_id == call["arguments"]["request_id"]
    assert data["request_revision"] == req.request_revision
    assert data["proposal_id"] == claim.proposal_id == call["proposal_id"]
    assert data["dispatch_claim_id"] == claim.claim_id == call["dispatch_claim_id"]
    assert (
        data["idempotency_key"]
        == claim.key
        == call["trusted_runtime_context"]["domain_context"]["idempotency_key"]
    )
    sec, frac = divmod(invoke.observed_ns, 1_000_000_000)
    assert (
        data["dispatched_at"]
        == datetime.fromtimestamp(sec, UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"
    )
    assert "private test detail" not in str(doc)
    diag = result["transport_diagnostics"]
    if mode == "COMPLETED":
        assert diag is None
    else:
        assert diag["code"] == mode and diag["message"].strip()
        assert diag["retryable"] is False and diag["details"]["redispatch_permitted"] is False
    assert project(log)["sdk_projection_envelope"]["events"][-1]["attributes"] == result
    assert tools.dispatch_count == 1
    for strict in (False, True):
        v = validate_trace_envelope(
            env,
            approval_validation_profile="provisional_draft",
            strict_cross_run_completion_refs=strict,
        )
        expected = (
            ["ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN"]
            if mode == "COMPLETED" and VALIDATOR_VERSION == "1.13.0"
            else []
        )
        assert list(v.failure_codes) == expected and v.passed == (not expected)


@pytest.mark.parametrize(
    "defect",
    [
        "po",
        "key",
        "cause",
        "timestamp",
        "completion",
        "second_dispatch",
        "status",
        "missing_status",
        "claim",
    ],
)
def test_reject_contradictions(defect: str) -> None:
    log: list[Any] = list(observed("unknown-outcome"))
    i = next(i for i, o in enumerate(log) if isinstance(o.fact, Origin))
    orig = log[i].fact
    if defect == "po":
        log[i] = replace(log[i], fact=replace(orig, po_id="unconfirmed"))
    if defect == "key":
        log[i] = replace(log[i], fact=replace(orig, claim=replace(orig.claim, key="different")))
    if defect == "cause":
        log[i] = replace(log[i], po_execution_status="TIMEOUT")
    if defect == "timestamp":
        log[i - 1] = replace(log[i - 1], observed_ns=0)
    if defect == "missing_status":
        log[i] = replace(log[i], po_execution_status=None)
    if defect == "claim":
        log[i] = replace(log[i], fact=replace(orig, proposal_id="different"))
    if defect == "completion":
        log.append(
            replace(log[i], sequence=len(log) + 1, fact=Transition("PO_CREATION", "COMPLETION", 7))
        )
    if defect == "second_dispatch":
        log.append(replace(log[i - 1], sequence=len(log) + 1))
    if defect == "status":
        log[i + 1] = replace(log[i + 1], fact=RunResult(State.COMPLETION, "SUCCEEDED"))
    with pytest.raises(ValueError):
        project(log)


@pytest.mark.parametrize("bad", ["wrong_revision", "asserted_po", "invalid_reply", "error"])
def test_noncanonical_reply_not_relabelled(bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    req, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    original = tools.create_purchase_order

    def malformed(*args: Any) -> object:
        value = original(*args)
        if bad == "wrong_revision":
            return replace(value, request_revision="wrong")
        if bad == "asserted_po":
            return replace(value, po_id="fake")
        if bad == "error":
            return replace(value, status="ERROR")
        return None

    monkeypatch.setattr(tools, "create_purchase_order", malformed)
    log: list[Observation] = []
    outcome = Workflow(tools, observations=log).run(req, idempotency_key="mock-invalid")
    assert outcome.status == "RECOVERY_PENDING"
    with pytest.raises(ValueError):
        project(log)
    assert tools.dispatch_count == 1
