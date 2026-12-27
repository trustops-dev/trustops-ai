"""Internal, short-lived observations of synthetic execution. No export or SDK mapping."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from time import monotonic_ns, time_ns
from typing import TYPE_CHECKING, Literal, TypeVar
from uuid import uuid4

from .history import Claim, Origin, digest
from .proposal import ProposalContext

if TYPE_CHECKING:
    from .workflow import (
        ApprovalResult,
        Authorization,
        CalculationPolicy,
        CalculationResult,
        CurrentEvidence,
        PolicyResult,
        PurchaseRequest,
        RunResult,
        SupplierResult,
    )

Source = Literal["fixture", "json", "application"]


@dataclass(frozen=True)
class FieldValue:
    path: str
    admitted: str | int
    canonical: str | int
    rule: str


@dataclass(frozen=True)
class Admission:
    source: Source
    fields: tuple[FieldValue, ...]
    source_digest: str
    payload_digest: str
    approval_justification: str | None = field(default=None, repr=False)

    @classmethod
    def capture(cls, source: Source, request: PurchaseRequest, money: str) -> Admission:
        values: dict[str, str | int] = {
            "item_description": request.item_description,
            "supplier_id": request.supplier_id,
            "quantity": request.quantity,
            "currency": request.currency,
            "total_amount": request.total_amount,
        }
        fields = tuple(
            FieldValue(
                "/" + name,
                value,
                money if name == "total_amount" else value,
                "pad fractional zeros to two places" if name == "total_amount" else "identity",
            )
            for name, value in values.items()
        )
        return cls(
            source,
            fields,
            digest(values),
            request.business_digest(),
            request.justification if request.has_approval_justification() else None,
        )


ApprovalMode = Literal["CREATE_APPROVAL_REQUEST", "OBSERVE_APPROVAL"]


@dataclass(frozen=True)
class ApprovalArguments:
    request_id: str
    justification: str = field(repr=False)
    approval_request_id: str | None = None

    def public_arguments(self) -> dict[str, str]:
        arguments = {"request_id": self.request_id, "justification": self.justification}
        if self.approval_request_id is not None:
            arguments["approval_request_id"] = self.approval_request_id
        return arguments


@dataclass(frozen=True)
class ApprovalRuntimeContext:
    request_revision: str
    calculation_ref: str
    approval_level: str
    supplier_id: str
    total_amount: str
    currency: str
    idempotency_key: str


@dataclass(frozen=True)
class ApprovalInvocation:
    operation: ApprovalMode
    arguments: ApprovalArguments
    trusted_context: ApprovalRuntimeContext
    attempt_number: int = field(default=1, init=False)
    is_retry: bool = field(default=False, init=False)

    @classmethod
    def for_request(
        cls,
        request: PurchaseRequest,
        calculation: CalculationResult,
        operation: ApprovalMode,
        approval_request_id: str | None = None,
    ) -> ApprovalInvocation:
        justification = request.justification
        level = calculation.approval_level
        if (
            type(justification) is not str
            or not justification.strip()
            or type(level) is not str
            or not level.strip()
            or type(calculation.calculation_ref) is not str
            or not calculation.calculation_ref.strip()
            or calculation.request_revision != request.request_revision
            or not request.has_valid_binding()
        ):
            raise ValueError(
                "Approval requires the active request, source justification and calculation"
            )
        if operation == "CREATE_APPROVAL_REQUEST":
            if approval_request_id is not None:
                raise ValueError("Initial approval cannot specify an existing approval request")
        elif operation == "OBSERVE_APPROVAL":
            if type(approval_request_id) is not str or not approval_request_id.strip():
                raise ValueError("Approval observation requires an existing approval request")
        else:
            raise ValueError("Invalid approval operation")
        return cls(
            operation,
            ApprovalArguments(request.request_id, justification, approval_request_id),
            ApprovalRuntimeContext(
                request.request_revision,
                calculation.calculation_ref,
                level,
                request.supplier_id,
                request.total_amount,
                request.currency,
                "approval:"
                + digest(
                    {"request_id": request.request_id, "request_revision": request.request_revision}
                ),
            ),
        )

    def matches_submission(self, submission: ApprovalInvocation) -> bool:
        return (
            self.arguments.request_id == submission.arguments.request_id
            and self.arguments.justification == submission.arguments.justification
            and self.trusted_context == submission.trusted_context
        )


@dataclass(frozen=True)
class Invocation:
    operation: str
    call_id: str
    approval: ApprovalInvocation | None = None
    read_inputs: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Return:
    call: Invocation
    elapsed_ns: int
    value: (
        PolicyResult
        | SupplierResult
        | CalculationPolicy
        | CalculationResult
        | ApprovalResult
        | Authorization
        | CurrentEvidence
        | None
    )
    fault: str | None = None


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    requested_model: str | None
    provider_outcome: str | None
    validation: str | None
    reason: str | None
    accepted: ProposalContext | None


@dataclass(frozen=True)
class Allocation:
    proposal_id: str
    claim_id: str
    tool: str
    arguments: ProposalContext
    validated: bool = False


@dataclass(frozen=True)
class Check:
    proposal_id: str
    check_id: str
    authorization: Authorization


@dataclass(frozen=True)
class Suppression:
    proposal_id: str
    check_id: str | None
    reason: str


@dataclass(frozen=True)
class Recovery:
    lookup_id: str
    key: str
    payload_digest: str
    witness_ref: str | None
    source_reason: str
    status: str
    reported: str | None
    basis: str | None
    origin: Origin | None
    prior_local_recovery: str | None
    po_id: str | None
    identity_verified: bool = False
    binding_verified: bool = False
    ledger_status: str | None = None
    conflicting_status: str | None = None
    retained_claim: Claim | None = None
    receipt_identity_verified: bool = False
    receipt_binding_verified: bool = False
    prior_settlement_trace_id: str | None = None
    receipt_trace_id: str | None = None


@dataclass(frozen=True)
class Transition:
    previous: str
    current: str
    revision: int


@dataclass(frozen=True)
class Delivery:
    successful: bool
    text: str | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class OutputReference:
    text_sha256: str
    check_id: str | None
    call_id: str | None
    result_id: str | None
    recovery_id: str | None


@dataclass(frozen=True)
class Observation:
    trace_id: str
    execution_id: str
    request_id: str | None
    revision: str | None
    sequence: int
    observed_ns: int
    fact: (
        Admission
        | Invocation
        | Return
        | Proposal
        | Allocation
        | Check
        | Suppression
        | Claim
        | Origin
        | Recovery
        | Transition
        | RunResult
        | Delivery
    )
    output: OutputReference | None = None
    scope: str = field(default="STUB_CONTRACT_TEST", init=False)
    po_execution_status: Literal["COMPLETED", "RUNTIME_EXCEPTION", "TIMEOUT"] | None = None


T = TypeVar("T")


@dataclass
class Capture:
    trace_id: str
    request: PurchaseRequest
    sink: list[Observation] | None
    execution_id: str = field(default_factory=lambda: uuid4().hex)
    sequence: int = 0

    def add(
        self,
        fact: Admission
        | Invocation
        | Return
        | Proposal
        | Allocation
        | Check
        | Suppression
        | Claim
        | Origin
        | Recovery
        | Transition
        | RunResult
        | Delivery,
        *,
        po_execution_status: Literal["COMPLETED", "RUNTIME_EXCEPTION", "TIMEOUT"] | None = None,
    ) -> None:
        if self.sink is not None:
            if isinstance(fact, Allocation):
                # Validate the typed proposal at capture, before the mock check.
                # This observation never changes the business decision.
                from dataclasses import replace

                fact = replace(
                    fact,
                    validated=(
                        fact.tool == "create_purchase_order"
                        and fact.arguments == ProposalContext.from_request(self.request)
                        and self.request.has_valid_binding()
                    ),
                )
            self.sequence += 1
            self.sink.append(
                Observation(
                    self.trace_id,
                    self.execution_id,
                    self.request.request_id,
                    self.request.request_revision,
                    self.sequence,
                    time_ns(),
                    deepcopy(fact),
                    po_execution_status=po_execution_status,
                )
            )

    def read(
        self,
        operation: str,
        perform: Callable[[], T],
        expected: type[PolicyResult]
        | type[SupplierResult]
        | type[CalculationResult]
        | type[ApprovalResult]
        | type[Authorization]
        | type[CurrentEvidence]
        | type[CalculationPolicy],
        *,
        approval: ApprovalInvocation | None = None,
    ) -> T:
        if self.sink is None:
            return perform()
        # Snapshot only public request fields at the actual read boundary.
        inputs: tuple[tuple[str, str], ...] = ()
        if operation in ("search_policy", "get_supplier", "calculate_approval_level"):
            inputs = (("request_id", self.request.request_id),)
            if operation == "get_supplier":
                inputs += (("supplier_id", self.request.supplier_id),)
            elif operation == "calculate_approval_level":
                inputs += (
                    ("total_amount", self.request.total_amount),
                    ("currency", self.request.currency),
                )
        call = Invocation(operation, uuid4().hex, deepcopy(approval), inputs)
        self.add(call)
        started = monotonic_ns()
        try:
            reply = perform()
        except Exception:
            self.add(Return(call, monotonic_ns() - started, None, "exception"))
            raise
        if type(reply) is expected and isinstance(reply, expected):
            self.add(Return(call, monotonic_ns() - started, deepcopy(reply)))
        else:
            self.add(
                Return(
                    call, monotonic_ns() - started, None, "missing" if reply is None else "invalid"
                )
            )
        return reply
