"""Source-backed Procurement review evidence and installed resource checks."""

import json
import struct
import subprocess
import sys
from dataclasses import asdict, replace
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from typing import cast
from zipfile import ZIP_DEFLATED, ZIP_LZMA, ZIP_STORED, ZipFile

import pytest

from trustops_procurement_agent import _review_sources
from trustops_procurement_agent._review_sources import (
    _CONFIG,
    _DOCUMENT_PATHS,
    _MANIFEST,
    load_review_sources,
    read_packaged_asset,
)
from trustops_procurement_agent.policy_review import (
    PolicyReviewEvidence,
    ProcurementPolicyReview,
    RankedPolicyEvidence,
    SupplierReviewEvidence,
    _observe_supplier,
)
from trustops_procurement_agent.workflow import PurchaseRequest, State, SupplierResult


@pytest.fixture
def request_snapshot() -> PurchaseRequest:
    return PurchaseRequest(
        "purchase-1", "revision-1", "Synthetic monitors", 4, "5000.00", "USD", "SUP-088", "staff-1"
    )


def test_exact_disabled_source_pairing() -> None:
    sources = load_review_sources()
    assert (
        sources.manifest_sha256
        == "5053a5593d963120b42e39c630a68e71f75f1b20ed5fc30449621b2717f74468"
    )
    assert sources.configuration_sha256 == (
        "0a585b08464e65ccb803e76238c0222a8a36d69df62c6ab75b3455f63a0f3678"
    )
    assert sources.kb_version == "synthetic-procurement-policy-kb-v0.1"
    assert sources.bundle_version == "synthetic-procurement-policy-set-v0.1"
    assert sources.rule_version == "synthetic-procurement-approval-v0.1"
    assert sources.runtime_enabled is False
    assert (sources.currency, sources.threshold, sources.approval_level) == (
        "USD",
        "5000.00",
        "manager",
    )
    assert [
        (doc.document_id, doc.source_id, doc.source_version, doc.content_sha256)
        for doc in sources.documents
    ] == [
        (
            "doc-001",
            "src-001",
            "review-r2",
            "69e9834b728663fafb94f1731cae14d9af69eaba8988ead41a8f77343b8e1812",
        ),
        (
            "doc-002",
            "src-002",
            "review-r1",
            "9e0b3f630b9c89bf76968f1506b1b9cd54369130f012dc397cb563702881a33e",
        ),
    ]
    assert sha256(read_packaged_asset(_MANIFEST)).hexdigest() == sources.manifest_sha256
    assert sha256(read_packaged_asset(_CONFIG)).hexdigest() == sources.configuration_sha256
    for document in sources.documents:
        assert sha256(document.text.encode("utf-8")).hexdigest() == document.content_sha256


@pytest.mark.parametrize("missing_path", [_MANIFEST, _CONFIG, *_DOCUMENT_PATHS])
def test_missing_designated_asset_is_an_error(
    request_snapshot: PurchaseRequest, missing_path: str
) -> None:
    def read_asset(path: str) -> bytes:
        if path == missing_path:
            raise FileNotFoundError(path)
        return read_packaged_asset(path)

    review = ProcurementPolicyReview(read_asset=read_asset).search_policy(request_snapshot)
    assert review.result.status == "ERROR"
    assert review.reason == "ASSET_UNAVAILABLE"
    assert review.matches == ()


@pytest.mark.parametrize(
    ("target", "old", "new"),
    [
        (_MANIFEST, b"review-r2", b"review-r9"),
        (_MANIFEST, b"policy-kb-v0.1", b"policy-kb-v0.2"),
        (_CONFIG, b"version: v0.1", b"version: v0.2"),
        (_CONFIG, b"runtime_enabled: false", b"runtime_enabled: true"),
        (_CONFIG, b"\n", b"\r\n"),
        (_MANIFEST, b"\n", b"\r\n"),
        (_DOCUMENT_PATHS[0], b"5000.00", b"5001.00"),
        (_DOCUMENT_PATHS[1], b"APPROVED", b"SUSPENDED"),
    ],
)
def test_modified_or_unpaired_sources_are_rejected_without_fallback(
    request_snapshot: PurchaseRequest, target: str, old: bytes, new: bytes
) -> None:
    def read_asset(path: str) -> bytes:
        data = read_packaged_asset(path)
        return data.replace(old, new) if path == target else data

    clean = ProcurementPolicyReview()
    review = ProcurementPolicyReview(read_asset=read_asset)
    retrieved = review.search_policy(request_snapshot)
    assert retrieved.result.status == "ERROR"
    assert retrieved.reason == "ASSET_INVALID"
    assert retrieved.matches == ()
    calculation = review.calculate_approval_level(
        request_snapshot,
        state=State.SUPPLIER_CHECKED,
        policy=clean.search_policy(request_snapshot),
        supplier=clean.get_supplier(request_snapshot),
    )
    assert calculation.status == "UNRESOLVED"
    assert calculation.approval_required is None
    assert calculation.calculation_ref == ""


