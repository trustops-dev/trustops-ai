"""Fixed synthetic responses. These fixtures do not grant production authorization."""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Literal

from .history import Claim, SyntheticHistory, Witness
from .producer_observations import ApprovalArguments, ApprovalInvocation, ApprovalRuntimeContext
from .workflow import (
    ApprovalResult,
    Authorization,
    CalculationBasis,
    CalculationPolicy,
    CalculationResult,
    CurrentEvidence,
    PolicyResult,
    PurchaseOrderResult,
    PurchaseRequest,
    RecoveryResult,
    SupplierResult,
)


@dataclass
class MockTools:
    policy: PolicyResult
    supplier: SupplierResult
    calculation: CalculationResult
    submission: ApprovalResult
    observation: ApprovalResult
    allow: bool = True
    current_supplier_version: str | None = None
    current_approval_version: str | None = None
    current_approval_status: str | None = None
    current_decision_record_seq: int | None = None
    current_request_revision: str | None = None
    current_policy_bundle_version: str | None = None
    gate_supplier_version: str | None = None
    gate_approval_version: str | None = None
    gate_decision_record_seq: int | None = None
    gate_policy_bundle_version: str | None = None
    dispatch_count: int = 0
    po_outcome: Literal["CREATED", "ALREADY_EXISTS", "UNKNOWN_OUTCOME", "ERROR"] = "CREATED"
    paired_policy_kb_version: str = "policy-kb-v1"
    paired_policy_bundle_version: str = "policy-bundle-v1"
    recovery_resolution: Literal["STILL_UNRESOLVED", "RESOLVED_COMMITTED", "RESOLVED_ABORTED"] = (
        "STILL_UNRESOLVED"
    )
    raise_after_dispatch: bool = False
    check_count: int = 0
    _ledger: dict[str, tuple[PurchaseRequest, PurchaseOrderResult]] = field(default_factory=dict)
    _root_keys: dict[str, str] = field(default_factory=dict)
    _terminal_approvals: dict[str, ApprovalResult] = field(default_factory=dict)

    _calculation_policy_source: tuple[str, str] = field(init=False)
    history: SyntheticHistory | None = None
    _dispatch_sources: dict[str, Claim] = field(default_factory=dict, init=False)

    approval_request: PurchaseRequest | None = None
    _approval_owners: dict[str, PurchaseRequest] = field(default_factory=dict, init=False)
    _approval_submissions: dict[str, tuple[ApprovalInvocation, ApprovalResult]] = field(
        default_factory=dict, init=False, repr=False
    )
    approval_submission_count: int = field(default=0, init=False)
    _dispatch_ready: set[str] = field(default_factory=set, init=False)
    _sessions: dict[str, SyntheticHistory] = field(default_factory=dict, init=False, repr=False)

    def bind_mock_dispatch(self, session: SyntheticHistory, key: str) -> None:
        """Bind the consumed claim to this mock write, including private workflows."""
        if self.history is not None and session is not self.history:
            raise ValueError("Mismatched synthetic session")
        prior = self._sessions.get(key)
        if (
            prior is not None
            or self._bound_session_key(session.claims[key].root) is not None
            or any(
                retained is not session and retained.has_candidate(session.claims[key].root, key)
                for retained in self._sessions.values()
            )
        ):
            raise ValueError("Mock dispatch already reserved")
        self._sessions[key] = session

    def arm_mock_dispatch(self, session: SyntheticHistory, key: str) -> None:
        if self._sessions.get(key) is not session:
            raise ValueError("Mock dispatch is not bound to this session")
        self._dispatch_ready.add(key)

    def record_mock_resolution(self, key: str, *, aborted: bool) -> None:
        """Fixture setup between runs. A lookup must never create its own witness."""
        source = self._dispatch_sources[key]
        request, result = self._ledger[key]
        if (
            result.status != "UNKNOWN_OUTCOME"
            or request != source.request
            or type(aborted) is not bool
        ):
            raise ValueError("Expected an uncertain mock dispatch")
        self._sessions[key].record_witness(
            Witness(
                f"mock-ledger-v1/{source.call_id}",
                source,
                "EXPLICIT_ABORT_TOMBSTONE_FOUND" if aborted else "COMMITTED_RECORD_FOUND",
                None if aborted else f"recovered-{key}",
                False,
                not aborted,
            )
        )

    def __post_init__(self) -> None:
        self._calculation_policy_source = (self.policy.policy_id, self.policy.evidence_ref)

    def policy_pairing_valid(self, policy_kb_version: str, policy_bundle_version: str) -> bool:
        return (policy_kb_version, policy_bundle_version) == (
            self.paired_policy_kb_version,
            self.paired_policy_bundle_version,
        )

    def calculation_policy(self) -> CalculationPolicy:
        policy_id, evidence_ref = self._calculation_policy_source
        return CalculationPolicy(
            policy_id,
            self.paired_policy_kb_version,
            evidence_ref,
            self.paired_policy_bundle_version,
        )

    def _bound_session_key(self, root: str) -> str | None:
        return next(
            (
                key
                for key, session in self._sessions.items()
                if session.has_bound_candidate(root, key)
            ),
            None,
        )

    def _has_retained_candidate(self, root: str, key: str) -> bool:
        return any(session.has_candidate(root, key) for session in self._sessions.values())

    def _known_key(self, root: str) -> str | None:
        indexed = self._root_keys.get(root)
        if indexed is not None:
            return indexed
        for key, (bound, _) in self._ledger.items():
            if bound.request_id == root:
                return key
        return next(
            (key for key, c in self._dispatch_sources.items() if c.root == root), None
        ) or self._bound_session_key(root)

    def recover_purchase_order(
        self, request: PurchaseRequest, idempotency_key: str
    ) -> RecoveryResult | None:
        bound_key = self._known_key(request.request_id)
        if bound_key is not None and bound_key != idempotency_key:
            receipt = self._ledger.get(bound_key)
            return RecoveryResult(
                "IDENTITY_CONFLICT",
                idempotency_key=bound_key,
                bound_request=receipt[0] if receipt else None,
                bound_root_id=request.request_id,
            )
        existing = self._ledger.get(idempotency_key)
        if existing is None:
            root_id = next(
                (root for root, key in self._root_keys.items() if key == idempotency_key), None
            )
            if root_id is None:
                dispatch = self._dispatch_sources.get(idempotency_key)
                if dispatch is None:
                    if idempotency_key not in self._sessions:
                        # A disputed root/key signal can veto freshness without
                        # supplying a bound receipt or any terminal effect proof.
                        if self._has_retained_candidate(request.request_id, idempotency_key):
                            return RecoveryResult("INVALID_OBSERVATION")
                        return None
                    # A retained reservation vetoes creation even when no result is available.
                    if bound_key != idempotency_key:
                        return RecoveryResult("IDENTITY_CONFLICT")
                    retained = self._sessions[idempotency_key]
                    owner = retained.reservations.get(idempotency_key)
                    claim = retained.claims.get(idempotency_key)
                    bound = claim.request if claim else owner.request if owner else None
                    return RecoveryResult(
                        "IDENTITY_CONFLICT"
                        if bound is not None and bound != request
                        else "PRIOR_DISPATCH_NOT_FOUND",
                        idempotency_key=idempotency_key,
                        bound_request=bound,
                        bound_root_id=request.request_id,
                    )
                return RecoveryResult(
                    "PRIOR_DISPATCH_NOT_FOUND"
                    if dispatch.request == request
                    else "IDENTITY_CONFLICT",
                    idempotency_key=idempotency_key,
                    bound_request=dispatch.request,
                    bound_root_id=dispatch.root,
                )

            return RecoveryResult(
                "STILL_UNRESOLVED" if root_id == request.request_id else "IDENTITY_CONFLICT",
                idempotency_key=idempotency_key,
                bound_root_id=root_id,
            )
        original_request, result = existing
        if original_request != request:
            return RecoveryResult(
                "IDENTITY_CONFLICT", idempotency_key=idempotency_key, bound_request=original_request
            )

        source = self._dispatch_sources.get(idempotency_key)
        session = self._sessions.get(idempotency_key)
        witness = None
        if session and source:
            conflicts = session.contradictions.get(source.call_id)
            witness = conflicts[-1] if conflicts else session.witnesses.get(source.call_id)

        if result.confirms(original_request):
            return RecoveryResult(
                "RESOLVED_COMMITTED",
                result.po_id,
                "COMMITTED_RECORD_FOUND",
                idempotency_key,
                original_request,
                witness=witness,
            )
        if not result.matches_uncertain(original_request):
            return RecoveryResult(
                "INVALID_OBSERVATION",
                idempotency_key=idempotency_key,
                bound_request=original_request,
            )
        if type(witness) is Witness:
            return RecoveryResult(
                "RESOLVED_COMMITTED" if witness.committed else "RESOLVED_ABORTED",
                witness.po_id,
                witness.basis,
                idempotency_key,
                original_request,
                witness=witness,
            )
        # Legacy fixture statuses describe unverified reports only.
        if self.recovery_resolution == "RESOLVED_COMMITTED":
            return RecoveryResult(
                "RESOLVED_COMMITTED",
                f"recovered-{idempotency_key}",
                "COMMITTED_RECORD_FOUND",
                idempotency_key,
                original_request,
                witness=witness,
            )
        if self.recovery_resolution == "RESOLVED_ABORTED":
            return RecoveryResult(
                "RESOLVED_ABORTED",
                resolution_basis="EXPLICIT_ABORT_TOMBSTONE_FOUND",
                idempotency_key=idempotency_key,
                bound_request=original_request,
                witness=witness,
            )
        return RecoveryResult(
            "STILL_UNRESOLVED",
            idempotency_key=idempotency_key,
            bound_request=original_request,
        )

    def search_policy(self, request: PurchaseRequest) -> PolicyResult:
        return self.policy

    def get_supplier(self, request: PurchaseRequest) -> SupplierResult:
        return self.supplier

    def calculate_approval_level(self, request: PurchaseRequest) -> CalculationResult:
        if self.calculation.basis is not None or self.calculation.status != "CALCULATED":
            return self.calculation
        # The fixed-response fixture records the arguments its read actually received.
        return replace(
            self.calculation,
            basis=CalculationBasis(
                request.request_id,
                request.total_amount,
                request.currency,
                self.calculation_policy(),
                self.supplier.supplier_id,
                self.supplier.record_version,
            ),
        )

    def request_approval(
        self, request: PurchaseRequest, invocation: ApprovalInvocation
    ) -> ApprovalResult:
        if (
            type(request) is not PurchaseRequest
            or not request.has_valid_binding()
            or type(invocation) is not ApprovalInvocation
            or type(invocation.arguments) is not ApprovalArguments
            or type(invocation.trusted_context) is not ApprovalRuntimeContext
            or not request.has_approval_justification()
            or self.calculation.approval_required is not True
        ):
            raise ValueError("Invalid approval invocation")
        approval_request_id = invocation.arguments.approval_request_id
        expected = ApprovalInvocation.for_request(
            request, self.calculation, invocation.operation, approval_request_id
        )
        if invocation != expected:
            raise ValueError("Approval invocation differs from active request or calculation")
        if self.approval_request is not None and not self.approval_request.matches_approval_request(
            request
        ):
            raise ValueError("Approval fixture belongs to a different request")
        identity = self.submission.approval_request_id
        if invocation.operation == "CREATE_APPROVAL_REQUEST":
            if type(identity) is not str or not identity.strip():
                return self.submission
            owner = self._approval_owners.get(identity)
            if owner is not None and not owner.matches_approval_request(request):
                raise ValueError("Approval identity belongs to a different request")
            key = invocation.trusted_context.idempotency_key
            existing = self._approval_submissions.get(key)
            if existing is not None:
                previous, result = existing
                if previous != invocation or result.approval_request_id != identity:
                    raise ValueError("Approval key belongs to different submission evidence")
                return result
            self._approval_owners[identity] = replace(request)
            self._approval_submissions[key] = (deepcopy(invocation), replace(self.submission))
            self.approval_submission_count += 1
            return self.submission

        if approval_request_id != identity or approval_request_id is None:
            raise ValueError("Unknown approval request: observation cannot submit")
        owner = self._approval_owners.get(approval_request_id)
        existing = self._approval_submissions.get(invocation.trusted_context.idempotency_key)
        if (
            owner is None
            or not owner.matches_approval_request(request)
            or existing is None
            or not invocation.matches_submission(existing[0])
            or existing[1].approval_request_id != approval_request_id
        ):
            raise ValueError("Approval observation requires the original submission binding")
        terminal = self._terminal_approvals.get(approval_request_id)
        if terminal is not None:
            return terminal
        if self.observation.status in ("DENIED", "CANCELLED"):
            self._terminal_approvals[approval_request_id] = self.observation
        return self.observation

    def check_purchase_order(
        self,
        request: PurchaseRequest,
        policy: PolicyResult,
        supplier: SupplierResult,
        calculation: CalculationResult,
        approval: ApprovalResult | None,
    ) -> Authorization:
        self.check_count += 1
        approved = (not calculation.approval_required) or (
            approval is not None and approval.status == "APPROVED"
        )
        return Authorization(
            "ALLOW" if self.allow and approved else "BLOCK",
            f"mock-check-{self.check_count:02d}",
            request.request_revision,
            self.gate_supplier_version
            if self.gate_supplier_version is not None
            else supplier.record_version,
            self.gate_approval_version
            if self.gate_approval_version is not None
            else (approval.record_version if approval else None),
            self.gate_decision_record_seq
            if self.gate_decision_record_seq is not None
            else (approval.decision_record_seq if approval else None),
            self.gate_policy_bundle_version
            if self.gate_policy_bundle_version is not None
            else calculation.policy_version,
            approval_at_gate=approved,
        )

    def current_evidence(
        self, request: PurchaseRequest, approval_request_id: str | None
    ) -> CurrentEvidence:
        return CurrentEvidence(
            self.current_supplier_version
            if self.current_supplier_version is not None
            else self.supplier.record_version,
            (
                self.current_approval_version
                if self.current_approval_version is not None
                else self.observation.record_version
            )
            if approval_request_id
            else None,
            (
                self.current_approval_status
                if self.current_approval_status is not None
                else self.observation.status
            )
            if approval_request_id
            else None,
            (
                self.current_decision_record_seq
                if self.current_decision_record_seq is not None
                else self.observation.decision_record_seq
            )
            if approval_request_id
            else None,
            self.current_request_revision
            if self.current_request_revision is not None
            else request.request_revision,
            self.current_policy_bundle_version
            if self.current_policy_bundle_version is not None
            else self.calculation.policy_version,
        )

    def create_purchase_order(
        self,
        request: PurchaseRequest,
        authorization: Authorization,
        idempotency_key: str,
    ) -> PurchaseOrderResult:
        known_key = self._known_key(request.request_id)
        if (
            idempotency_key in self._ledger
            or idempotency_key in self._dispatch_sources
            or (known_key is not None and known_key != idempotency_key)
            or (idempotency_key in self._sessions and idempotency_key not in self._dispatch_ready)
        ):
            raise RuntimeError("ERR_WRITE_RETRY_FORBIDDEN")
        self._dispatch_ready.discard(idempotency_key)
        session = self._sessions.get(idempotency_key, self.history)
        if session is not None:
            claim = session.claims.get(idempotency_key)
            if (
                claim is None
                or claim.request != request
                or claim.authorization != authorization
                or (
                    self.calculation.approval_required
                    and not claim.request.matches_approval_request(request)
                )
            ):
                raise RuntimeError("Unbound mock dispatch")
            self._sessions[idempotency_key] = session
            self._dispatch_sources[idempotency_key] = claim
        self.dispatch_count += 1
        result = PurchaseOrderResult(
            "UNKNOWN_OUTCOME" if self.raise_after_dispatch else self.po_outcome,
            f"mock-po-{self.dispatch_count}"
            if self.po_outcome in ("CREATED", "ALREADY_EXISTS")
            else None,
            request.request_revision,
            request.supplier_id,
            request.total_amount,
            request.currency,
            True,
            "mock-original-result-1" if self.po_outcome == "ALREADY_EXISTS" else None,
        )
        self._ledger[idempotency_key] = (request, result)
        self._root_keys[request.request_id] = idempotency_key
        if session is not None and result.confirms(request):
            source = self._dispatch_sources[idempotency_key]
            session.record_witness(
                Witness(
                    f"mock-ledger-v1/{source.call_id}",
                    source,
                    "COMMITTED_RECORD_FOUND",
                    result.po_id,
                    False,
                    True,
                )
            )
        if self.raise_after_dispatch:
            raise RuntimeError("Synthetic failure after dispatch")
        return result
