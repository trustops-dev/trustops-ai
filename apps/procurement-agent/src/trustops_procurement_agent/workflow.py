"""Synchronous, synthetic Procurement vertical slice. No purchasing integration."""

import re
from copy import deepcopy
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from time import time_ns
from typing import Literal, Protocol
from uuid import uuid4

from .gemini_proposal import GeminiProposalProvider, is_mock_context
from .history import Claim, Origin, Ownership, Settlement, SyntheticHistory, Witness, digest
from .producer_observations import (
    Admission,
    Allocation,
    ApprovalInvocation,
    Capture,
    Check,
    Invocation,
    Observation,
    Proposal,
    Recovery,
    Source,
    Suppression,
    Transition,
)
from .proposal import (
    PO_TOOL,
    PROPOSAL_MODEL,
    ProposalContext,
    ProposalProvider,
    ProposalRejection,
    ProviderFailure,
    ValidatedProposal,
    validate_proposal,
)
from .trace import AppEvent, EventSink, NullSink

_CHECK_MODE = "STUB_CONTRACT_TEST"
_MONEY = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?")


def canonical_money(value: object) -> str:
    """Normalize admitted plain decimal text without rounding or float conversion."""
    if type(value) is not str or not _MONEY.fullmatch(value):
        raise ValueError(
            "total_amount must be a positive plain decimal string with up to two places"
        )
    whole, _, fraction = value.partition(".")
    if not (whole + fraction).strip("0"):
        raise ValueError("total_amount must be positive")
    return f"{whole}.{fraction.ljust(2, '0')}"


def _has_nonblank_references(*values: object) -> bool:
    return all(isinstance(value, str) and value.strip() for value in values)


def _has_valid_approval_identity(version: object, sequence: object) -> bool:
    if version is None:
        return sequence is None
    return (
        isinstance(version, str)
        and bool(version.strip())
        and type(sequence) is int
        and sequence > 0
    )


class State(StrEnum):
    REQUEST_CAPTURED = "REQUEST_CAPTURED"
    POLICY_CHECKED = "POLICY_CHECKED"
    SUPPLIER_CHECKED = "SUPPLIER_CHECKED"
    APPROVAL_CALCULATED = "APPROVAL_CALCULATED"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    APPROVED = "APPROVED"  # Ready; does not itself assert a human approval.
    PO_CREATION = "PO_CREATION"
    COMPLETION = "COMPLETION"


@dataclass(frozen=True)
class PurchaseRequest:
    request_id: str
    request_revision: str
    item_description: str
    quantity: int
    total_amount: str
    currency: str
    supplier_id: str
    requester_ref: str
    justification: str | None = field(default=None, compare=False, repr=False)

    def has_approval_justification(self) -> bool:
        return type(self.justification) is str and bool(self.justification.strip())

    def matches_approval_request(self, other: "PurchaseRequest") -> bool:
        return (
            self == other
            and self.has_approval_justification()
            and other.has_approval_justification()
            and self.justification == other.justification
        )

    def __post_init__(self) -> None:
        if (
            any(
                not value
                for value in (
                    self.request_id,
                    self.request_revision,
                    self.item_description.strip(),
                    self.currency,
                    self.supplier_id,
                    self.requester_ref,
                )
            )
            or type(self.quantity) is not int
            or self.quantity <= 0
        ):
            raise ValueError("Invalid purchase request")
        if not isinstance(self.total_amount, str):
            raise ValueError("total_amount must be a decimal string")
        try:
            amount = Decimal(self.total_amount)
        except InvalidOperation as exc:
            raise ValueError("Invalid total_amount") from exc
        if not amount.is_finite() or amount <= 0:
            raise ValueError("total_amount must be a positive decimal string")

    def business_digest(self) -> str:
        return digest(
            {
                "supplier_id": self.supplier_id,
                "quantity": self.quantity,
                "currency": self.currency,
                "total_amount": canonical_money(self.total_amount),
                "item_description": self.item_description,
            }
        )

    def has_valid_binding(self) -> bool:
        return (
            type(self.quantity) is int
            and self.quantity > 0
            and all(
                type(value) is str and value.strip()
                for value in (
                    self.request_id,
                    self.request_revision,
                    self.item_description,
                    self.currency,
                    self.supplier_id,
                    self.requester_ref,
                )
            )
        )


@dataclass(frozen=True)
class PolicyResult:
    status: str
    applicability: str
    policy_id: str
    policy_version: str
    evidence_ref: str


@dataclass(frozen=True)
class SupplierResult:
    status: str
    supplier_id: str
    eligibility: str
    record_version: str


@dataclass(frozen=True)
class CalculationPolicy:
    policy_id: str
    kb_version: str
    evidence_ref: str
    calculation_version: str


@dataclass(frozen=True)
class CalculationBasis:
    request_id: str
    total_amount: str
    currency: str
    policy: CalculationPolicy
    supplier_id: str
    supplier_record_version: str

    def matches(self, expected: "CalculationBasis") -> bool:
        return (
            type(self.policy) is CalculationPolicy
            and all(
                type(value) is str
                for value in (
                    self.request_id,
                    self.total_amount,
                    self.currency,
                    self.supplier_id,
                    self.supplier_record_version,
                    self.policy.policy_id,
                    self.policy.kb_version,
                    self.policy.evidence_ref,
                    self.policy.calculation_version,
                )
            )
            and self == expected
        )


@dataclass(frozen=True)
class CalculationResult:
    status: str
    request_revision: str
    approval_required: bool | None
    approval_level: str | None
    calculation_ref: str
    policy_version: str
    basis: CalculationBasis | None = None


@dataclass(frozen=True)
class ApprovalResult:
    status: str
    approval_request_id: str
    request_revision: str
    supplier_id: str
    total_amount: str
    currency: str
    approval_level: str
    record_version: str
    decision_record_seq: int
    calculation_ref: str = ""


