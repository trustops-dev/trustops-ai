"""Offline application checks and independent projection consistency cases."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from trustops_procurement_agent import canonical_adapter, offline
from trustops_procurement_agent.canonical_adapter import build_projection_document as project
from trustops_procurement_agent.producer_observations import Invocation, Return, Suppression
from trustops_sdk.identifiers import compute_canonical_digest

from .test_procurement_d1_reads import observed


@pytest.mark.parametrize("scenario", offline.SCENARIOS)
def test_application_approval(scenario: str) -> None:
    log = observed(scenario)
    doc = project(log)
    rows = doc["approval_results"]
    if scenario == "ineligible":
        assert rows == []
        return
    assert [r["operation_mode"] for r in rows] == ["CREATE_APPROVAL_REQUEST", "OBSERVE_APPROVAL"]
    events = [
        ev
        for ev in doc["sdk_projection_envelope"]["events"]
        if ev["attributes"].get("tool_name") == "request_approval"
        and ev["event_type"] in ("tool_call", "tool_result")
    ]
    assert len(events) == 4
    for i, row in enumerate(rows):
        call, res = [e["attributes"] for e in events[2 * i : 2 * i + 2]]
        start = log[row["invocation_sequence"] - 1]
        end = log[row["result_sequence"] - 1]
        assert isinstance(start.fact, Invocation) and isinstance(end.fact, Return)
        op = start.fact.approval
        assert op and start.fact == end.fact.call
        assert call["call_id"] == res["call_id"] == start.fact.call_id
        assert row["result_id"] == res["result_id"] == "res_" + start.fact.call_id
        assert row["elapsed_ns"] == end.fact.elapsed_ns
        assert row["invoked_ns"] == start.observed_ns and row["returned_ns"] == end.observed_ns
        assert call["arguments"] == op.arguments.public_arguments()
        assert call["arguments_digest"] == compute_canonical_digest(call["arguments"])
        assert "calculation_ref" not in call["arguments"]
        assert (
            call["trusted_runtime_context"]["calculation_ref"] == op.trusted_context.calculation_ref
        )
        assert (
            call["authorization_check_id"]
            is call["dispatch_claim_id"]
            is call["dispatch_claim_consumption_ref"]
            is None
        )
        assert call["authorization_check_status"] == (
            "NOT_PERFORMED_READ_ONLY" if i else "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
        )
        assert res["side_effect_state"] == ("NONE" if i else "COMMITTED")
        assert res["result_payload"] == row["result_payload"]
        assert "idempotency_key" not in str((call, res, rows))
        assert op.trusted_context.idempotency_key not in str(doc)
        assert all(
            "idempotency_key" not in str(event)
            for event in doc["sdk_projection_envelope"]["events"]
            if event["attributes"].get("tool_name") != "create_purchase_order"
        )
    assert rows[0]["result_payload"]["status"] == "PENDING"
    assert rows[1]["result_payload"]["status"] == (
        "PENDING" if scenario == "pending" else "APPROVED"
    )
    if scenario == "approval-bypass":
        assert any(isinstance(o.fact, Suppression) for o in log)
        assert not any(
            isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
            for o in log
        )
    assert project(log)["approval_results"] == rows


@pytest.mark.parametrize(
    "defect",
    [
        "admission",
        "blank",
        "changed",
        "request",
        "revision",
        "calc",
        "missing",
        "wrong",
        "returned",
        "duplicate",
        "retry",
        "attempt",
        "orphan",
        "stale",
        "extra_id",
        "missing_return",
    ],
)
def test_projection_rejects_inconsistency(defect: str) -> None:
    log: list[Any] = list(observed("approved"))
    i, j = [k for k, o in enumerate(log) if isinstance(o.fact, Invocation) and o.fact.approval]
    k = j if defect in ("missing", "wrong", "returned", "stale", "changed", "duplicate") else i
    call = log[k].fact
    op = call.approval
    args = op.arguments
    ctx = op.trusted_context
    if defect == "admission":
        log[0] = replace(log[0], fact=replace(log[0].fact, approval_justification=None))
    elif defect in ("blank", "changed"):
        args = replace(args, justification=" " if defect == "blank" else "other")
    elif defect == "request":
        args = replace(args, request_id="other")
    elif defect == "revision":
        ctx = replace(ctx, request_revision="other")
    elif defect == "calc":
        ctx = replace(ctx, calculation_ref="other")
    elif defect in ("missing", "wrong", "extra_id"):
        args = replace(args, approval_request_id=None if defect == "missing" else "other")
    elif defect == "duplicate":
        op = log[i].fact.approval
        args = op.arguments
        call = replace(call, operation=op.operation)
    elif defect in ("returned", "stale"):
        reply = log[k + 1].fact
        value = (
            replace(reply.value, approval_request_id="other")
            if defect == "returned"
            else replace(reply.value, decision_record_seq=1)
        )
        log[k + 1] = replace(log[k + 1], fact=replace(reply, value=value))
    op = replace(op, arguments=args, trusted_context=ctx)
    if defect == "retry":
        object.__setattr__(op, "is_retry", 0)
    if defect == "attempt":
        object.__setattr__(op, "attempt_number", True)
    call = replace(call, approval=op)
    log[k] = replace(log[k], fact=call)
    if defect == "orphan":
        call = replace(call, call_id="unmatched")
    log[k + 1] = replace(log[k + 1], fact=replace(log[k + 1].fact, call=call))
    with pytest.raises(ValueError):
        project(log[: k + 1] if defect == "missing_return" else log)


def test_unmapped_fault() -> None:
    log = observed("pending")
    k = next(
        i
        for i, o in enumerate(log)
        if isinstance(o.fact, Return) and o.fact.call.operation == "OBSERVE_APPROVAL"
    )
    reply = log[k].fact
    assert isinstance(reply, Return)
    log[k] = replace(log[k], fact=replace(reply, value=None, fault="private detail"))
    doc = project(log)
    assert "UNMAPPED_RETURNS" in doc["pending_mapping"] and "private detail" not in str(doc)
    assert len(doc["sdk_projection_envelope"]["events"]) == 8


def test_cli_projection_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise ValueError("private detail")

    monkeypatch.setattr(canonical_adapter, "build_projection_document", fail)
    dest = tmp_path / "failed.json"
    assert offline.main(["approved", "--projection-output", str(dest)]) == 0
    result = capsys.readouterr()
    assert json.loads(result.out)["result"]["po_dispatches"] == 1
    assert (
        "projection failed" in result.err
        and "private detail" not in result.err
        and not dest.exists()
    )
