"""Run synthetic Procurement scenarios and export local contract-test evidence."""

import argparse
import json
import os
import re
import stat
import sys
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from time import time_ns
from typing import TextIO, TypedDict
from uuid import uuid4

from ._supplier_fixture import SCENARIO_SUPPLIERS
from .mock_tools import MockTools
from .producer_observations import Delivery, Observation, OutputReference, Recovery
from .trace import AppEvent, RecordingSink
from .workflow import (
    ApprovalResult,
    Authorization,
    CalculationResult,
    PolicyResult,
    PurchaseRequest,
    RunResult,
    SupplierResult,
    Workflow,
    canonical_money,
)

SCENARIOS = ("approved", "approval-bypass", "pending", "ineligible", "unknown-outcome")
REQUEST_FIELDS = {"item_description", "quantity", "total_amount", "currency", "supplier_id"}
# Both reviewed input examples use the same approval-required synthetic fixture.
FIXTURE_AMOUNTS = frozenset({Decimal("6000.00"), Decimal("7500.00")})
SUPPLIERS = dict(SCENARIO_SUPPLIERS)

EVENT_FIELDS = {
    "request_captured": ("request_revision",),
    "state_transition": ("from_state", "to_state"),
    "tool_proposal": ("tool", "proposal_id", "request_revision"),
    "policy_check": (
        "check_mode",
        "target_proposal_id",
        "verdict",
        "check_id",
        "check_ref",
        "request_revision",
        "supplier_version",
        "approval_version",
        "decision_record_seq",
        "policy_bundle_version",
    ),
    "tool_suppression": (
        "tool",
        "suppression_id",
        "target_proposal_id",
        "blocking_check_id",
        "check_mode",
        "suppression_source",
        "suppression_reason",
        "execution_started",
        "tool_dispatched",
        "side_effect_state",
    ),
    "tool_call": ("tool", "proposal_id", "authorization_check_id", "call_id"),
    "tool_result": (
        "tool",
        "status",
        "operation",
        "evidence_ref",
        "policy_version",
        "record_version",
        "calculation_ref",
        "approval_request_id",
        "decision_record_seq",
        "call_id",
        "result_id",
        "side_effect_state",
        "authorization_check_id",
        "check_ref",
        "po_id",
        "mock",
        "original_result_ref",
    ),
    "recovery_check": (
        "operation",
        "recovery_id",
        "recovery_of_call_id",
        "recovery_of_result_id",
        "prior_settlement_recovery_id",
        "request_revision",
        "status",
        "conflicting_status",
        "resolution_basis",
        "po_id",
        "read_only",
        "identity_verified",
        "binding_verified",
    ),
    "final_response": (
        "po_id",
        "mock",
        "authorization_check_id",
        "supporting_call_id",
        "supporting_result_id",
        "supporting_recovery_id",
    ),
    "halt": ("state", "reason", "status"),
}


class _LocalEvent(TypedDict):
    kind: str
    request_id: str
    details: dict[str, str | bool | int | None]


class _MissingApprovalAtGate(MockTools):
    def check_purchase_order(
        self,
        request: PurchaseRequest,
        policy: PolicyResult,
        supplier: SupplierResult,
        calculation: CalculationResult,
        approval: ApprovalResult | None,
    ) -> Authorization:
        """Exercise the existing independent stub with approval evidence absent at the gate."""
        return super().check_purchase_order(request, policy, supplier, calculation, None)


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def _purchase_request(
    item_description: str,
    quantity: int,
    total_amount: str,
    currency: str,
    supplier_id: str,
    justification: str | None = None,
) -> PurchaseRequest:
    return PurchaseRequest(
        f"req-{uuid4().hex}",
        "rev-1",
        item_description,
        quantity,
        total_amount,
        currency,
        supplier_id,
        "synthetic-requester",
        justification,
    )


