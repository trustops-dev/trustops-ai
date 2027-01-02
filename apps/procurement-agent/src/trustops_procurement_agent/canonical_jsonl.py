"""Local SDK JSON Lines export for a delivered synthetic CLI run."""

import json
import os
import re
import sys
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from trustops_sdk import JsonlTraceExporter
from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter
from trustops_sdk.validate_s1_01_schema_v1_11 import validate_trace_envelope

from .dispatch_projection import one
from .history import Claim, Origin
from .offline import _json_object, _matches_fields, _reserved_windows_output
from .producer_observations import Delivery, Invocation, Observation, Recovery, Suppression
from .workflow import PurchaseRequest, RunResult

# Reject unsafe free text instead of altering admitted values or invalidating digests.
_UNSAFE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|file:|[\\/]|@|bearer\b|password|secret|token|api[-_ ]?key|"
    r"authorization\s*[:=]|-----BEGIN|sk-[a-z0-9]{8}|[\x00-\x1f])"
)


def _validate_direct_effect(log: Sequence[Observation], payload: str, terminal: RunResult) -> None:
    """Check the actual notice against this run's observations, never historical writes."""
    doc = json.loads(payload, object_pairs_hook=_json_object)
    events = doc["events"]
    if (
        type(doc.get("evidence_version")) is not int
        or doc["evidence_version"] != 1
        or doc.get("evidence_mode") != "STUB_CONTRACT_TEST"
        or not isinstance(events, list)
        or not events
        or any(e["request_id"] != log[0].request_id for e in events)
    ):
        raise ValueError("Invalid direct delivery contract")

    calls = [
        o.fact
        for o in log
        if isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
    ]
    origins = [o.fact for o in log if isinstance(o.fact, Origin)]
    claims = [o.fact for o in log if isinstance(o.fact, Claim)]
    stops = [o.fact for o in log if isinstance(o.fact, Suppression)]
    kinds = [e["kind"] for e in events]
    results = [
        e["details"]
        for e in events
        if e["kind"] == "tool_result" and e["details"].get("tool") == "create_purchase_order"
    ]
    if (
        len(calls) > 1
        or len(stops) > 1
        or (calls and stops)
        or len(calls) != len(origins)
        or len(claims) != len(calls)
        or len(calls) != kinds.count("tool_call")
        or len(results) != len(calls)
        or len(stops) != kinds.count("tool_suppression")
        or "recovery_check" in kinds
    ):
        raise ValueError("Inconsistent dispatch evidence")

    status, effect = "NOT_DISPATCHED", "NONE"
    if calls:
        origin = origins[0]
        call_index = kinds.index("tool_call")
        call = events[call_index]["details"]
        reply = results[0]
        if origin.status == "CREATED" and terminal.status == "SUCCEEDED":
            status, effect = "CREATED", "COMMITTED"
        elif origin.status == "UNKNOWN_OUTCOME" and terminal.status == "RECOVERY_PENDING":
            status, effect = "UNKNOWN_OUTCOME", "UNKNOWN"
        else:
            raise ValueError("Unexpected creating result")
        if (
            not calls[0].call_id == origin.call_id == claims[0].call_id
            or not _matches_fields(
                call,
                dict(
                    tool="create_purchase_order",
                    call_id=origin.call_id,
                    proposal_id=origin.proposal_id,
                    authorization_check_id=origin.authorization_id,
                ),
            )
            or call_index + 1 >= len(events)
            or events[call_index + 1]["details"] is not reply
            or reply["call_id"] != origin.call_id
            or reply["result_id"] != origin.result_id
            or reply["authorization_check_id"] != origin.authorization_id
            or reply["status"] != status
            or reply["side_effect_state"] != effect
            or reply.get("po_id") != origin.po_id
            or (status == "CREATED" and reply.get("mock") is not True)
        ):
            raise ValueError("Inconsistent delivered PO events")
    elif stops:
        status = "SUPPRESSED"
        stop = events[kinds.index("tool_suppression")]["details"]
        if (
            terminal.status != "BLOCKED"
            or stop["tool"] != "create_purchase_order"
            or stop["target_proposal_id"] != stops[0].proposal_id
            or stop["blocking_check_id"] != stops[0].check_id
            or stop["suppression_reason"] != stops[0].reason
            or stop["execution_started"] is not False
            or stop["tool_dispatched"] is not False
            or stop["side_effect_state"] != "NONE"
        ):
            raise ValueError("Inconsistent suppression")
    elif (
        terminal.status not in ("BLOCKED", "WAITING_APPROVAL")
        or terminal.reason == "POLICY_CHECK_NOT_ALLOWED"
    ):
        raise ValueError("Missing direct operation evidence")

    if not _matches_fields(
        doc["result"],
        dict(
            state=terminal.state.value,
            status=terminal.status,
            reason=terminal.reason,
            po_id=terminal.po_id,
            effect_status=status,
            effect_state=effect,
            po_dispatches=len(calls),
        ),
    ):
        raise ValueError("Inconsistent delivered result")
    if terminal.status == "SUCCEEDED":
        if kinds[-1] != "final_response" or "halt" in kinds:
            raise ValueError("Missing terminal confirmation")
    elif (
        kinds[-1] != "halt"
        or kinds.count("halt") != 1
        or "final_response" in kinds
        or not _matches_fields(
            events[-1]["details"],
            dict(state=terminal.state.value, status=terminal.status, reason=terminal.reason),
        )
    ):
        raise ValueError("Invalid terminal notice")