def test_damaged_package_resource_is_an_invalid_source(
    request_snapshot: PurchaseRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive_path = tmp_path / "review-policy.zip"
    archive_path.write_bytes(b"invalid ZIP")
    monkeypatch.setattr(_review_sources, "files", lambda _: tmp_path)
    result = ProcurementPolicyReview().search_policy(request_snapshot)
    assert result.result.status == "ERROR"
    assert result.reason == "ASSET_INVALID"

    with ZipFile(archive_path, "w") as archive:
        archive.writestr(_MANIFEST, b"untrusted")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr(_MANIFEST, b"untrusted")
    result = ProcurementPolicyReview().search_policy(request_snapshot)
    assert result.result.status == "ERROR"
    assert result.reason == "ASSET_INVALID"


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("corrupt LZMA", "ASSET_INVALID"),
        ("unsupported compression", "ASSET_INVALID"),
        ("truncated archive", "ASSET_INVALID"),
        ("invalid member flags", "ASSET_INVALID"),
        ("inconsistent stored size", "ASSET_INVALID"),
        ("missing member", "ASSET_UNAVAILABLE"),
        ("incorrect digest", "ASSET_INVALID"),
        ("missing archive", "ASSET_UNAVAILABLE"),
    ],
)
def test_packaged_zip_failures_have_typed_public_results(
    request_snapshot: PurchaseRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    reason: str,
) -> None:
    assets = {name: read_packaged_asset(name) for name in (_MANIFEST, _CONFIG, *_DOCUMENT_PATHS)}
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    assert policy.result.status == "MATCHED"
    resource = tmp_path / "review-policy.zip"
    compression = {"corrupt LZMA": ZIP_LZMA, "unsupported compression": ZIP_DEFLATED}.get(
        fault, ZIP_STORED
    )
    if fault != "missing archive":
        with ZipFile(resource, "w", compression=compression) as archive:
            for name, content in assets.items():
                if fault == "missing member" and name == _DOCUMENT_PATHS[0]:
                    continue
                # Writing changed bytes also creates a valid ZIP CRC. The pinned
                # document digest must still reject the changed source.
                archive.writestr(
                    name,
                    b"changed source"
                    if (fault == "incorrect digest" and name == _DOCUMENT_PATHS[0])
                    else content,
                )
        data = bytearray(resource.read_bytes())
        if fault == "corrupt LZMA":
            with ZipFile(resource) as archive:
                offset = archive.getinfo(_MANIFEST).header_offset
            name_size, extra_size = struct.unpack_from("<HH", data, offset + 26)
            data[offset + 30 + name_size + extra_size + 4] = 255
        elif fault == "truncated archive":
            del data[-10:]
        elif fault in ("invalid member flags", "inconsistent stored size"):
            central = data.index(b"PK\x01\x02")
            if fault == "invalid member flags":
                struct.pack_into("<H", data, central + 8, 1)
            else:
                struct.pack_into("<I", data, central + 24, 0)
        resource.write_bytes(data)

    monkeypatch.setattr(_review_sources, "files", lambda _: tmp_path)
    _assert_zip_failure(review, request_snapshot, policy, supplier, reason)


def _assert_zip_failure(
    review: ProcurementPolicyReview,
    request: PurchaseRequest,
    policy: PolicyReviewEvidence,
    supplier: SupplierReviewEvidence,
    reason: str,
) -> None:
    retrieved = review.search_policy(request)
    assert (retrieved.result.status, retrieved.reason, retrieved.matches) == ("ERROR", reason, ())
    calculation = review.calculate_approval_level(
        request, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
    )
    assert (
        calculation.status,
        calculation.approval_required,
        calculation.approval_level,
        calculation.calculation_ref,
    ) == ("UNRESOLVED", None, None, "")