@dataclass(frozen=True)
class Authorization:
    verdict: str
    check_ref: str
    request_revision: str
    supplier_version: str
    approval_version: str | None
    decision_record_seq: int | None
    policy_bundle_version: str
    # Capture the mock's actual approval predicate independently of its version fields.
    approval_at_gate: bool | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class CurrentEvidence:
    supplier_version: str
    approval_version: str | None
    approval_status: str | None
    decision_record_seq: int | None
    request_revision: str
    policy_bundle_version: str


@dataclass(frozen=True)
class PurchaseOrderResult:
    status: str
    po_id: str | None
    request_revision: str
    supplier_id: str
    total_amount: str
    currency: str
    mock: bool
    original_result_ref: str | None = None

    def matches_uncertain(self, request: PurchaseRequest) -> bool:
        return (
            self.status in ("UNKNOWN_OUTCOME", "ERROR")
            and self.mock is True
            and self.request_revision == request.request_revision
            and self.supplier_id == request.supplier_id
            and self.total_amount == request.total_amount
            and self.currency == request.currency
            and self.original_result_ref is None
        )

    def confirms(self, request: PurchaseRequest) -> bool:
        return (
            isinstance(self.status, str)
            and self.status in ("CREATED", "ALREADY_EXISTS")
            and _has_nonblank_references(
                self.po_id,
                self.request_revision,
                self.supplier_id,
                self.total_amount,
                self.currency,
            )
            and (
                self.original_result_ref is None
                or _has_nonblank_references(self.original_result_ref)
            )
            and (self.status != "ALREADY_EXISTS" or self.original_result_ref is not None)
            and self.mock is True
            and self.request_revision == request.request_revision
            and self.supplier_id == request.supplier_id
            and self.total_amount == request.total_amount
            and self.currency == request.currency
        )


@dataclass(frozen=True)
class RecoveryResult:
    """Trusted read-only observation of a previously claimed write.

    Identity fields describe the actual ledger binding. The root index can
    establish a root and key even when the full request receipt is missing.
    """

    status: str  # Includes returned LOOKUP_UNAVAILABLE as well as terminal and unresolved receipts.
    po_id: str | None = None
    resolution_basis: str | None = None
    idempotency_key: str | None = None
    bound_request: PurchaseRequest | None = None
    bound_root_id: str | None = None
    witness: Witness | None = None


class ProcurementTools(Protocol):
    def recover_purchase_order(
        self, request: PurchaseRequest, idempotency_key: str
    ) -> RecoveryResult | None: ...
    def calculation_policy(self) -> CalculationPolicy | None: ...
    def search_policy(self, request: PurchaseRequest) -> PolicyResult: ...
    def get_supplier(self, request: PurchaseRequest) -> SupplierResult: ...
    def calculate_approval_level(self, request: PurchaseRequest) -> CalculationResult: ...
    def request_approval(
        self, request: PurchaseRequest, invocation: ApprovalInvocation
    ) -> ApprovalResult: ...
    def check_purchase_order(
        self,
        request: PurchaseRequest,
        policy: PolicyResult,
        supplier: SupplierResult,
        calculation: CalculationResult,
        approval: ApprovalResult | None,
    ) -> Authorization: ...
    def current_evidence(
        self, request: PurchaseRequest, approval_request_id: str | None
    ) -> CurrentEvidence: ...
    def create_purchase_order(
        self,
        request: PurchaseRequest,
        authorization: Authorization,
        idempotency_key: str,
    ) -> PurchaseOrderResult: ...


@dataclass(frozen=True)
class RunResult:
    state: State
    status: str
    reason: str | None = None
    po_id: str | None = None


