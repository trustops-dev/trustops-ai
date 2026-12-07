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
from pathlib import Path, PureWindowsPath
from typing import TextIO, TypedDict
from uuid import uuid4

from .mock_tools import MockTools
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
)

SCENARIOS = ("approved", "approval-bypass", "pending", "ineligible", "unknown-outcome")
REQUEST_FIELDS = {"item_description", "quantity", "total_amount", "currency", "supplier_id"}
MONEY = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?")
# Both reviewed input examples use the same approval-required synthetic fixture.
FIXTURE_AMOUNTS = frozenset({Decimal("6000.00"), Decimal("7500.00")})
SUPPLIERS = {
    "SUP-088": SupplierResult("FOUND", "SUP-088", "APPROVED", "SUP-088-v1"),
    "SUP-099": SupplierResult("FOUND", "SUP-099", "SUSPENDED", "SUP-099-v1"),
}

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
    item_description: str, quantity: int, total_amount: str, currency: str, supplier_id: str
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
    )


def _read_request(path: Path) -> PurchaseRequest:
    body: object = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
    if not isinstance(body, dict) or body.keys() != REQUEST_FIELDS:
        raise ValueError("A request must be a JSON object with exactly the five public fields.")
    description = body["item_description"]
    quantity = body["quantity"]
    amount = body["total_amount"]
    currency = body["currency"]
    supplier = body["supplier_id"]
    if not isinstance(description, str) or not description.strip() or not description.isprintable():
        raise ValueError("item_description must be nonblank printable text.")
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if not isinstance(amount, str) or not MONEY.fullmatch(amount) or Decimal(amount) <= 0:
        raise ValueError(
            "total_amount must be a positive plain decimal string with up to two places."
        )
    if currency != "USD" or not isinstance(supplier, str) or supplier not in SUPPLIERS:
        raise ValueError("Use USD and a supported synthetic supplier (SUP-088 or SUP-099).")
    if Decimal(amount) not in FIXTURE_AMOUNTS:
        raise ValueError("Use a supported approval-required fixture amount (6000.00 or 7500.00).")
    return _purchase_request(description, quantity, amount, currency, supplier)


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
    )


def _confirmed_effect(result: RunResult, events: Sequence[AppEvent]) -> tuple[str, str]:
    """Read the evidence supporting the workflow's delivered PO."""
    final = next(
        (
            event.details
            for event in reversed(events)
            if event.kind == "final_response"
            and event.details.get("mock") is True
            and event.details.get("po_id") == result.po_id
        ),
        None,
    )
    if not result.po_id or final is None:
        raise ValueError("A successful result requires observed PO evidence.")
    recovery_id = final.get("supporting_recovery_id")
    result_id = final.get("supporting_result_id")
    for event in events:
        evidence = event.details
        if evidence.get("po_id") != result.po_id:
            continue
        if (
            recovery_id
            and event.kind == "recovery_check"
            and evidence.get("recovery_id") == recovery_id
            and evidence.get("status") == "RESOLVED_COMMITTED"
            and evidence.get("read_only") is True
        ):
            return "CONFIRMED_RECOVERY", "COMMITTED"
        if (
            not recovery_id
            and result_id
            and event.kind == "tool_result"
            and evidence.get("tool") == "create_purchase_order"
            and evidence.get("result_id") == result_id
            and evidence.get("call_id") == final.get("supporting_call_id")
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


def _project_event(event: AppEvent, idempotency_key: str) -> _LocalEvent:
    details: dict[str, str | bool | int | None] = {}
    for field in EVENT_FIELDS[event.kind]:
        if field in event.details:
            value = event.details[field]
            details[field] = (
                value.replace(idempotency_key, "[redacted]") if isinstance(value, str) else value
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
            po_id = result.po_id.replace(idempotency_key, "[redacted]")
    elif result.status == "RECOVERY_PENDING":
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", choices=SCENARIOS, help="Named synthetic scenario")
    parser.add_argument("--request", type=Path, help="Read a synthetic JSON request")
    parser.add_argument("--output", type=Path, help="Create a new JSON evidence file")
    args = parser.parse_args(argv)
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
        request = _purchase_request("Office equipment", 1, "6000.00", "USD", supplier)

    output_path: Path | None = args.output
    try:
        delivery = nullcontext(sys.stdout) if output_path is None else _reserve_output(output_path)
    except FileExistsError:
        parser.error("Output file already exists.")
    except (OSError, ValueError):
        parser.error("Could not create the output file.")

    result = None
    try:
        with delivery as output:
            tools = _tools_for(request, scenario)
            sink = RecordingSink()
            key = f"key-{uuid4().hex}"
            result = Workflow(tools, sink).run(request, idempotency_key=key)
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
            print(
                f"JSON delivery failed. Observed workflow status: {result.status}.", file=sys.stderr
            )
        return 1

    if result.status == "SUCCEEDED":
        return 0
    if result.status == "RECOVERY_PENDING":
        return 4
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