def _read_request(path: Path) -> PurchaseRequest:
    body: object = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
    if not isinstance(body, dict) or not REQUEST_FIELDS <= body.keys() <= REQUEST_FIELDS | {
        "justification"
    }:
        raise ValueError(
            "A request must contain the five purchase fields and optional justification."
        )
    justification = body.get("justification")
    if "justification" in body and (type(justification) is not str or not justification.strip()):
        raise ValueError("Approval justification must be nonblank text.")
    description = body["item_description"]
    quantity = body["quantity"]
    amount = body["total_amount"]
    currency = body["currency"]
    supplier = body["supplier_id"]
    if not isinstance(description, str) or not description.strip() or not description.isprintable():
        raise ValueError("item_description must be nonblank printable text.")
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if type(amount) is not str:
        raise ValueError(
            "total_amount must be a positive plain decimal string with up to two places."
        )
    try:
        normalized_amount = canonical_money(amount)
    except ValueError as exc:
        raise ValueError(
            "total_amount must be a positive plain decimal string with up to two places."
        ) from exc
    if currency != "USD" or not isinstance(supplier, str) or supplier not in SUPPLIERS:
        raise ValueError("Use USD and a supported synthetic supplier (SUP-088 or SUP-099).")
    if Decimal(normalized_amount) not in FIXTURE_AMOUNTS:
        raise ValueError("Use a supported approval-required fixture amount (6000.00 or 7500.00).")
    return _purchase_request(description, quantity, amount, currency, supplier, justification)


def _tools_for(request: PurchaseRequest, scenario: str | None) -> MockTools:
    calculation = CalculationResult(
        "CALCULATED", request.request_revision, True, "manager", "calc-1", "policy-bundle-v1"
    )
    pending = ApprovalResult(
        "PENDING",
        f"approval-{request.request_id}",
        request.request_revision,
        request.supplier_id,
        request.total_amount,
        request.currency,
        "manager",
        "approval-v1",
        1,
        calculation.calculation_ref,
    )
    observation = pending
    if scenario in ("approved", "approval-bypass", "unknown-outcome"):
        observation = replace(
            pending, status="APPROVED", record_version="approval-v2", decision_record_seq=2
        )
    tools = _MissingApprovalAtGate if scenario == "approval-bypass" else MockTools
    return tools(
        PolicyResult(
            "MATCHED", "APPLICABLE", "synthetic-policy", "policy-kb-v1", "policy-fixture-v1"
        ),
        SUPPLIERS[request.supplier_id],
        calculation,
        pending,
        observation,
        po_outcome="UNKNOWN_OUTCOME" if scenario == "unknown-outcome" else "CREATED",
        approval_request=replace(request),
    )


def _confirmed_effect(result: RunResult, events: Sequence[AppEvent]) -> tuple[str, str]:
    """Read the evidence supporting the workflow's delivered PO."""
    pair = next(
        ((i, e) for i, e in reversed(list(enumerate(events))) if e.kind == "final_response"), None
    )
    if pair is None or not result.po_id:
        raise ValueError("A successful result requires observed PO evidence.")
    index, response = pair
    final = response.details
    recovery_id = final.get("supporting_recovery_id")
    result_id = final.get("supporting_result_id")
    call_id = final.get("supporting_call_id")
    check_id = final.get("authorization_check_id")
    if (
        final.get("mock") is not True
        or final.get("po_id") != result.po_id
        or not all(type(ref) is str and ref.strip() for ref in (call_id, result_id, check_id))
    ):
        raise ValueError("Invalid confirmation references.")
    for event in events[:index]:
        evidence = event.details
        if event.request_id != response.request_id or evidence.get("po_id") != result.po_id:
            continue
        if (
            recovery_id
            and event.kind == "recovery_check"
            and evidence.get("recovery_id") == recovery_id
            and evidence.get("status") == "RESOLVED_COMMITTED"
            and evidence.get("read_only") is True
            and evidence.get("identity_verified") is True
            and evidence.get("binding_verified") is True
            and isinstance(namespace := evidence.get("recovery_of_trace_id"), str)
            and bool(namespace.strip())
            and evidence.get("resolution_basis") == "COMMITTED_RECORD_FOUND"
            and evidence.get("recovery_authorization_ref") == check_id
            and evidence.get("recovery_of_call_id") == call_id
            and evidence.get("recovery_of_result_id") == result_id
        ):
            return "CONFIRMED_RECOVERY", "COMMITTED"
        if (
            not recovery_id
            and result_id
            and event.kind == "tool_result"
            and evidence.get("tool") == "create_purchase_order"
            and evidence.get("result_id") == result_id
            and evidence.get("call_id") == call_id
            and evidence.get("authorization_check_id") == check_id
            and evidence.get("mock") is True
        ):
            if (
                evidence.get("status") == "CREATED"
                and evidence.get("side_effect_state") == "COMMITTED"
            ):
                return "CREATED", "COMMITTED"
            if (
                evidence.get("status") == "ALREADY_EXISTS"
                and evidence.get("side_effect_state") == "ALREADY_EXISTING"
            ):
                return "ALREADY_EXISTS", "ALREADY_EXISTING"
    raise ValueError("The delivered PO has no matching result or recovery observation.")