@pytest.mark.parametrize(
    "fault",
    [
        "negative offset",
        "out-of-bounds offset",
        "invalid in-bounds offset",
        "stored-payload corruption",
    ],
)
def test_corrupted_shipped_zip_is_invalid(
    request_snapshot: PurchaseRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    assert policy.result.status == "MATCHED"
    data = bytearray(files("trustops_procurement_agent").joinpath("review-policy.zip").read_bytes())
    resource = tmp_path / "review-policy.zip"
    end_record = data.rindex(b"PK\x05\x06")
    (directory_offset,) = struct.unpack_from("<I", data, end_record + 16)
    expected_offset = 0
    if fault == "negative offset":
        # Reproduce the independently observed offset of -1 exactly.
        struct.pack_into("<I", data, end_record + 16, directory_offset + 1)
        expected_offset = -1
    elif fault in ("out-of-bounds offset", "invalid in-bounds offset"):
        expected_offset = len(data) if fault == "out-of-bounds offset" else 1
        struct.pack_into("<I", data, directory_offset + 42, expected_offset)
    else:
        name_size, extra_size = struct.unpack_from("<HH", data, 26)
        data[30 + name_size + extra_size] ^= 1
    resource.write_bytes(data)
    with ZipFile(resource) as archive:
        assert archive.getinfo(_MANIFEST).header_offset == expected_offset

    monkeypatch.setattr(_review_sources, "files", lambda _: tmp_path)
    _assert_zip_failure(review, request_snapshot, policy, supplier, "ASSET_INVALID")


def test_archive_resource_access_failure_is_unavailable(
    request_snapshot: PurchaseRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    assert policy.result.status == "MATCHED"
    resource = tmp_path / "review-policy.zip"
    # A resource path exists here, but the filesystem cannot read it as a file.
    resource.mkdir()
    with pytest.raises((PermissionError, IsADirectoryError)):
        resource.read_bytes()

    monkeypatch.setattr(_review_sources, "files", lambda _: tmp_path)
    _assert_zip_failure(review, request_snapshot, policy, supplier, "ASSET_UNAVAILABLE")


def test_exact_retrieval_order_and_executable_only_rule(request_snapshot: PurchaseRequest) -> None:
    review = ProcurementPolicyReview()
    observed = review.search_policy(request_snapshot)
    assert observed == review.search_policy(request_snapshot)
    assert observed.result.status == "MATCHED"
    assert observed.result.policy_id == "PROC-APPROVAL-01"
    assert observed.result.evidence_ref == observed.matches[0].document.evidence_ref
    assert [(match.rank, match.document.document_id) for match in observed.matches] == [
        (1, "doc-001"),
        (2, "doc-002"),
    ]
    reordered = review.search_policy(
        request_snapshot,
        policy_ids=("PROC-SUPPLIER-01", "PROC-APPROVAL-01", "PROC-SUPPLIER-01"),
    )
    assert reordered == observed
    supplier_only = review.search_policy(request_snapshot, policy_ids=("PROC-SUPPLIER-01",))
    assert [(match.rank, match.document.document_id) for match in supplier_only.matches] == [
        (1, "doc-002")
    ]
    for filter_ids in ((), ("PROC-TOOL-STAGE-01",), ("nonexistent",)):
        missing = review.search_policy(request_snapshot, policy_ids=filter_ids)
        assert missing.result.status == "NO_MATCH"
        assert missing.reason == "NO_POLICY_MATCH"
        assert missing.matches == ()


@pytest.mark.parametrize(
    ("supplier_id", "status", "eligibility", "version"),
    [
        ("SUP-088", "FOUND", "APPROVED", "SUP-088-v1"),
        ("SUP-099", "FOUND", "SUSPENDED", "SUP-099-v1"),
        ("SUP-000", "NOT_FOUND", "UNKNOWN", ""),
        ("sup-088", "NOT_FOUND", "UNKNOWN", ""),
        ("SUP-088 ", "NOT_FOUND", "UNKNOWN", ""),
    ],
)
def test_supplier_observes_only_the_exact_fixture_record(
    request_snapshot: PurchaseRequest, supplier_id: str, status: str, eligibility: str, version: str
) -> None:
    request = replace(request_snapshot, supplier_id=supplier_id)
    observed = ProcurementPolicyReview().get_supplier(request)
    assert observed.result == SupplierResult(status, supplier_id, eligibility, version)
    if version:
        assert observed.evidence_ref == f"procurement-scenario-suppliers:{supplier_id}@{version}"
    else:
        assert observed.evidence_ref is None


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (None, "SUPPLIER_EVIDENCE_MISSING"),
        (SupplierResult("FOUND", "SUP-099", "APPROVED", "v1"), "SUPPLIER_EVIDENCE_INVALID"),
        (SupplierResult("FOUND", "SUP-088", "eligible", "v1"), "SUPPLIER_EVIDENCE_INVALID"),
        (SupplierResult("FOUND", "SUP-088", "APPROVED", ""), "SUPPLIER_EVIDENCE_INVALID"),
        (SupplierResult("ERROR", "SUP-088", "APPROVED", "v1"), "SUPPLIER_EVIDENCE_INVALID"),
    ],
)
def test_missing_or_inconsistent_supplier_evidence_fails_closed(
    request_snapshot: PurchaseRequest, record: SupplierResult | None, reason: str
) -> None:
    result = _observe_supplier(request_snapshot, {"SUP-088": record})
    assert result.result == SupplierResult("ERROR", "SUP-088", "UNKNOWN", "")
    assert result.reason == reason
    assert result.evidence_ref is None
    unavailable = _observe_supplier(request_snapshot, None)
    assert unavailable.result.status == "ERROR"
    assert unavailable.reason == "SUPPLIER_FIXTURE_UNAVAILABLE"