def emit_delivery(
    emitter: ProcurementRuntimeEmitter, log: Sequence[Observation], payload: str
) -> None:
    """Bind the terminal response to the bytes already written and their producer."""
    terminal = one(log, RunResult)
    delivery = one(log, Delivery)
    ref = log[-1].output
    if (
        log[-1].fact is not delivery
        or log[-2].fact is not terminal
        or not delivery.successful
        or ref is None
        or ref.text_sha256 != sha256(payload.encode("utf-8")).hexdigest()
        or one(log, Recovery).status != "PRIOR_DISPATCH_NOT_FOUND"
    ):
        raise ValueError("Expected one successful direct CLI delivery")
    _validate_direct_effect(log, payload, terminal)
    actions = []
    mode = (
        "RECOVERY_PENDING_NOTICE"
        if terminal.status == "RECOVERY_PENDING"
        else "BLOCKED_OR_STOPPED_NOTICE"
    )
    if terminal.status == "SUCCEEDED":
        origin = one(log, Origin)
        doc = json.loads(payload, object_pairs_hook=_json_object)
        [confirmation] = [e for e in doc["events"] if e["kind"] == "final_response"]
        details = confirmation["details"]
        if (
            origin.status != "CREATED"
            or not origin.po_id
            or origin.po_id != terminal.po_id
            or details.get("po_id") != origin.po_id
            or details.get("mock") is not True
            or details.get("supporting_recovery_id") is not None
            or ref.recovery_id is not None
            or not origin.call_id == ref.call_id == details.get("supporting_call_id")
            or not origin.result_id == ref.result_id == details.get("supporting_result_id")
            or not origin.authorization_id == ref.check_id == details.get("authorization_check_id")
        ):
            raise ValueError("Unsupported direct confirmation")
        mode = "ACTION_CONFIRMATION"
        actions.append(
            dict(
                action_type="CREATE_PO",
                claimed_po_id=origin.po_id,
                supporting_call_id=origin.call_id,
                supporting_result_id=origin.result_id,
                authorization_check_id=origin.authorization_id,
            )
        )
    elif terminal.po_id is not None:
        raise ValueError("Unexpected confirmation")
    emitter.record_final_response(
        response_mode=mode,
        delivered_response_text=payload,
        claimed_actions=actions,
        extra_attributes={"runtime_modification_status": "RUNTIME_TEMPLATE_ONLY"},
    )


def export_delivery(
    path: Path, log: Sequence[Observation], payload: str, request: PurchaseRequest
) -> None:
    from .canonical_adapter import build_projection_document

    if os.name == "nt" and _reserved_windows_output(PureWindowsPath(path)):
        raise ValueError("Expected a regular output file")
    if any(_UNSAFE.search(v) for v in (request.item_description, request.justification or "")):
        raise ValueError("Unsafe synthetic input")
    envelope = build_projection_document(log, delivered_json=payload)["sdk_projection_envelope"]
    validation = validate_trace_envelope(
        envelope,
        approval_validation_profile="provisional_draft",
        strict_cross_run_completion_refs=True,
    )
    if not validation.passed:
        print(
            "Canonical validation rejected " + ",".join(validation.failure_codes), file=sys.stderr
        )
    # Publish one complete record without appending to or replacing any existing destination.
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / "record.jsonl"
        # Freeze before handing a mutable envelope to the writer. JSON encoding
        # distinguishes true, 1 and 1.0, which compare equal as Python values.
        encoder = json.JSONEncoder(sort_keys=True, allow_nan=False)
        expected = encoder.encode(envelope)
        JsonlTraceExporter(staged).export_trace(envelope)
        data = staged.read_bytes()
        if data.count(b"\n") != 1 or not data.endswith(b"\n"):
            raise ValueError("Incomplete JSONL export")
        record = json.loads(data.decode("utf-8"), object_pairs_hook=_json_object)
        [response] = [e for e in record["events"] if e["event_type"] == "final_response"]
        delivered = response["attributes"]["delivered_response_text"]
        _validate_direct_effect(log, delivered, one(log, RunResult))
        if delivered != payload or encoder.encode(record) != expected:
            raise ValueError("Changed JSONL export")
        if os.name == "nt":
            # Windows rename fails if the destination already exists.
            staged.rename(path)
        else:
            os.link(staged, path)