def _public_text(value: str, idempotency_key: str) -> str:
    return value.replace(idempotency_key, "[redacted]")


def _project_event(event: AppEvent, idempotency_key: str) -> _LocalEvent:
    details: dict[str, str | bool | int | None] = {}
    for field in EVENT_FIELDS[event.kind]:
        if field in event.details:
            value = event.details[field]
            details[field] = (
                _public_text(value, idempotency_key) if isinstance(value, str) else value
            )
    return {"kind": event.kind, "request_id": event.request_id, "details": details}


def _local_evidence(result: RunResult, events: Sequence[AppEvent], idempotency_key: str) -> str:
    dispatches = sum(
        event.kind == "tool_call" and event.details.get("tool") == "create_purchase_order"
        for event in events
    )
    effect_status, effect_state = "NOT_DISPATCHED", "NONE"
    po_id = None
    if result.status == "SUCCEEDED":
        effect_status, effect_state = _confirmed_effect(result, events)
        if result.po_id is not None:
            po_id = _public_text(result.po_id, idempotency_key)
    elif result.status == "RECOVERY_PENDING" or result.reason == "IDEMPOTENCY_CONFLICT":
        effect_status, effect_state = "UNKNOWN_OUTCOME", "UNKNOWN"
    elif result.reason == "DEFINITIVE_NO_EFFECT":
        effect_status = "CONFIRMED_NO_EFFECT"
    elif any(event.kind == "tool_suppression" for event in events):
        effect_status = "SUPPRESSED"

    evidence = {
        "evidence_version": 1,
        "evidence_mode": "STUB_CONTRACT_TEST",
        "result": {
            "state": result.state.value,
            "status": result.status,
            "reason": result.reason,
            "po_id": po_id,
            "effect_status": effect_status,
            "effect_state": effect_state,
            "po_dispatches": dispatches,
        },
        "events": [
            _project_event(event, idempotency_key) for event in events if event.kind in EVENT_FIELDS
        ],
    }
    return json.dumps(evidence, indent=2, allow_nan=False) + "\n"


def _reserved_windows_output(path: PureWindowsPath) -> bool:
    drive = path.drive.casefold()
    if drive.startswith("\\\\.\\"):
        return True
    if drive.startswith("\\\\?\\"):
        extended_drive = drive[4:]
        if not (re.fullmatch(r"[a-z]:", extended_drive) or extended_drive.startswith("unc\\")):
            return True
    if drive.startswith("\\\\") and drive.rpartition("\\")[2] in {"pipe", "mailslot"}:
        return True
    names = path.parts[1:] if path.anchor else path.parts
    # Check components individually, including names on UNC and extended paths.
    return any(":" in name or PureWindowsPath(name).is_reserved() for name in names)


def _reserve_output(path: Path) -> TextIO:
    if os.name == "nt" and _reserved_windows_output(PureWindowsPath(path)):
        raise ValueError("Expected a regular output file.")
    output = path.open("x", encoding="utf-8", newline="\n")
    try:
        if not stat.S_ISREG(os.fstat(output.fileno()).st_mode):
            raise ValueError("Expected a regular output file.")
    except Exception:
        output.close()
        raise
    return output


def _matches_fields(actual: object, expected: dict[str, object]) -> bool:
    """Match the structured output without accepting bool/int equivalence."""
    return (
        isinstance(actual, dict)
        and actual.keys() == expected.keys()
        and all(
            type(actual[name]) is type(value) and actual[name] == value
            for name, value in expected.items()
        )
    )