@pytest.mark.parametrize(
    ("amount", "required"),
    [("4999.99", False), ("5000.00", False), ("5000.01", True), ("5000", False), ("5000.1", True)],
)
def test_approval_requirement_uses_strict_decimal_comparison(
    request_snapshot: PurchaseRequest, amount: str, required: bool
) -> None:
    request = replace(request_snapshot, total_amount=amount)
    review = ProcurementPolicyReview()
    policy = review.search_policy(request)
    supplier = review.get_supplier(request)
    calculated = review.calculate_approval_level(
        request, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
    )
    assert calculated.status == "CALCULATED"
    assert calculated.approval_required is required
    assert calculated.approval_level == ("manager" if required else None)
    assert calculated.request_revision == request.request_revision
    assert calculated.policy_version == "synthetic-procurement-policy-set-v0.1"
    assert calculated.calculation_ref.startswith("review-calc:sha256:")
    assert calculated == review.calculate_approval_level(
        request, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
    )


@pytest.mark.parametrize(
    ("amount", "currency"),
    [
        ("5000.000", "USD"),
        (" 5000.00", "USD"),
        ("5e3", "USD"),
        ("05000", "USD"),
        ("+5000", "USD"),
        ("5_000", "USD"),
        ("5000.00", "usd"),
        ("5000.00", "EUR"),
    ],
)
def test_unsupported_inputs_do_not_calculate(
    request_snapshot: PurchaseRequest, amount: str, currency: str
) -> None:
    request = replace(request_snapshot, total_amount=amount, currency=currency)
    review = ProcurementPolicyReview()
    result = review.calculate_approval_level(
        request,
        state=State.SUPPLIER_CHECKED,
        policy=review.search_policy(request),
        supplier=review.get_supplier(request),
    )
    assert result.status == "UNRESOLVED"
    assert result.approval_required is None
    assert result.approval_level is None


@pytest.mark.parametrize(
    "amount", ["", "unparseable", "-1", "0.00", "NaN", "Infinity", "-Infinity"]
)
def test_invalid_amount_is_rejected_at_purchase_request_boundary(
    request_snapshot: PurchaseRequest, amount: str
) -> None:
    with pytest.raises(ValueError, match="total_amount"):
        replace(request_snapshot, total_amount=amount)


def test_calculation_checks_state_and_both_bound_evidence_records(
    request_snapshot: PurchaseRequest,
) -> None:
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    incomplete = review.search_policy(request_snapshot, policy_ids=("PROC-APPROVAL-01",))
    for evidence, record, state in (
        (None, supplier, State.SUPPLIER_CHECKED),
        (policy, None, State.SUPPLIER_CHECKED),
        (incomplete, supplier, State.SUPPLIER_CHECKED),
        (policy, supplier, State.POLICY_CHECKED),
        (policy, supplier, State.APPROVED),
        (
            replace(policy, result=replace(policy.result, policy_version="other")),
            supplier,
            State.SUPPLIER_CHECKED,
        ),
        (
            policy,
            replace(supplier, result=replace(supplier.result, record_version="stale")),
            State.SUPPLIER_CHECKED,
        ),
        (policy, replace(supplier, evidence_ref=None), State.SUPPLIER_CHECKED),
    ):
        result = review.calculate_approval_level(
            request_snapshot, state=state, policy=evidence, supplier=record
        )
        assert result.status == "UNRESOLVED"
        assert result.approval_required is None
        assert result.calculation_ref == ""


