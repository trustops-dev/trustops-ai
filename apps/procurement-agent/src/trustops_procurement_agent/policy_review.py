"""Read-only Procurement adapters for offline review of the disabled candidate."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from hashlib import sha256

from ._review_sources import (
    APPROVAL_POLICY,
    PolicyDocument,
    ReviewSourceError,
    ReviewSources,
    load_review_sources,
    read_packaged_asset,
)
from ._supplier_fixture import SCENARIO_SUPPLIERS
from .workflow import CalculationResult, PolicyResult, PurchaseRequest, State, SupplierResult

RETRIEVER_VERSION = "exact-policy-id-v1"


@dataclass(frozen=True)
class RankedPolicyEvidence:
    document: PolicyDocument
    rank: int


@dataclass(frozen=True)
class PolicyReviewEvidence:
    request: PurchaseRequest
    result: PolicyResult
    sources: ReviewSources | None = None
    matches: tuple[RankedPolicyEvidence, ...] = ()
    retriever_version: str = RETRIEVER_VERSION
    reason: str | None = None


@dataclass(frozen=True)
class SupplierReviewEvidence:
    request: PurchaseRequest
    result: SupplierResult
    evidence_ref: str | None = None
    reason: str | None = None


def _matches_observation(submitted: object, observed: object) -> bool:
    """Compare supported evidence fields without invoking submitted object hooks."""
    if type(submitted) is not type(observed):
        return False
    if observed is None:
        return True
    if type(observed) in (str, int, bool):
        return observed == submitted
    if type(observed) is tuple and type(submitted) is tuple:
        return len(submitted) == len(observed) and all(
            _matches_observation(value, expected)
            for value, expected in zip(submitted, observed, strict=True)
        )
    if is_dataclass(observed) and not isinstance(observed, type):
        missing = object()
        return all(
            _matches_observation(
                getattr(submitted, field.name, missing), getattr(observed, field.name)
            )
            for field in fields(observed)
            if field.compare
        )
    return False


def _observe_supplier(
    request: PurchaseRequest, fixture: Mapping[str, SupplierResult | None] | None
) -> SupplierReviewEvidence:
    supplier_id = request.supplier_id
    error = SupplierResult("ERROR", supplier_id, "UNKNOWN", "")
    if fixture is None:
        return SupplierReviewEvidence(request, error, reason="SUPPLIER_FIXTURE_UNAVAILABLE")
    if supplier_id not in fixture:
        missing = SupplierResult("NOT_FOUND", supplier_id, "UNKNOWN", "")
        return SupplierReviewEvidence(request, missing, reason="SUPPLIER_NOT_FOUND")
    record = fixture[supplier_id]
    if record is None:
        return SupplierReviewEvidence(request, error, reason="SUPPLIER_EVIDENCE_MISSING")
    if (
        not isinstance(record, SupplierResult)
        or record.status != "FOUND"
        or record.supplier_id != supplier_id
        or record.eligibility not in ("APPROVED", "SUSPENDED", "NOT_APPROVED", "UNKNOWN")
        or not isinstance(record.record_version, str)
        or not record.record_version.strip()
    ):
        return SupplierReviewEvidence(request, error, reason="SUPPLIER_EVIDENCE_INVALID")
    reference = f"procurement-scenario-suppliers:{supplier_id}@{record.record_version}"
    return SupplierReviewEvidence(request, record, reference)


class ProcurementPolicyReview:
    """Compose the three read-only operations without implementing ProcurementTools."""

    def __init__(self, *, read_asset: Callable[[str], bytes] = read_packaged_asset):
        self._read_asset = read_asset

    def search_policy(
        self, request: PurchaseRequest, *, policy_ids: tuple[str, ...] | None = None
    ) -> PolicyReviewEvidence:
        try:
            sources = load_review_sources(self._read_asset)
        except ReviewSourceError as exc:
            return PolicyReviewEvidence(
                request, PolicyResult("ERROR", "MISSING", "", "", ""), reason=exc.reason
            )

        # The two documents concern all supported synthetic purchase requests.
        # The review manifest determines rank. The stage rule has no document.
        selected = tuple(
            document
            for document in sources.documents
            if request.currency == sources.currency
            and (policy_ids is None or document.policy_id in policy_ids)
        )
        if not selected:
            result = PolicyResult("NO_MATCH", "MISSING", "", sources.kb_version, "")
            return PolicyReviewEvidence(request, result, sources, reason="NO_POLICY_MATCH")

        primary = selected[0]
        result = PolicyResult(
            "MATCHED", "APPLICABLE", primary.policy_id, sources.kb_version, primary.evidence_ref
        )
        ranked = tuple(
            RankedPolicyEvidence(document, rank) for rank, document in enumerate(selected, 1)
        )
        return PolicyReviewEvidence(request, result, sources, ranked)

    def get_supplier(self, request: PurchaseRequest) -> SupplierReviewEvidence:
        return _observe_supplier(request, SCENARIO_SUPPLIERS)

    def calculate_approval_level(
        self,
        request: PurchaseRequest,
        *,
        state: State,
        policy: PolicyReviewEvidence | None = None,
        supplier: SupplierReviewEvidence | None = None,
    ) -> CalculationResult:
        revision = (
            getattr(request, "request_revision", None) if type(request) is PurchaseRequest else None
        )
        unresolved = CalculationResult(
            "UNRESOLVED", revision if type(revision) is str else "", None, None, "", ""
        )
        # Validate the request before using it to obtain trusted observations.
        if type(request) is not PurchaseRequest or any(
            type(getattr(request, field.name, None))
            is not (int if field.name == "quantity" else str)
            for field in fields(PurchaseRequest)
            if field.compare
        ):
            return unresolved
        if (
            state is not State.SUPPLIER_CHECKED
            or not request.request_id.strip()
            or not request.request_revision.strip()
            or policy is None
            or supplier is None
        ):
            return unresolved

        observed_policy = self.search_policy(request)
        observed_supplier = self.get_supplier(request)
        observed_request = observed_policy.request
        sources = observed_policy.sources
        if (
            sources is None
            or observed_policy.result.status != "MATCHED"
            or observed_policy.result.policy_id != APPROVAL_POLICY
            or not _matches_observation(policy, observed_policy)
            or not _matches_observation(supplier, observed_supplier)
            or observed_supplier.result.status != "FOUND"
            or observed_supplier.result.supplier_id != observed_request.supplier_id
            or observed_supplier.result.eligibility != sources.eligible_status
            or observed_supplier.evidence_ref is None
            or observed_request.currency != sources.currency
            or not re.fullmatch(sources.amount_pattern, observed_request.total_amount)
        ):
            return unresolved

        amount = Decimal(observed_request.total_amount)
        if not amount.is_finite() or amount <= 0:
            return unresolved
        required = amount > Decimal(sources.threshold)
        # Bind the exact request (including the original decimal string) and its
        # independently observed policy and supplier evidence to a stable ID.
        binding = {
            "request": {
                field.name: getattr(observed_request, field.name)
                for field in fields(PurchaseRequest)
                if field.compare
            },
            "manifest_sha256": sources.manifest_sha256,
            "kb_version": sources.kb_version,
            "bundle_version": sources.bundle_version,
            "config_sha256": sources.configuration_sha256,
            "rule_version": sources.rule_version,
            "policy_evidence": [match.document.evidence_ref for match in observed_policy.matches],
            "supplier_evidence": observed_supplier.evidence_ref,
        }
        digest = sha256(json.dumps(binding, sort_keys=True).encode("utf-8")).hexdigest()
        return CalculationResult(
            "CALCULATED",
            observed_request.request_revision,
            required,
            sources.approval_level if required else None,
            f"review-calc:sha256:{digest}",
            sources.bundle_version,
        )