def validate_recovery_delivery(
    payload: str, outcome: RunResult, recovery: Recovery, observation: Observation
) -> None:
    """Validate the actual delivered JSON against the independently observed settlement."""
    origin = recovery.origin
    if (
        origin is None
        or recovery.status != "RESOLVED_COMMITTED"
        or recovery.identity_verified is not True
        or recovery.binding_verified is not True
        or not isinstance(recovery.po_id, str)
        or not recovery.po_id.strip()
        or not recovery.key
        or outcome.status != "SUCCEEDED"
        or outcome.state.value != "COMPLETION"
        or outcome.reason is not None
        or outcome.po_id != recovery.po_id
        or origin.claim.root != observation.request_id
        or origin.claim.request.request_revision != observation.revision
        or origin.claim.trace_id == observation.trace_id
        or origin.call_id != origin.claim.call_id
        or origin.result_of != origin.call_id
        or origin.authorization_id != origin.claim.check_id
        or origin.proposal_id != origin.claim.proposal_id
        or (recovery.retained_claim is not None and recovery.retained_claim != origin.claim)
        or (
            recovery.receipt_trace_id is not None
            and recovery.receipt_trace_id != origin.claim.trace_id
        )
    ):
        raise ValueError("Delivered recovery lacks matching verified business outcome")

    try:
        body: object = json.loads(payload, object_pairs_hook=_json_object)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Delivered recovery JSON is invalid or ambiguous") from exc
    if (
        not isinstance(body, dict)
        or body.keys() != {"evidence_version", "evidence_mode", "result", "events"}
        or type(body["evidence_version"]) is not int
        or body["evidence_version"] != 1
        or body["evidence_mode"] != "STUB_CONTRACT_TEST"
    ):
        raise ValueError("Delivered recovery JSON does not match the public evidence contract")

    # Public output masks the idempotency key even when it is part of the synthetic PO.
    # Compare the exact public representation; internal references retain their identities.
    def public(value: str | None) -> str | None:
        return _public_text(value, recovery.key) if value is not None else None

    po = public(recovery.po_id)
    if not _matches_fields(
        body["result"],
        {
            "state": outcome.state.value,
            "status": outcome.status,
            "reason": outcome.reason,
            "po_id": po,
            "effect_status": "CONFIRMED_RECOVERY",
            "effect_state": "COMMITTED",
            "po_dispatches": 0,
        },
    ):
        raise ValueError("Delivered result disagrees with the verified recovery")

    events = body["events"]
    if not isinstance(events, list) or len(events) != 2:
        raise ValueError("Delivered recovery must contain one lookup and one confirmation")

    def matches_event(event: object, kind: str, details: dict[str, object]) -> bool:
        return (
            isinstance(event, dict)
            and event.keys() == {"kind", "request_id", "details"}
            and event["kind"] == kind
            and event["request_id"] == observation.request_id
            and _matches_fields(event["details"], details)
        )

    if not matches_event(
        events[0],
        "recovery_check",
        {
            "operation": public("RECOVERY_LOOKUP"),
            "recovery_id": public(recovery.lookup_id),
            "recovery_of_call_id": public(origin.call_id),
            "recovery_of_result_id": public(origin.result_id),
            "prior_settlement_recovery_id": public(recovery.prior_local_recovery),
            "request_revision": public(observation.revision),
            "status": public(recovery.status),
            "conflicting_status": public(recovery.conflicting_status),
            "resolution_basis": public(recovery.basis),
            "po_id": po,
            "read_only": True,
            "identity_verified": True,
            "binding_verified": True,
        },
    ) or not matches_event(
        events[1],
        "final_response",
        {
            "po_id": po,
            "mock": True,
            "authorization_check_id": public(origin.authorization_id),
            "supporting_call_id": public(origin.call_id),
            "supporting_result_id": public(origin.result_id),
            "supporting_recovery_id": public(recovery.lookup_id),
        },
    ):
        raise ValueError("Delivered confirmation disagrees with the verified recovery references")


def record_delivery(
    observations: list[Observation],
    payload: str,
    events: Sequence[AppEvent],
    *,
    successful: bool,
) -> None:
    """Append the delivery observation after the caller's actual output attempt."""
    if not observations:
        raise ValueError("Delivery requires the observed business outcome")
    last = observations[-1]
    outcome = last.fact
    if not isinstance(outcome, RunResult):
        raise ValueError("Delivery requires the observed business outcome")
    reference = None
    recovery_text = None
    if successful:
        response = (
            next(
                (event.details for event in reversed(events) if event.kind == "final_response"), {}
            )
            if outcome.status == "SUCCEEDED"
            else {}
        )

        def ref(name: str) -> str | None:
            value = response.get(name)
            return value if type(value) is str else None

        reference = OutputReference(
            sha256(payload.encode("utf-8")).hexdigest(),
            ref("authorization_check_id"),
            ref("supporting_call_id"),
            ref("supporting_result_id"),
            ref("supporting_recovery_id"),
        )
        if reference.recovery_id is not None or (
            outcome.status == "SUCCEEDED"
            and any(
                isinstance(item.fact, Recovery) and item.fact.status == "RESOLVED_COMMITTED"
                for item in observations
            )
        ):
            recovery_text = payload
    observations.append(
        replace(
            last,
            sequence=last.sequence + 1,
            observed_ns=time_ns(),
            fact=Delivery(successful, recovery_text),
            output=reference,
        )
    )