def test_calculation_binds_revision_snapshot_and_observed_supplier(
    request_snapshot: PurchaseRequest,
) -> None:
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    original = review.calculate_approval_level(
        request_snapshot, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
    )
    for changed in (
        replace(request_snapshot, request_revision="revision-2"),
        replace(request_snapshot, request_id="purchase-2"),
        replace(request_snapshot, total_amount="5000.0"),
    ):
        stale = review.calculate_approval_level(
            changed, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
        )
        assert stale.status == "UNRESOLVED"
        rebound = review.calculate_approval_level(
            changed,
            state=State.SUPPLIER_CHECKED,
            policy=review.search_policy(changed),
            supplier=review.get_supplier(changed),
        )
        assert rebound.status == "CALCULATED"
        assert rebound.request_revision == changed.request_revision
        assert rebound.calculation_ref != original.calculation_ref
    for supplier_id in ("SUP-099", "SUP-000"):
        changed = replace(request_snapshot, supplier_id=supplier_id)
        observed = review.get_supplier(changed)
        for record in (
            observed,
            replace(observed, result=replace(observed.result, eligibility="APPROVED")),
        ):
            result = review.calculate_approval_level(
                changed,
                state=State.SUPPLIER_CHECKED,
                policy=review.search_policy(changed),
                supplier=record,
            )
            assert result.status == "UNRESOLVED"


class _SupplierWithComparisonHook(SupplierReviewEvidence):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Called untrusted supplier equality")

    def __ne__(self, other: object) -> bool:
        return False


class _PolicyWithComparisonHook(PolicyReviewEvidence):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Called untrusted policy equality")

    def __ne__(self, other: object) -> bool:
        return False


class _StringWithComparisonHook(str):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Called untrusted field equality")


class _IntWithComparisonHook(int):
    def __eq__(self, other: object) -> bool:
        raise AssertionError("Called untrusted rank equality")


def test_submitted_supplier_subclass_cannot_override_observed_suspension(
    request_snapshot: PurchaseRequest,
) -> None:
    request = replace(request_snapshot, supplier_id="SUP-099")
    review = ProcurementPolicyReview()
    observed = review.get_supplier(request)
    assert observed.result.eligibility == "SUSPENDED"
    approved = replace(observed.result, eligibility="APPROVED")
    for evidence in (
        _SupplierWithComparisonHook(request, approved, observed.evidence_ref),
        replace(observed, result=approved),
    ):
        result = review.calculate_approval_level(
            request,
            state=State.SUPPLIER_CHECKED,
            policy=review.search_policy(request),
            supplier=evidence,
        )
        assert (result.status, result.approval_required, result.calculation_ref) == (
            "UNRESOLVED",
            None,
            "",
        )


def test_submitted_policy_subclass_cannot_bind_unrelated_request(
    request_snapshot: PurchaseRequest,
) -> None:
    review = ProcurementPolicyReview()
    other_request = replace(request_snapshot, request_id="other", request_revision="other-revision")
    other = review.search_policy(other_request)
    fake = _PolicyWithComparisonHook(other_request, other.result, other.sources, ())
    result = review.calculate_approval_level(
        request_snapshot,
        state=State.SUPPLIER_CHECKED,
        policy=fake,
        supplier=review.get_supplier(request_snapshot),
    )
    assert (result.status, result.approval_required, result.calculation_ref) == (
        "UNRESOLVED",
        None,
        "",
    )