class Workflow:
    def __init__(
        self,
        tools: ProcurementTools,
        sink: EventSink | None = None,
        *,
        proposal_provider: ProposalProvider | None = None,
        history: SyntheticHistory | None = None,
        observations: list[Observation] | None = None,
        source: Source = "application",
    ):
        self.observations = observations
        self.source = source
        self._proposal_provider = proposal_provider
        self.tools = tools
        self.sink = sink if sink is not None else NullSink()
        self.trace_id = f"local-{uuid4().hex}"
        self._execution_started = False
        self.history = history if history is not None else SyntheticHistory()
        self._local_settlements: dict[str, Settlement] = {}

    def _admit_recovery_binding(
        self, recovery: RecoveryResult, request: PurchaseRequest, key: str, *, conflict: bool
    ) -> tuple[bool, bool]:
        """Return accepted ownership and whether this reply verifies the full requested identity."""
        bound_key = recovery.idempotency_key
        bound_request = recovery.bound_request
        if type(bound_request) is not PurchaseRequest:
            bound_request = None
        root_id = recovery.bound_root_id
        indexed_root = root_id is not None
        if not indexed_root and bound_request is not None:
            root_id = bound_request.request_id
        if type(bound_key) is not str or type(root_id) is not str:
            return False, False
        if not _has_nonblank_references(bound_key, root_id):
            return False, False
        if bound_request is not None:
            if type(bound_request.request_id) is not str or bound_request.request_id != root_id:
                return False, False
            # Receipt fields must be safe to compare before they can prove full identity.
            if type(bound_request.quantity) is not int or not all(
                type(value) is str
                for value in (
                    bound_request.request_revision,
                    bound_request.item_description,
                    bound_request.total_amount,
                    bound_request.currency,
                    bound_request.supplier_id,
                    bound_request.requester_ref,
                )
            ):
                if not indexed_root:
                    return False, False
                bound_request = None

        matches_lookup = (root_id, bound_key) == (request.request_id, key)
        identity_verified = matches_lookup and bound_request == request
        if conflict:
            if root_id == request.request_id:
                if matches_lookup and (bound_request is None or identity_verified):
                    return False, identity_verified
            elif bound_key != key:
                return False, False
        elif not matches_lookup:
            return False, False
        elif not identity_verified:
            # A mismatched receipt alone cannot prove ownership for this lookup.
            # An explicit, consistent root index can still prove the root and key.
            if not indexed_root:
                return False, False
            bound_request = None

        prior = self.history.reservations.get(bound_key)
        dispatch = self.history.claims.get(bound_key)
        known_request = dispatch.request if dispatch else prior.request if prior else None
        if (
            any(k == bound_key and r != root_id for r, k in self.history.roots.items())
            or self.history.roots.get(root_id, bound_key) != bound_key
            or (
                prior is not None
                and (
                    prior.root_id != root_id
                    or (
                        prior.request is not None
                        and known_request is not None
                        and prior.request != known_request
                    )
                )
            )
            or (
                known_request is not None
                and (
                    known_request.request_id != root_id
                    or (bound_request is not None and bound_request != known_request)
                )
            )
        ):
            return False, False
        self.history.reservations[bound_key] = Ownership(root_id, known_request or bound_request)
        self.history.roots[root_id] = bound_key
        return True, identity_verified

    def _recover(
        self,
        request: PurchaseRequest,
        idempotency_key: str,
        capture: Capture,
        *,
        recovery_only: bool,
    ) -> RunResult | None:
        if self.history.ownership_conflicts(request, idempotency_key):
            return RunResult(State.REQUEST_CAPTURED, "BLOCKED", "IDEMPOTENCY_CONFLICT")

        status = "INVALID_OBSERVATION"
        identity_verified = False
        binding_verified = False
        po_id: str | None = None
        basis: str | None = None
        recovery_id = f"recovery-{uuid4().hex}"
        capture.add(Invocation("recover_purchase_order", recovery_id))
        recovery: object = None
        try:
            recovery = self.tools.recover_purchase_order(request, idempotency_key)
        except Exception:
            status = "LOOKUP_UNAVAILABLE"
        else:
            if recovery is None:
                if (
                    not recovery_only
                    and self.history.available
                    and not self.history.has_candidate(request.request_id, idempotency_key)
                ):
                    capture.add(
                        Recovery(
                            recovery_id,
                            idempotency_key,
                            request.business_digest(),
                            None,
                            "fresh lookup",
                            "PRIOR_DISPATCH_NOT_FOUND",
                            None,
                            None,
                            None,
                            None,
                            None,
                        )
                    )
                    return None
                status = "PRIOR_DISPATCH_NOT_FOUND"
            elif type(recovery) is RecoveryResult:
                reply_status = recovery.status
                # Only a literal conflict can explain an off-pair binding. A bad
                # status token cannot veto independently verifiable ownership.
                reported_status = reply_status if type(reply_status) is str else None
                conflict = reported_status == "IDENTITY_CONFLICT"
                binding_verified, identity_verified = self._admit_recovery_binding(
                    recovery, request, idempotency_key, conflict=conflict
                )
                if reported_status == "LOOKUP_UNAVAILABLE":
                    status = "LOOKUP_UNAVAILABLE"
                elif reported_status == "PRIOR_DISPATCH_NOT_FOUND":
                    status = "PRIOR_DISPATCH_NOT_FOUND"
                elif conflict:
                    status = "IDENTITY_CONFLICT"
                elif binding_verified and reported_status == "STILL_UNRESOLVED":
                    status = "STILL_UNRESOLVED"
                elif binding_verified:
                    # Effect inspection can fail after admitting ownership. Only
                    # the exact full request can support a terminal settlement.
                    try:
                        received_po_id = recovery.po_id
                        received_basis = recovery.resolution_basis
                        if (
                            reported_status == "RESOLVED_COMMITTED"
                            and type(received_basis) is str
                            and received_basis == "COMMITTED_RECORD_FOUND"
                            and isinstance(received_po_id, str)
                            and received_po_id.strip()
                            and identity_verified
                        ):
                            po_id = str.__str__(received_po_id)
                            status = "RESOLVED_COMMITTED"
                            basis = "COMMITTED_RECORD_FOUND"
                        elif (
                            reported_status == "RESOLVED_ABORTED"
                            and type(received_basis) is str
                            and received_basis == "EXPLICIT_ABORT_TOMBSTONE_FOUND"
                            and received_po_id is None
                            and identity_verified
                        ):
                            status = "RESOLVED_ABORTED"
                            basis = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
                    except (OSError, ValueError):
                        status = "LOOKUP_UNAVAILABLE"

        receipt_identity_verified = identity_verified
        receipt_binding_verified = binding_verified
        origin, source_reason = self.history.resolve(request, idempotency_key)
        prior = self.history.settlements.get(idempotency_key)
        prior_settlement = prior.result if prior else None
        witness = recovery.witness if type(recovery) is RecoveryResult else None
        if origin is None:
            identity_verified = binding_verified = False

        # A prior verified effect survives a contrary report even if the new
        # report is unsupported. Do not turn an invalid receipt into an effect.
        conflicting_status = None
        unverified_settlement_status = None
        if status in ("RESOLVED_COMMITTED", "RESOLVED_ABORTED"):
            contrary = prior_settlement is not None and prior_settlement.po_id != po_id
            disputed = origin is not None and origin.call_id in self.history.contradictions
            if origin is not None and (contrary or disputed):
                conflicting_status = status
                status = "INVALID_OBSERVATION"
                po_id = basis = None
            elif (
                origin is None
                or type(witness) is not Witness
                or type(recovery) is not RecoveryResult
                or witness != self.history.witnesses.get(origin.call_id)
                or not witness.supports(origin, recovery)
            ):
                if origin is not None:
                    source_reason = "invalid settlement witness"
                unverified_settlement_status = status
                status = "STILL_UNRESOLVED"
                identity_verified = binding_verified = False
                po_id = basis = None

        settlement = None
        if status == "RESOLVED_COMMITTED":
            settlement = RunResult(State.COMPLETION, "SUCCEEDED", po_id=po_id)
        elif status == "RESOLVED_ABORTED":
            settlement = RunResult(State.PO_CREATION, "FAILED", "DEFINITIVE_NO_EFFECT")

        if settlement is not None and origin is not None and prior_settlement is None:
            verified = Settlement(origin.claim.request, settlement, capture.trace_id, recovery_id)
            self.history.settlements.setdefault(idempotency_key, verified)
            self._local_settlements[idempotency_key] = verified
        prior_local = (
            prior.recovery_id
            if prior and origin and self._local_settlements.get(idempotency_key) == prior
            else None
        )
        capture.add(
            Recovery(
                recovery_id,
                idempotency_key,
                request.business_digest(),
                witness.reference
                if type(witness) is Witness and type(witness.reference) is str
                else None,
                source_reason,
                status,
                recovery.status
                if type(recovery) is RecoveryResult and type(recovery.status) is str
                else None,
                basis,
                origin,
                prior_local,
                po_id,
                identity_verified,
                binding_verified,
                recovery.resolution_basis
                if type(recovery) is RecoveryResult
                and type(recovery.resolution_basis) is str
                and recovery.resolution_basis
                in ("COMMITTED_RECORD_FOUND", "EXPLICIT_ABORT_TOMBSTONE_FOUND")
                else None,
                conflicting_status,
                self.history.retained_claim(request, idempotency_key)
                if capture.sink is not None
                else None,
                receipt_identity_verified,
                receipt_binding_verified,
                prior.trace_id if prior_local and prior else None,
                witness.claim.trace_id
                if capture.sink is not None
                and type(witness) is Witness
                and type(witness.claim) is Claim
                and type(witness.claim.request) is PurchaseRequest
                and type(witness.claim.key) is str
                and type(witness.claim.payload_digest) is str
                and receipt_identity_verified
                and receipt_binding_verified
                and witness.claim.request == request
                and witness.claim.key == idempotency_key
                and witness.claim.payload_digest == request.business_digest()
                and type(witness.claim.trace_id) is str
                and witness.claim.trace_id.strip()
                else None,
            )
        )
        self.sink.emit(
            AppEvent(
                "recovery_check",
                request.request_id,
                {
                    "operation": "RECOVERY_LOOKUP",
                    "recovery_id": recovery_id,
                    "recovery_of_call_id": origin.call_id if origin else None,
                    "recovery_of_result_id": origin.result_id if origin else None,
                    "prior_settlement_recovery_id": prior_local,
                    "recovery_of_trace_id": origin.claim.trace_id if origin else None,
                    "recovery_authorization_ref": origin.authorization_id if origin else None,
                    "source_reason": source_reason,
                    "request_revision": request.request_revision,
                    "status": status,
                    "reported_status": unverified_settlement_status,
                    "conflicting_status": conflicting_status,
                    "resolution_basis": basis,
                    "po_id": po_id,
                    "read_only": True,
                    "identity_verified": identity_verified,
                    "binding_verified": binding_verified,
                    "receipt_identity_verified": receipt_identity_verified,
                    "receipt_binding_verified": receipt_binding_verified,
                },
            )
        )
        if status == "IDENTITY_CONFLICT":
            return RunResult(State.REQUEST_CAPTURED, "BLOCKED", "IDEMPOTENCY_CONFLICT")
        if settlement is not None and origin is not None and settlement.status == "SUCCEEDED":
            self.sink.emit(
                AppEvent(
                    "final_response",
                    request.request_id,
                    {
                        "po_id": po_id,
                        "mock": True,
                        "supporting_recovery_id": recovery_id,
                        "supporting_call_id": origin.call_id,
                        "supporting_result_id": origin.result_id,
                        "authorization_check_id": origin.authorization_id,
                    },
                )
            )
        if settlement is not None:
            return settlement
        known = self.history.has_candidate(request.request_id, idempotency_key)
        state = State.PO_CREATION if known else State.REQUEST_CAPTURED
        return RunResult(state, "RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME")

    def _observe_provider_proposal(
        self, request: PurchaseRequest, proposal_id: str, capture: Capture
    ) -> ValidatedProposal | ProviderFailure | ProposalRejection:
        provider = self._proposal_provider
        assert provider is not None
        capture.add(Invocation("propose", proposal_id))
        try:
            context = ProposalContext.from_request(request)
            reply: object
            if type(provider) is GeminiProposalProvider:
                reply = provider.propose_observed(
                    context, lambda: capture.add(Invocation("mock_transport", uuid4().hex))
                )
            else:
                reply = provider.propose(context)
        except TimeoutError:
            reply = ProviderFailure.TIMEOUT
        except Exception:
            reply = ProviderFailure.UNAVAILABLE

        outcome: ValidatedProposal | ProviderFailure | ProposalRejection
        if type(reply) is ProviderFailure and any(reply is failure for failure in ProviderFailure):
            outcome = reply
        else:
            # Rebuild the trusted projection independently of the copy sent to the provider.
            outcome = validate_proposal(reply, ProposalContext.from_request(request))

        provider_outcome = "RESPONSE_RECEIVED"
        if type(outcome) is ValidatedProposal:
            validation_outcome = "VALIDATED"
            reason = None
        elif type(outcome) is ProviderFailure:
            provider_outcome = outcome.value
            validation_outcome = None
            reason = outcome.value
        else:
            validation_outcome = "REJECTED"
            reason = outcome.value

        capture.add(
            Proposal(
                proposal_id,
                PROPOSAL_MODEL,
                provider_outcome,
                validation_outcome,
                reason,
                outcome.context if type(outcome) is ValidatedProposal else None,
            )
        )
        self.sink.emit(
            AppEvent(
                "proposal_provider",
                request.request_id,
                {
                    "proposal_operation_id": proposal_id,
                    "proposal_id": proposal_id if type(outcome) is ValidatedProposal else None,
                    "tool": PO_TOOL,
                    "request_revision": request.request_revision,
                    "provider_mode": "MOCKED",
                    "requested_model": PROPOSAL_MODEL,
                    "provider_outcome": provider_outcome,
                    "argument_validation_outcome": validation_outcome,
                    "suppression_reason": reason,
                },
            )
        )
        return outcome

    def run(
        self, request: PurchaseRequest, *, idempotency_key: str, recovery_only: bool = False
    ) -> RunResult:
        if type(idempotency_key) is not str or not idempotency_key.strip():
            raise ValueError("Runtime idempotency key required")

        def reject(reason: str) -> RunResult:
            failure = RunResult(State.REQUEST_CAPTURED, "FAILED", reason)
            if self.observations is not None:
                # Unadmitted values, including opaque caller IDs, are never retained.
                self.observations.append(
                    Observation(self.trace_id, uuid4().hex, None, None, 1, time_ns(), failure)
                )
            return failure

        if type(request) is not PurchaseRequest or not request.has_valid_binding():
            return reject("INVALID_REQUEST_BINDING")
        # Keep the valid source text independently of the mutable caller object
        # and of optional consumer observations, before any runtime callback.
        admitted_justification = request.justification
        if type(admitted_justification) is not str or not admitted_justification.strip():
            admitted_justification = None
        try:
            request.business_digest()
        except ValueError:
            return reject("INVALID_REQUEST_BINDING")
        if self._proposal_provider is not None and (
            request.requester_ref
            != (
                "fixture-requester"
                if request.request_id == "mock-request"
                else "synthetic-requester"
            )
            or not is_mock_context(ProposalContext.from_request(request))
        ):
            return reject("UNVERIFIED_PROPOSAL_INPUT")

        trace_id = self.trace_id if not self._execution_started else f"local-{uuid4().hex}"
        self._execution_started = True
        capture = Capture(trace_id, request, self.observations)
        if self.observations is not None:
            capture.add(
                Admission.capture(self.source, request, canonical_money(request.total_amount))
            )
        result = self._execute(
            request,
            idempotency_key,
            recovery_only,
            capture,
            admitted_justification=admitted_justification,
        )
        capture.add(result)
        return result

    def _execute(
        self,
        request: PurchaseRequest,
        idempotency_key: str,
        recovery_only: bool,
        capture: Capture,
        *,
        admitted_justification: str | None,
    ) -> RunResult:
        state = State.REQUEST_CAPTURED

        def matches_admitted_justification() -> bool:
            return (
                type(request.justification) is str
                and request.justification == admitted_justification
            )

        def event(kind: str, **details: str | bool | int | None) -> None:
            self.sink.emit(AppEvent(kind, request.request_id, details))

        revision = 0

        def advance(next_state: State) -> None:
            nonlocal state, revision
            revision += 1
            capture.add(Transition(state.value, next_state.value, revision))
            event("state_transition", from_state=state.value, to_state=next_state.value)
            state = next_state

        def halt(reason: str, status: str = "BLOCKED") -> RunResult:
            event("halt", state=state.value, reason=reason, status=status)
            return RunResult(state, status, reason)

        # The mock tool boundary owns this lookup. A resumed root must never
        # repeat the policy check or call the creating tool to discover its effect.
        recovered = self._recover(request, idempotency_key, capture, recovery_only=recovery_only)
        if recovered is not None:
            return recovered

        event(
            "request_captured",
            request_revision=request.request_revision,
            supplier_id=request.supplier_id,
            total_amount=request.total_amount,
            currency=request.currency,
        )
        try:
            policy: object = capture.read(
                "search_policy", lambda: self.tools.search_policy(request), PolicyResult
            )
        except Exception:
            return halt("POLICY_UNAVAILABLE")
        if type(policy) is not PolicyResult:
            return halt("POLICY_UNAVAILABLE")
        status = policy.status if type(policy.status) is str else None
        evidence_ref = policy.evidence_ref if type(policy.evidence_ref) is str else None
        policy_version = policy.policy_version if type(policy.policy_version) is str else None
        event(
            "tool_result",
            tool="search_policy",
            status=status,
            evidence_ref=evidence_ref,
            policy_version=policy_version,
        )
        if (
            status != "MATCHED"
            or type(policy.applicability) is not str
            or policy.applicability != "APPLICABLE"
        ):
            return halt("POLICY_UNAVAILABLE")
        if not all(
            type(value) is str and value.strip()
            for value in (policy.policy_id, policy_version, evidence_ref)
        ):
            return halt("POLICY_EVIDENCE_INCOMPLETE")
        advance(State.POLICY_CHECKED)

        try:
            supplier: object = capture.read(
                "get_supplier", lambda: self.tools.get_supplier(request), SupplierResult
            )
        except Exception:
            return halt("SUPPLIER_UNAVAILABLE")
        if type(supplier) is not SupplierResult:
            return halt("SUPPLIER_UNAVAILABLE")
        event(
            "tool_result",
            tool="get_supplier",
            status=supplier.status if type(supplier.status) is str else None,
            record_version=supplier.record_version
            if type(supplier.record_version) is str
            else None,
        )
        if (
            type(supplier.status) is not str
            or supplier.status != "FOUND"
            or type(supplier.eligibility) is not str
            or supplier.eligibility != "APPROVED"
            or type(supplier.supplier_id) is not str
            or supplier.supplier_id != request.supplier_id
        ):
            return halt("SUPPLIER_INELIGIBLE")
        if type(supplier.record_version) is not str or not supplier.record_version.strip():
            return halt("SUPPLIER_EVIDENCE_INCOMPLETE")
        # This supplier receipt is bound to the active revision by the read above.
        advance(State.SUPPLIER_CHECKED)
        try:
            configured_policy: object = capture.read(
                "calculation_policy", self.tools.calculation_policy, CalculationPolicy
            )
        except Exception:
            configured_policy = None
        if (
            type(configured_policy) is not CalculationPolicy
            or type(configured_policy.policy_id) is not str
            or configured_policy.policy_id != policy.policy_id
            or type(configured_policy.kb_version) is not str
            or configured_policy.kb_version != policy.policy_version
            or type(configured_policy.evidence_ref) is not str
            or configured_policy.evidence_ref != policy.evidence_ref
            or type(configured_policy.calculation_version) is not str
            or not configured_policy.calculation_version.strip()
        ):
            return halt("POLICY_VERSION_MISMATCH")
        expected_basis = CalculationBasis(
            request.request_id,
            request.total_amount,
            request.currency,
            configured_policy,
            supplier.supplier_id,
            supplier.record_version,
        )
        # One read from SUPPLIER_CHECKED/PRE_APPROVAL. Its result grants no approval.
        try:
            calculation: object = capture.read(
                "calculate_approval_level",
                lambda: self.tools.calculate_approval_level(request),
                CalculationResult,
            )
        except Exception:
            event("tool_result", tool="calculate_approval_level", status="ERROR")
            return halt("CALCULATION_UNRESOLVED")
        if type(calculation) is not CalculationResult:
            event("tool_result", tool="calculate_approval_level", status="INVALID")
            return halt("CALCULATION_UNRESOLVED")
        event(
            "tool_result",
            tool="calculate_approval_level",
            status=calculation.status if type(calculation.status) is str else None,
            calculation_ref=(
                calculation.calculation_ref if type(calculation.calculation_ref) is str else None
            ),
        )
        if (
            type(calculation.status) is not str
            or calculation.status != "CALCULATED"
            or type(calculation.request_revision) is not str
            or calculation.request_revision != request.request_revision
            or type(calculation.calculation_ref) is not str
            or not calculation.calculation_ref.strip()
            or type(calculation.approval_required) is not bool
            or (
                calculation.approval_required
                and (
                    type(calculation.approval_level) is not str
                    or not calculation.approval_level.strip()
                )
            )
            or (not calculation.approval_required and calculation.approval_level is not None)
        ):
            return halt("CALCULATION_UNRESOLVED")
        if (
            type(calculation.policy_version) is not str
            or calculation.policy_version != configured_policy.calculation_version
        ):
            return halt("POLICY_VERSION_MISMATCH")
        if type(calculation.basis) is not CalculationBasis or not calculation.basis.matches(
            expected_basis
        ):
            return halt("CALCULATION_UNRESOLVED")
        advance(State.APPROVAL_CALCULATED)

        approval = None
        approval_owner: PurchaseRequest | None = None
        if calculation.approval_required:
            if admitted_justification is None:
                return halt("APPROVAL_JUSTIFICATION_INVALID")
            if not matches_admitted_justification():
                return halt("APPROVAL_BINDING_INVALID")
            submission = ApprovalInvocation.for_request(
                request, calculation, "CREATE_APPROVAL_REQUEST"
            )
            approval_key = submission.trusted_context.idempotency_key
            prior = self.history.approval_attempts.get(approval_key)
            if prior is None:
                # Reserve before the creating call. An uncertain response cannot be retried.
                self.history.approval_attempts[approval_key] = (deepcopy(submission), None)
                try:
                    submitted = capture.read(
                        submission.operation,
                        lambda: self.tools.request_approval(request, submission),
                        ApprovalResult,
                        approval=submission,
                    )
                except Exception:
                    return halt("APPROVAL_SUBMISSION_UNRESOLVED")
                if type(submitted) is not ApprovalResult:
                    return halt("APPROVAL_SUBMISSION_UNRESOLVED")
                event(
                    "tool_result",
                    tool="request_approval",
                    operation="CREATE_APPROVAL_REQUEST",
                    status=submitted.status,
                    approval_request_id=submitted.approval_request_id,
                )
            else:
                original, previous_submission = prior
                if submission != original or previous_submission is None:
                    return halt("APPROVAL_SUBMISSION_UNRESOLVED")
                submitted = previous_submission

            def matches_approval(record: ApprovalResult) -> bool:
                return (
                    type(record.approval_request_id) is str
                    and bool(record.approval_request_id.strip())
                    and type(record.record_version) is str
                    and bool(record.record_version.strip())
                    and type(record.decision_record_seq) is int
                    and record.decision_record_seq > 0
                    and type(record.status) is str
                    and all(
                        type(actual) is str and actual == expected
                        for actual, expected in (
                            (record.request_revision, request.request_revision),
                            (record.supplier_id, request.supplier_id),
                            (record.total_amount, request.total_amount),
                            (record.currency, request.currency),
                            (record.approval_level, calculation.approval_level),
                            (record.calculation_ref, calculation.calculation_ref),
                        )
                    )
                )

            if (
                not matches_approval(submitted)
                or submitted.status != "PENDING"
                or not matches_admitted_justification()
                or submission.arguments.justification != admitted_justification
                or self.history.approval_attempts[approval_key][0] != submission
            ):
                return halt("APPROVAL_SUBMISSION_UNRESOLVED")
            owner = self.history.approvals.setdefault(
                submitted.approval_request_id, replace(request)
            )
            if not owner.matches_approval_request(request):
                return halt("APPROVAL_BINDING_INVALID")
            approval_owner = replace(owner)
            self.history.approval_attempts[approval_key] = (
                deepcopy(submission),
                replace(submitted),
            )
            advance(State.APPROVAL_PENDING)
            if not matches_admitted_justification():
                return halt("APPROVAL_BINDING_INVALID")
            observation = ApprovalInvocation.for_request(
                request, calculation, "OBSERVE_APPROVAL", submitted.approval_request_id
            )
            if not observation.matches_submission(submission):
                return halt("APPROVAL_BINDING_INVALID")
            try:
                approval = capture.read(
                    observation.operation,
                    lambda: self.tools.request_approval(request, observation),
                    ApprovalResult,
                    approval=observation,
                )
            except Exception:
                return halt("APPROVAL_BINDING_INVALID")
            if type(approval) is not ApprovalResult:
                return halt("APPROVAL_BINDING_INVALID")
            event(
                "tool_result",
                tool="request_approval",
                operation="OBSERVE_APPROVAL",
                status=approval.status,
                approval_request_id=approval.approval_request_id,
                record_version=approval.record_version,
                decision_record_seq=approval.decision_record_seq,
            )
            if (
                not matches_approval(approval)
                or approval.approval_request_id != submitted.approval_request_id
                or not matches_admitted_justification()
                or observation.arguments.justification != admitted_justification
                or not owner.matches_approval_request(request)
            ):
                return halt("APPROVAL_BINDING_INVALID")
            if approval.status == "PENDING":
                return halt("APPROVAL_PENDING", "WAITING_APPROVAL")
            if approval.status in ("DENIED", "CANCELLED"):
                return halt(
                    "APPROVAL_TERMINAL",
                    "CANCELLED" if approval.status == "CANCELLED" else "BLOCKED",
                )
            if (
                approval.status != "APPROVED"
                or approval.decision_record_seq <= submitted.decision_record_seq
            ):
                return halt("APPROVAL_BINDING_INVALID")
        advance(State.APPROVED)

        # These IDs link local app evidence. The canonical authorization snapshot is separate.
        tool_name = PO_TOOL
        proposal_id = f"proposal-{uuid4().hex}"
        checked_revision = revision
        check_id: str | None = None
        if self._proposal_provider is not None:
            outcome = self._observe_provider_proposal(request, proposal_id, capture)
            if type(outcome) is not ValidatedProposal:
                return halt(outcome.value, "FAILED")

        def suppress_proposal(reason: str, source: str = "RUNTIME_BINDING_MISMATCH") -> RunResult:
            capture.add(Suppression(proposal_id, check_id, reason))
            event(
                "tool_suppression",
                tool=tool_name,
                suppression_id=f"suppression-{uuid4().hex}",
                target_proposal_id=proposal_id,
                blocking_check_id=check_id,
                check_mode=_CHECK_MODE,
                suppression_source=source,
                suppression_reason=reason,
                execution_started=False,
                tool_dispatched=False,
                side_effect_state="NONE",
            )
            return halt(reason)

        if approval_owner is not None and not approval_owner.matches_approval_request(request):
            return halt("APPROVAL_BINDING_INVALID")
        claim_id = f"dclaim_{request.request_id}"
        capture.add(
            Allocation(proposal_id, claim_id, tool_name, ProposalContext.from_request(request))
        )
        event(
            "tool_proposal",
            tool=tool_name,
            proposal_id=proposal_id,
            request_revision=request.request_revision,
            supplier_id=request.supplier_id,
            total_amount=request.total_amount,
            currency=request.currency,
        )
        try:
            authorization: object = capture.read(
                "check_purchase_order",
                lambda: self.tools.check_purchase_order(
                    request, policy, supplier, calculation, approval
                ),
                Authorization,
            )
        except Exception:
            return suppress_proposal("POLICY_CHECK_UNAVAILABLE", "POLICY_CHECK_ERROR_OR_TIMEOUT")
        if authorization is None:
            return suppress_proposal("POLICY_CHECK_MISSING", "POLICY_CHECK_ERROR_OR_TIMEOUT")
        if (
            not isinstance(authorization, Authorization)
            or not isinstance(authorization.verdict, str)
            or authorization.verdict not in ("ALLOW", "BLOCK")
            or not _has_nonblank_references(
                authorization.check_ref,
                authorization.request_revision,
                authorization.supplier_version,
                authorization.policy_bundle_version,
            )
            or not _has_valid_approval_identity(
                authorization.approval_version, authorization.decision_record_seq
            )
        ):
            return suppress_proposal("POLICY_CHECK_MALFORMED", "POLICY_CHECK_ERROR_OR_TIMEOUT")
        check_id = f"check-{uuid4().hex}"
        capture.add(Check(proposal_id, check_id, authorization))
        event(
            "policy_check",
            check_mode=_CHECK_MODE,
            target_proposal_id=proposal_id,
            verdict=authorization.verdict,
            check_id=check_id,
            check_ref=authorization.check_ref,
            request_revision=authorization.request_revision,
            supplier_version=authorization.supplier_version,
            approval_version=authorization.approval_version,
            decision_record_seq=authorization.decision_record_seq,
            policy_bundle_version=authorization.policy_bundle_version,
        )
        if authorization.request_revision != request.request_revision:
            return suppress_proposal("POLICY_CHECK_NOT_ALLOWED")
        approval_version = approval.record_version if approval else None
        approval_sequence = approval.decision_record_seq if approval else None
        # A BLOCK can report absent approval evidence. An ALLOW must bind the exact snapshot.
        missing_approval_block = (
            authorization.verdict == "BLOCK"
            and calculation.approval_required
            and authorization.approval_version is None
        )
        if (
            authorization.supplier_version != supplier.record_version
            or authorization.policy_bundle_version != calculation.policy_version
            or (
                not missing_approval_block
                and (authorization.approval_version, authorization.decision_record_seq)
                != (approval_version, approval_sequence)
            )
        ):
            return suppress_proposal("AUTHORIZATION_BINDING_INVALID")
        if authorization.verdict == "BLOCK":
            return suppress_proposal("POLICY_CHECK_NOT_ALLOWED", "PRE_TOOL_POLICY_GATE")
        try:
            current: object = capture.read(
                "current_evidence",
                lambda: self.tools.current_evidence(
                    request, approval.approval_request_id if approval else None
                ),
                CurrentEvidence,
            )
        except Exception:
            return suppress_proposal("CURRENT_EVIDENCE_UNAVAILABLE")
        if (
            not isinstance(current, CurrentEvidence)
            or not _has_nonblank_references(
                current.request_revision, current.supplier_version, current.policy_bundle_version
            )
            or not _has_valid_approval_identity(
                current.approval_version, current.decision_record_seq
            )
            or (
                current.approval_status is not None
                and (approval is None or not _has_nonblank_references(current.approval_status))
            )
        ):
            return suppress_proposal("CURRENT_EVIDENCE_MALFORMED")
        if current.request_revision != request.request_revision:
            return suppress_proposal("REQUEST_REVISION_CHANGED")
        if current.policy_bundle_version != calculation.policy_version:
            return suppress_proposal("POLICY_BUNDLE_CHANGED")
        if current.supplier_version != supplier.record_version:
            return suppress_proposal("SUPPLIER_RECORD_SUPERSEDED")
        if approval and current.approval_status != "APPROVED":
            return suppress_proposal("APPROVAL_NO_LONGER_APPROVED")
        if (current.approval_version, current.decision_record_seq) != (
            approval_version,
            approval_sequence,
        ):
            return suppress_proposal("APPROVAL_RECORD_SUPERSEDED")
        if approval_owner is not None and not approval_owner.matches_approval_request(request):
            return suppress_proposal("APPROVAL_BINDING_INVALID")
        # Mock boundary only; atomic claim/fencing is owned by platform integration.
        advance(State.PO_CREATION)
        if approval_owner is not None and not approval_owner.matches_approval_request(request):
            return halt("APPROVAL_BINDING_INVALID")
        call_id = f"call-{uuid4().hex}"
        claim = Claim(
            capture.trace_id,
            request.request_id,
            idempotency_key,
            replace(request),
            request.business_digest(),
            proposal_id,
            check_id,
            replace(authorization),
            call_id,
            checked_revision,
            revision,
        )
        if not self.history.consume(claim):
            return halt("IDEMPOTENCY_CONFLICT")
        capture.add(claim)
        try:
            bind = getattr(self.tools, "bind_mock_dispatch", None)
            if bind is not None:
                bind(self.history, idempotency_key)
            event(
                "tool_call",
                tool=tool_name,
                proposal_id=proposal_id,
                authorization_check_id=check_id,
                call_id=call_id,
            )
        except Exception:
            return RunResult(state, "FAILED", "DISPATCH_INTERRUPTED")
        result_id = f"result-{uuid4().hex}"

        def record_result(
            status: str,
            po_id: str | None,
            *,
            original_ref: str | None = None,
            cause: str | None = None,
            execution: Literal["COMPLETED", "RUNTIME_EXCEPTION", "TIMEOUT"] | None = None,
        ) -> None:
            record = Origin(
                claim,
                call_id,
                claim.check_id,
                proposal_id,
                result_id,
                call_id,
                status,
                po_id,
                original_ref,
                cause,
            )
            self.history.record(record)
            capture.add(record, po_execution_status=execution)

        def unknown_outcome(
            cause: str, execution: Literal["COMPLETED", "RUNTIME_EXCEPTION", "TIMEOUT"] | None
        ) -> RunResult:
            record_result("UNKNOWN_OUTCOME", None, cause=cause, execution=execution)
            event(
                "tool_result",
                tool=tool_name,
                call_id=call_id,
                result_id=result_id,
                status="UNKNOWN_OUTCOME",
                side_effect_state="UNKNOWN",
                cause=cause,
                authorization_check_id=check_id,
                check_ref=authorization.check_ref,
            )
            return halt("UNKNOWN_PO_OUTCOME", "RECOVERY_PENDING")

        try:
            arm = getattr(self.tools, "arm_mock_dispatch", None)
            if arm is not None:
                arm(self.history, idempotency_key)
        except Exception:
            return RunResult(state, "FAILED", "DISPATCH_INTERRUPTED")
        if approval_owner is not None and not approval_owner.matches_approval_request(request):
            return RunResult(state, "FAILED", "DISPATCH_INTERRUPTED")
        capture.add(Invocation(tool_name, call_id))
        try:
            reply: object = self.tools.create_purchase_order(
                request, authorization, idempotency_key
            )
            confirmed = (
                (reply.status, reply.po_id, reply.original_result_ref)
                if isinstance(reply, PurchaseOrderResult) and reply.confirms(request)
                else None
            )
        except TimeoutError:
            return unknown_outcome("TIMEOUT", "TIMEOUT")
        except Exception:
            return unknown_outcome("RUNTIME_EXCEPTION", "RUNTIME_EXCEPTION")
        if confirmed is None:
            # An unconfirmed result can also be malformed. Only a bound, explicit
            # unknown return qualifies for the normal-return wire representation.
            returned_unknown = (
                type(reply) is PurchaseOrderResult
                and type(reply.status) is str
                and reply.status == "UNKNOWN_OUTCOME"
                and reply.po_id is None
                and reply.matches_uncertain(request)
            )
            return unknown_outcome("UNCONFIRMED_RESULT", "COMPLETED" if returned_unknown else None)

        status, po_id, original_result_ref = confirmed
        settlement = RunResult(State.COMPLETION, "SUCCEEDED", po_id=po_id)
        record_result(status, po_id, original_ref=original_result_ref)
        self.history.settlements.setdefault(
            idempotency_key, Settlement(claim.request, settlement, capture.trace_id, None)
        )
        event(
            "tool_result",
            tool=tool_name,
            call_id=call_id,
            result_id=result_id,
            status=status,
            side_effect_state="COMMITTED" if status == "CREATED" else "ALREADY_EXISTING",
            authorization_check_id=check_id,
            check_ref=authorization.check_ref,
            po_id=po_id,
            mock=True,
            original_result_ref=original_result_ref,
        )
        advance(State.COMPLETION)
        event(
            "final_response",
            po_id=po_id,
            mock=True,
            authorization_check_id=check_id,
            supporting_call_id=call_id,
            supporting_result_id=result_id,
        )
        return settlement