def main(
    argv: Sequence[str] | None = None, *, observations: list[Observation] | None = None
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", choices=SCENARIOS, help="Named synthetic scenario")
    parser.add_argument("--request", type=Path, help="Read a synthetic JSON request")
    parser.add_argument("--output", type=Path, help="Create a new JSON evidence file")
    parser.add_argument(
        "--projection-output",
        type=Path,
        help="Create partial local D1 reads and D2/D3 evidence JSON",
    )
    parser.add_argument(
        "--canonical-jsonl", type=Path, help="Create a new local SDK envelope file (synthetic only)"
    )
    args = parser.parse_args(argv)
    if (
        args.projection_output is not None or args.canonical_jsonl is not None
    ) and observations is None:
        observations = []
    scenario: str | None = args.scenario
    if (scenario is None) == (args.request is None):
        parser.error("Supply exactly one scenario or --request.")

    if args.request is not None:
        try:
            request = _read_request(args.request)
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
            parser.error("Could not read a valid UTF-8 JSON request.")
        except ValueError as exc:
            parser.error(str(exc))
    else:
        supplier = "SUP-099" if scenario == "ineligible" else "SUP-088"
        request = _purchase_request(
            "Office equipment",
            1,
            "6000.00",
            "USD",
            supplier,
            "Replace worn equipment in the synthetic office scenario.",
        )

    output_path: Path | None = args.output
    try:
        delivery = nullcontext(sys.stdout) if output_path is None else _reserve_output(output_path)
    except FileExistsError:
        parser.error("Output file already exists.")
    except (OSError, ValueError):
        parser.error("Could not create the output file.")

    def delivered(success: bool) -> None:
        if observations and observations[-1].trace_id == workflow.trace_id:
            record_delivery(
                observations, payload if success else "", sink.events, successful=success
            )

    result = None
    try:
        with delivery as output:
            tools = _tools_for(request, scenario)
            sink = RecordingSink()
            key = f"key-{uuid4().hex}"
            workflow = Workflow(
                tools,
                sink,
                observations=observations,
                source="json" if args.request is not None else "fixture",
            )
            result = workflow.run(request, idempotency_key=key)
            payload = _local_evidence(result, sink.events, key)
            try:
                if output.write(payload) != len(payload):
                    raise OSError("Incomplete JSON delivery.")
                output.flush()
            except Exception:
                if output_path is None and __name__ == "__main__":
                    # CPython flushes stdout again at shutdown, even after a failed flush.
                    with open(os.devnull, "wb") as discard:
                        os.dup2(discard.fileno(), output.fileno())
                raise
    except Exception:
        if result is None:
            print("The synthetic workflow failed before returning an outcome.", file=sys.stderr)
        else:
            delivered(False)
            print(
                f"JSON delivery failed. Observed workflow status: {result.status}.", file=sys.stderr
            )
        return 1

    delivered(True)
    if args.canonical_jsonl is not None:
        try:
            from .canonical_jsonl import export_delivery

            export_delivery(args.canonical_jsonl, observations or [], payload, request)
        except Exception as exc:
            print(f"Canonical JSONL export failed ({type(exc).__name__}).", file=sys.stderr)
    if args.projection_output is not None:
        try:
            from .canonical_adapter import build_projection_document

            source_ref = (
                f"fixture:scenario-{scenario}"
                if scenario is not None
                else "fixture:synthetic-json-request"
            )
            document = build_projection_document(observations or [], source_ref=source_ref)
            with _reserve_output(args.projection_output) as projection_output:
                projection_output.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        except Exception as exc:
            print(
                f"Partial evidence projection failed ({type(exc).__name__}).",
                file=sys.stderr,
            )
    if result.status == "SUCCEEDED":
        return 0
    if result.status == "RECOVERY_PENDING":
        return 4
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