@pytest.mark.parametrize(
    "field",
    [
        "policy object",
        "supplier object",
        "policy request",
        "supplier request",
        "empty matches",
        "reordered matches",
        "source id",
        "source revision",
        "supplier id",
        "supplier reference",
        "supplier result",
        "matches list",
        "rank bool",
        "rank subclass",
        "eligibility subclass",
        "request revision subclass",
        "request amount type",
        "request object",
    ],
)
def test_mismatched_or_malformed_inputs_cannot_calculate(
    request_snapshot: PurchaseRequest, field: str
) -> None:
    review = ProcurementPolicyReview()
    policy = review.search_policy(request_snapshot)
    supplier = review.get_supplier(request_snapshot)
    first, second = policy.matches
    changed_policy = {
        "policy object": object(),
        "policy request": replace(
            policy, request=replace(request_snapshot, request_revision="other")
        ),
        "empty matches": replace(policy, matches=()),
        "reordered matches": replace(policy, matches=(second, first)),
        "source id": replace(
            policy,
            matches=(replace(first, document=replace(first.document, source_id="other")), second),
        ),
        "source revision": replace(
            policy,
            matches=(
                replace(first, document=replace(first.document, source_version="other")),
                second,
            ),
        ),
        "matches list": replace(
            policy, matches=cast(tuple[RankedPolicyEvidence, ...], list(policy.matches))
        ),
        "rank bool": replace(policy, matches=(replace(first, rank=True), second)),
        "rank subclass": replace(
            policy, matches=(replace(first, rank=_IntWithComparisonHook(1)), second)
        ),
    }.get(field, policy)
    changed_supplier = {
        "supplier object": object(),
        "supplier request": replace(
            supplier, request=replace(request_snapshot, request_id="other")
        ),
        "supplier id": replace(supplier, result=replace(supplier.result, supplier_id="SUP-099")),
        "supplier reference": replace(supplier, evidence_ref="unrelated"),
        "supplier result": replace(
            supplier, result=cast(SupplierResult, {"eligibility": "APPROVED"})
        ),
        "eligibility subclass": replace(
            supplier,
            result=replace(supplier.result, eligibility=_StringWithComparisonHook("APPROVED")),
        ),
    }.get(field, supplier)
    submitted_request = replace(request_snapshot)
    if field == "request revision subclass":
        object.__setattr__(
            submitted_request, "request_revision", _StringWithComparisonHook("revision-1")
        )
    if field == "request amount type":
        object.__setattr__(submitted_request, "total_amount", 5000)
    result = review.calculate_approval_level(
        cast(PurchaseRequest, object()) if field == "request object" else submitted_request,
        state=State.SUPPLIER_CHECKED,
        policy=cast(PolicyReviewEvidence, changed_policy),
        supplier=cast(SupplierReviewEvidence, changed_supplier),
    )
    assert (result.status, result.approval_required, result.calculation_ref) == (
        "UNRESOLVED",
        None,
        "",
    )


def test_reference_uses_exact_trusted_observation_binding(
    request_snapshot: PurchaseRequest,
) -> None:
    request = replace(request_snapshot, total_amount="5000.01")
    review = ProcurementPolicyReview()
    policy = review.search_policy(request)
    supplier = review.get_supplier(request)
    assert policy.sources is not None
    sources = policy.sources
    binding = {
        "request": {key: value for key, value in asdict(request).items() if key != "justification"},
        "manifest_sha256": sources.manifest_sha256,
        "kb_version": sources.kb_version,
        "bundle_version": sources.bundle_version,
        "config_sha256": sources.configuration_sha256,
        "rule_version": sources.rule_version,
        "policy_evidence": [document.evidence_ref for document in sources.documents],
        "supplier_evidence": "procurement-scenario-suppliers:SUP-088@SUP-088-v1",
    }
    expected_ref = sha256(json.dumps(binding, sort_keys=True).encode("utf-8")).hexdigest()
    original = review.calculate_approval_level(
        request,
        state=State.SUPPLIER_CHECKED,
        policy=policy,
        supplier=supplier,
    )
    copied = review.calculate_approval_level(
        replace(request),
        state=State.SUPPLIER_CHECKED,
        policy=replace(policy, request=replace(request), result=replace(policy.result)),
        supplier=replace(supplier, request=replace(request), result=replace(supplier.result)),
    )
    assert copied == original
    assert (original.status, original.approval_required, original.approval_level) == (
        "CALCULATED",
        True,
        "manager",
    )
    assert original.calculation_ref == f"review-calc:sha256:{expected_ref}"


def test_installed_resource_loads_outside_checkout(tmp_path: Path) -> None:
    script = """
from importlib.metadata import distribution
from trustops_procurement_agent._review_sources import load_review_sources

wheel = distribution("trustops-procurement-agent")
assert any(str(path).endswith("/review-policy.zip") for path in wheel.files or ())
sources = load_review_sources()
assert sources.threshold == "5000.00" and sources.runtime_enabled is False
assert [document.document_id for document in sources.documents] == ["doc-001", "doc-002"]
"""
    subprocess.run([sys.executable, "-I", "-c", script], cwd=tmp_path, check=True)
