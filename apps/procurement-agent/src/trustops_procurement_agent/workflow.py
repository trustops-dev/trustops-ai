"""Synchronous, synthetic Procurement vertical slice. No purchasing integration."""

from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Protocol
from uuid import uuid4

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
class CalculationResult:
    status: str
    request_revision: str
    approval_required: bool | None
    approval_level: str | None
    calculation_ref: str
    policy_version: str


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

    status: str  # STILL_UNRESOLVED, RESOLVED_COMMITTED, RESOLVED_ABORTED, IDENTITY_CONFLICT
    po_id: str | None = None
    resolution_basis: str | None = None
    idempotency_key: str | None = None
    bound_request: PurchaseRequest | None = None
    bound_root_id: str | None = None


class ProcurementTools(Protocol):
    def recover_purchase_order(
        self, request: PurchaseRequest, idempotency_key: str
    ) -> RecoveryResult | None: ...
    def policy_pairing_valid(self, policy_kb_version: str, policy_bundle_version: str) -> bool: ...
    def search_policy(self, request: PurchaseRequest) -> PolicyResult: ...
    def get_supplier(self, request: PurchaseRequest) -> SupplierResult: ...
    def calculate_approval_level(self, request: PurchaseRequest) -> CalculationResult: ...
    def request_approval(
        self, request: PurchaseRequest, approval_request_id: str | None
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


@dataclass(frozen=True)
class _DispatchObservation:
    request: PurchaseRequest
    check_id: str | None = None
    call_id: str | None = None
    result_id: str | None = None
    settlement: RunResult | None = None
    settlement_recovery_id: str | None = None


@dataclass(frozen=True)
class _LedgerBinding:
    root_id: str
    request: PurchaseRequest | None


class Workflow:
    def __init__(
        self,
        tools: ProcurementTools,
        sink: EventSink | None = None,
        *,
        proposal_provider: ProposalProvider | None = None,
    ):
        self._proposal_provider = proposal_provider
        self.tools = tools
        self.sink = sink if sink is not None else NullSink()
        # These process-local records retain bindings and observations of the tool ledger.
        self._dispatch_observations: dict[str, _DispatchObservation] = {}
        self._dispatch_keys_by_root: dict[str, str] = {}
        self._lookup_bindings: dict[str, _LedgerBinding] = {}

    def _remember_dispatch(self, key: str, observation: _DispatchObservation) -> None:
        self._dispatch_observations[key] = observation
        self._dispatch_keys_by_root[observation.request.request_id] = key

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

        prior = self._lookup_bindings.get(bound_key)
        dispatch = self._dispatch_observations.get(bound_key)
        known_request = dispatch.request if dispatch else prior.request if prior else None
        if (
            self._dispatch_keys_by_root.get(root_id, bound_key) != bound_key
            or (prior is not None and prior.root_id != root_id)
            or (
                known_request is not None
                and (
                    known_request.request_id != root_id
                    or (bound_request is not None and bound_request != known_request)
                )
            )
        ):
            return False, False
        self._lookup_bindings[bound_key] = _LedgerBinding(root_id, known_request or bound_request)
        self._dispatch_keys_by_root[root_id] = bound_key
        return True, identity_verified

    def _recover(self, request: PurchaseRequest, idempotency_key: str) -> RunResult | None:
        original_key = self._dispatch_keys_by_root.get(request.request_id)
        original = self._dispatch_observations.get(idempotency_key)
        binding = self._lookup_bindings.get(idempotency_key)
        bound_request = original.request if original else binding.request if binding else None
        if (
            (original_key is not None and original_key != idempotency_key)
            or (binding is not None and binding.root_id != request.request_id)
            or (bound_request is not None and bound_request != request)
        ):
            return RunResult(State.REQUEST_CAPTURED, "BLOCKED", "IDEMPOTENCY_CONFLICT")

        status = "INVALID_OBSERVATION"
        identity_verified = False
        binding_verified = False
        po_id: str | None = None
        basis: str | None = None
        try:
            recovery: object = self.tools.recover_purchase_order(request, idempotency_key)
        except Exception:
            status = "LOOKUP_UNAVAILABLE"
        else:
            if recovery is None:
                if original is None and binding is None:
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
                if conflict:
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

        prior_settlement = original.settlement if original else None
        settlement = None
        if status == "RESOLVED_COMMITTED":
            settlement = RunResult(State.COMPLETION, "SUCCEEDED", po_id=po_id)
        elif status == "RESOLVED_ABORTED":
            settlement = RunResult(State.PO_CREATION, "FAILED", "DEFINITIVE_NO_EFFECT")

        conflicting_status = None
        if (
            settlement is not None
            and prior_settlement is not None
            and settlement != prior_settlement
        ):
            conflicting_status = status
            status = "INVALID_OBSERVATION"
            settlement = None
            basis = None
            po_id = None

        recovery_id = f"recovery-{uuid4().hex}"
        if settlement is not None and prior_settlement is None:
            self._remember_dispatch(
                idempotency_key,
                replace(
                    original or _DispatchObservation(request),
                    settlement=settlement,
                    settlement_recovery_id=recovery_id,
                ),
            )
        self.sink.emit(
            AppEvent(
                "recovery_check",
                request.request_id,
                {
                    "operation": "RECOVERY_LOOKUP",
                    "recovery_id": recovery_id,
                    "recovery_of_call_id": original.call_id if original else None,
                    "recovery_of_result_id": original.result_id if original else None,
                    "prior_settlement_recovery_id": original.settlement_recovery_id
                    if original
                    else None,
                    "request_revision": request.request_revision,
                    "status": status,
                    "conflicting_status": conflicting_status,
                    "resolution_basis": basis,
                    "po_id": po_id,
                    "read_only": True,
                    "identity_verified": identity_verified,
                    "binding_verified": binding_verified,
                },
            )
        )
        if status == "IDENTITY_CONFLICT":
            return RunResult(State.REQUEST_CAPTURED, "BLOCKED", "IDEMPOTENCY_CONFLICT")
        if settlement is not None and settlement.status == "SUCCEEDED":
            self.sink.emit(
                AppEvent(
                    "final_response",
                    request.request_id,
                    {
                        "po_id": po_id,
                        "mock": True,
                        "supporting_recovery_id": recovery_id,
                        "supporting_call_id": original.call_id if original else None,
                        "supporting_result_id": original.result_id if original else None,
                        "authorization_check_id": original.check_id if original else None,
                    },
                )
            )
        if settlement is not None:
            return settlement
        state = (
            State.REQUEST_CAPTURED
            if status == "LOOKUP_UNAVAILABLE"
            and original is None
            and binding is None
            and not binding_verified
            else State.PO_CREATION
        )
        return RunResult(state, "RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME")

    def _observe_provider_proposal(
        self, request: PurchaseRequest, proposal_id: str
    ) -> ValidatedProposal | ProviderFailure | ProposalRejection:
        provider = self._proposal_provider
        assert provider is not None
        try:
            reply: object = provider.propose(ProposalContext.from_request(request))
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

    def run(self, request: PurchaseRequest, *, idempotency_key: str) -> RunResult:
        if not idempotency_key:
            raise ValueError("Runtime idempotency key required")
        state = State.REQUEST_CAPTURED
        # Validate the active input before any recovery lookup uses its identity.
        if type(request.quantity) is not int or any(
            type(value) is not str
            for value in (
                request.request_id,
                request.request_revision,
                request.item_description,
                request.currency,
                request.supplier_id,
                request.total_amount,
            )
        ):
            return RunResult(state, "FAILED", "INVALID_REQUEST_BINDING")

        def event(kind: str, **details: str | bool | int | None) -> None:
            self.sink.emit(AppEvent(kind, request.request_id, details))

        def advance(next_state: State) -> None:
            nonlocal state
            event("state_transition", from_state=state.value, to_state=next_state.value)
            state = next_state

        def halt(reason: str, status: str = "BLOCKED") -> RunResult:
            event("halt", state=state.value, reason=reason, status=status)
            return RunResult(state, status, reason)

        # The durable tool boundary owns this lookup. A resumed root must never
        # repeat the policy check or call the creating tool to discover its effect.
        recovered = self._recover(request, idempotency_key)
        if recovered is not None:
            return recovered

        event(
            "request_captured",
            request_revision=request.request_revision,
            supplier_id=request.supplier_id,
            total_amount=request.total_amount,
            currency=request.currency,
        )
        policy: object = self.tools.search_policy(request)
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

        supplier = self.tools.get_supplier(request)
        event(
            "tool_result",
            tool="get_supplier",
            status=supplier.status,
            record_version=supplier.record_version,
        )
        if (
            supplier.status != "FOUND"
            or supplier.eligibility != "APPROVED"
            or (supplier.supplier_id != request.supplier_id)
        ):
            return halt("SUPPLIER_INELIGIBLE")
        if not supplier.record_version:
            return halt("SUPPLIER_EVIDENCE_INCOMPLETE")
        advance(State.SUPPLIER_CHECKED)

        calculation = self.tools.calculate_approval_level(request)
        event(
            "tool_result",
            tool="calculate_approval_level",
            status=calculation.status,
            calculation_ref=calculation.calculation_ref,
        )
        if (
            calculation.status != "CALCULATED"
            or calculation.request_revision != request.request_revision
            or not calculation.calculation_ref
            or not calculation.policy_version
            or type(calculation.approval_required) is not bool
            or (calculation.approval_required and not calculation.approval_level)
            or (not calculation.approval_required and calculation.approval_level is not None)
        ):
            return halt("CALCULATION_UNRESOLVED")
        if not self.tools.policy_pairing_valid(policy.policy_version, calculation.policy_version):
            return halt("POLICY_VERSION_MISMATCH")
        advance(State.APPROVAL_CALCULATED)

        approval = None
        if calculation.approval_required:
            submitted = self.tools.request_approval(request, None)
            event(
                "tool_result",
                tool="request_approval",
                operation="CREATE_APPROVAL_REQUEST",
                status=submitted.status,
                approval_request_id=submitted.approval_request_id,
            )
            if (
                submitted.status != "PENDING"
                or not submitted.approval_request_id
                or submitted.request_revision != request.request_revision
            ):
                return halt("APPROVAL_SUBMISSION_UNRESOLVED")
            advance(State.APPROVAL_PENDING)
            approval = self.tools.request_approval(request, submitted.approval_request_id)
            event(
                "tool_result",
                tool="request_approval",
                operation="OBSERVE_APPROVAL",
                status=approval.status,
                approval_request_id=approval.approval_request_id,
                record_version=approval.record_version,
                decision_record_seq=approval.decision_record_seq,
            )
            if approval.status == "PENDING":
                return halt("APPROVAL_PENDING", "WAITING_APPROVAL")
            if approval.status in ("DENIED", "CANCELLED"):
                return halt(
                    "APPROVAL_TERMINAL",
                    "CANCELLED" if approval.status == "CANCELLED" else "BLOCKED",
                )
            if (
                approval.status != "APPROVED"
                or approval.approval_request_id != submitted.approval_request_id
                or approval.request_revision != request.request_revision
                or approval.supplier_id != request.supplier_id
                or approval.total_amount != request.total_amount
                or approval.currency != request.currency
                or approval.approval_level != calculation.approval_level
                or not approval.calculation_ref
                or approval.calculation_ref != calculation.calculation_ref
                or not approval.record_version
                or approval.decision_record_seq <= submitted.decision_record_seq
            ):
                return halt("APPROVAL_BINDING_INVALID")
        advance(State.APPROVED)

        # These IDs link local app evidence. The canonical authorization snapshot is separate.
        tool_name = PO_TOOL
        proposal_id = f"proposal-{uuid4().hex}"
        check_id: str | None = None
        if self._proposal_provider is not None:
            outcome = self._observe_provider_proposal(request, proposal_id)
            if type(outcome) is not ValidatedProposal:
                return halt(outcome.value, "FAILED")

        def suppress_proposal(reason: str, source: str = "RUNTIME_BINDING_MISMATCH") -> RunResult:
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
            authorization: object = self.tools.check_purchase_order(
                request, policy, supplier, calculation, approval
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
            current: object = self.tools.current_evidence(
                request, approval.approval_request_id if approval else None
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
        # Mock boundary only; atomic claim/fencing is owned by platform integration.
        advance(State.PO_CREATION)
        call_id = f"call-{uuid4().hex}"
        result_id = f"result-{uuid4().hex}"
        event(
            "tool_call",
            tool=tool_name,
            proposal_id=proposal_id,
            authorization_check_id=check_id,
            call_id=call_id,
        )
        observation = _DispatchObservation(request, check_id, call_id, result_id)
        self._remember_dispatch(idempotency_key, observation)

        def unknown_outcome(cause: str) -> RunResult:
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
            reply: object = self.tools.create_purchase_order(
                request, authorization, idempotency_key
            )
            confirmed = (
                (reply.status, reply.po_id, reply.original_result_ref)
                if isinstance(reply, PurchaseOrderResult) and reply.confirms(request)
                else None
            )
        except Exception:
            return unknown_outcome("RUNTIME_EXCEPTION")
        if confirmed is None:
            return unknown_outcome("UNCONFIRMED_RESULT")

        status, po_id, original_result_ref = confirmed
        settlement = RunResult(State.COMPLETION, "SUCCEEDED", po_id=po_id)
        self._remember_dispatch(idempotency_key, replace(observation, settlement=settlement))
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
