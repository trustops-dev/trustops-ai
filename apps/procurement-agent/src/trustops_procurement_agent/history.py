"""Bounded, sequential mock session. No persistence or operative authorization."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .producer_observations import ApprovalInvocation
    from .workflow import ApprovalResult, Authorization, PurchaseRequest, RecoveryResult, RunResult


def digest(payload: dict[str, str | int]) -> str:
    return sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Claim:
    trace_id: str
    root: str
    key: str
    request: PurchaseRequest
    payload_digest: str
    proposal_id: str
    check_id: str
    authorization: Authorization
    call_id: str
    checked_revision: int
    dispatch_revision: int
    verification: str = field(default="STUB_UNVERIFIED", init=False)
    currentness_verified: bool = field(default=False, init=False)
    currentness_verified_at_consumption: bool = field(default=False, init=False)

    @property
    def claim_id(self) -> str:
        return f"dclaim_{self.root}"


@dataclass(frozen=True)
class Origin:
    """Finalized only after the creating invocation and its result were observed."""

    claim: Claim
    call_id: str
    authorization_id: str
    proposal_id: str
    result_id: str
    result_of: str
    status: str
    po_id: str | None
    original_result_ref: str | None = None
    cause: str | None = None


@dataclass(frozen=True)
class Witness:
    """The mock ledger's own dispatch binding and observed resolution."""

    reference: str
    claim: Claim
    basis: str
    po_id: str | None
    in_flight: bool
    committed: bool

    def supports(self, origin: Origin, receipt: RecoveryResult) -> bool:
        if (
            type(self.reference) is not str
            or self.reference != f"mock-ledger-v1/{origin.call_id}"
            or self.claim != origin.claim
            or self.basis != receipt.resolution_basis
            or self.in_flight is not False
            or self.po_id != receipt.po_id
        ):
            return False
        if self.basis == "EXPLICIT_ABORT_TOMBSTONE_FOUND":
            return (
                self.committed is False
                and self.po_id is None
                and origin.status == "UNKNOWN_OUTCOME"
            )
        return (
            self.basis == "COMMITTED_RECORD_FOUND"
            and self.committed is True
            and type(self.po_id) is str
            and bool(self.po_id.strip())
            and (origin.po_id is None or origin.po_id == self.po_id)
        )


@dataclass(frozen=True)
class Settlement:
    request: PurchaseRequest
    result: RunResult
    trace_id: str
    recovery_id: str | None


@dataclass(frozen=True)
class Ownership:
    root_id: str
    request: PurchaseRequest | None


@dataclass
class SyntheticHistory:
    """Share explicitly across workflows in a single synthetic test session.

    The consumption fence survives missing evidence. Only the original, observed
    records can prove a result. The lookup view may be incomplete or ambiguous.
    """

    # A reservation does not prove a result. Retain it across port and workflow changes.
    reservations: dict[str, Ownership] = field(default_factory=dict, init=False)
    approvals: dict[str, PurchaseRequest] = field(default_factory=dict, init=False)
    approval_attempts: dict[str, tuple[ApprovalInvocation, ApprovalResult | None]] = field(
        default_factory=dict, init=False, repr=False
    )
    contradictions: dict[str, list[Witness]] = field(default_factory=dict, init=False)
    claims: dict[str, Claim] = field(default_factory=dict, init=False)
    roots: dict[str, str] = field(default_factory=dict, init=False)
    records: list[Origin] = field(default_factory=list, init=False)
    witnesses: dict[str, Witness] = field(default_factory=dict, init=False)
    settlements: dict[str, Settlement] = field(default_factory=dict, init=False)
    _originals: dict[tuple[str, str], Origin] = field(default_factory=dict, init=False, repr=False)
    available: bool = True

    def consume(self, claim: Claim) -> bool:
        if not self.available or self.has_candidate(claim.root, claim.key):
            return False
        self.reservations[claim.key] = Ownership(claim.root, claim.request)
        self.claims[claim.key] = claim
        self.roots[claim.root] = claim.key
        return True

    def record(self, origin: Origin) -> None:
        claim = origin.claim
        self._originals.setdefault((claim.trace_id, claim.call_id), deepcopy(origin))
        self.records.append(origin)

    def _ownership_bindings(self) -> Iterator[tuple[str, str]]:
        """Yield retained root/key evidence without judging settlement validity."""
        yield from self.roots.items()
        for key, reservation in self.reservations.items():
            yield reservation.root_id, key
        for key, settlement in self.settlements.items():
            yield settlement.request.request_id, key

        # Keep the claim index key as a veto even if its embedded identity disagrees.
        for key, claim in self.claims.items():
            if type(claim) is Claim:
                yield claim.root, key
            else:
                yield "", key
        sources = (
            *self.claims.values(),
            *(record.claim for record in self.records if type(record) is Origin),
            *(record.claim for record in self._originals.values()),
            *(witness.claim for witness in self.witnesses.values() if type(witness) is Witness),
            *(
                witness.claim
                for reports in self.contradictions.values()
                for witness in reports
                if type(witness) is Witness
            ),
        )
        for claim in sources:
            if type(claim) is Claim:
                yield claim.root, claim.key

    def has_bound_candidate(self, root: str, key: str) -> bool:
        """Find a root and key evidenced together by one retained record."""
        return (root, key) in self._ownership_bindings()

    def has_candidate(self, root: str, key: str) -> bool:
        """Any surviving root or key signal vetoes a fresh attempt."""
        return any(
            bound_root == root or bound_key == key
            for bound_root, bound_key in self._ownership_bindings()
        )

    def record_witness(self, witness: Witness) -> None:
        call = witness.claim.call_id
        first = self.witnesses.setdefault(call, witness)
        if first != witness:
            self.contradictions.setdefault(call, []).append(witness)

    def ownership_conflicts(self, request: PurchaseRequest, key: str) -> bool:
        root = request.request_id
        if any((r == root) != (k == key) for r, k in self.roots.items() if r == root or k == key):
            return True
        for k, owner in self.reservations.items():
            if k == key or owner.root_id == root:
                if (
                    k != key
                    or owner.root_id != root
                    or (owner.request is not None and owner.request != request)
                ):
                    return True
        claim = self.claims.get(key)
        return claim is not None and (
            claim.root != root or claim.request != request or claim.key != key
        )

    def retained_claim(self, request: PurchaseRequest, key: str) -> Claim | None:
        """Return the independently retained claim, without proving a settlement."""
        if not self.available:
            return None
        claim = self.claims.get(key)
        if (
            type(claim) is not Claim
            or type(claim.key) is not str
            or type(claim.request) is not type(request)
            or type(claim.trace_id) is not str
            or type(claim.call_id) is not str
            or claim.key != key
            or claim.request != request
        ):
            return None
        original = self._originals.get((claim.trace_id, claim.call_id))
        if original is None or original.claim != claim:
            return None
        return claim

    def resolve(self, request: PurchaseRequest, key: str) -> tuple[Origin | None, str]:
        claim = self.claims.get(key)
        if not self.available:
            return None, "history unavailable"
        if claim is None:
            return None, "no originating claim"
        records = [
            r
            for r in self.records
            if type(r) is Origin
            and type(r.claim) is Claim
            and (r.claim.key == key or r.claim.root == request.request_id)
        ]
        if not records:
            return None, "missing origin"
        if len(records) != 1:
            return None, "competing origins"
        record = records[0]
        source = record.claim
        if (
            source.trace_id != claim.trace_id
            or source.key != key
            or source.root != request.request_id
        ):
            return None, "origin identity mismatch"
        if (
            type(source.request) is not type(request)
            or not source.request.has_valid_binding()
            or source.request != request
            or source.request.request_revision != claim.request.request_revision
        ):
            return None, "request mismatch"
        if (
            type(source.payload_digest) is not str
            or source.payload_digest != request.business_digest()
            or source.payload_digest != source.request.business_digest()
        ):
            return None, "payload mismatch"
        original = self._originals.get((claim.trace_id, claim.call_id))
        if (
            record != original
            or source != claim
            or source.authorization.verdict != "ALLOW"
            or source.authorization.request_revision != request.request_revision
            or record.authorization_id != claim.check_id
            or record.proposal_id != claim.proposal_id
            or record.call_id != claim.call_id
            or record.result_of != record.call_id
            or not record.result_id
            or source.checked_revision >= source.dispatch_revision
        ):
            return None, "creating evidence mismatch"
        return record, "verified origin"
