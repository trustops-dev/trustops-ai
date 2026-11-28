"""Deterministic in-memory loader and cache for the TrustOps AI Failure Taxonomy.

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/taxonomy/loader.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    Week 2 Core Deliverable (TAI-EP03) — Aligned with Trace Schema v1.18.0-draft.

Description:
    Exposes pure in-memory loading, validation, hashing, caching, and O(1) specification
    lookup helpers for failure_taxonomy.yaml without network, database, or dynamic code execution.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from trustops_reliability.taxonomy._adapters import (
    FailureClass,
    FailureClassSpec,
    FailureTaxonomySpec,
    RCACandidate,
    RCACandidateSpec,
    _freeze_value,
    _ImmutableFailureClassSpec,
    _ImmutableFailureTaxonomySpec,
    _ImmutableRCACandidateSpec,
)

# Re-export core enums, protocols, and public loader functions
__all__ = [
    "FailureClass",
    "FailureClassSpec",
    "FailureTaxonomySpec",
    "RCACandidate",
    "RCACandidateSpec",
    "compute_taxonomy_hash",
    "get_class_spec",
    "get_governance_rules",
    "get_precedence_hierarchy",
    "get_rca_candidate_spec",
    "get_taxonomy_hash",
    "load_failure_taxonomy",
]

_REQUIRED_ROOT_KEYS: tuple[str, ...] = (
    "schema_version",
    "taxonomy_version",
    "status",
    "owner",
    "last_updated",
    "governance_rules",
    "primary_classes",
    "rca_candidates",
)

_REQUIRED_CLASS_KEYS: tuple[str, ...] = (
    "class_id",
    "numeric_code",
    "is_failure",
    "precedence_tier",
    "applicable_applications",
    "formal_definition",
    "inclusion_criteria",
    "exclusion_criteria",
    "boundary_rules",
    "representative_scenario",
    "observable_failure_mechanism",
    "required_trace_evidence",
    "expected_evaluator_signals",
    "ground_truth_sources",
    "primary_evaluation_metrics",
    "likely_rca_candidates",
)

_REQUIRED_RCA_KEYS: tuple[str, ...] = (
    "cause_id",
    "description",
    "associated_failure_classes",
)

_VALID_FAILURE_CLASS_VALUES: frozenset[str] = frozenset(fc.value for fc in FailureClass)
_VALID_RCA_CANDIDATE_VALUES: frozenset[str] = frozenset(rc.value for rc in RCACandidate)

# Internal module-level caches
_CACHE: dict[Path, FailureTaxonomySpec] = {}
_DEFAULT_TAXONOMY: FailureTaxonomySpec | None = None


def _clear_cache() -> None:
    """Clear all in-memory taxonomy caches. Used for test isolation."""
    global _DEFAULT_TAXONOMY
    _CACHE.clear()
    _DEFAULT_TAXONOMY = None


def _validate_bool(val: Any, field_name: str) -> bool:
    """Validate that val is a boolean (strictly excluding ints)."""
    if not isinstance(val, bool):
        raise TypeError(
            f"Field '{field_name}' must be a boolean, got {type(val).__name__} ({val!r})."
        )
    return val


def _validate_int(val: Any, field_name: str) -> int:
    """Validate that val is an integer (strictly excluding booleans)."""
    if isinstance(val, bool) or not isinstance(val, int):
        raise TypeError(
            f"Field '{field_name}' must be an integer, got {type(val).__name__} ({val!r})."
        )
    return val


def _validate_str(val: Any, field_name: str) -> str:
    """Validate that val is a string."""
    if not isinstance(val, str):
        raise TypeError(
            f"Field '{field_name}' must be a string, got {type(val).__name__} ({val!r})."
        )
    return val


def _validate_mapping(val: Any, field_name: str) -> Mapping[str, Any]:
    """Validate that val is a mapping."""
    if not isinstance(val, (dict, Mapping)):
        raise TypeError(
            f"Field '{field_name}' must be a mapping, got {type(val).__name__} ({val!r})."
        )
    return val


def _validate_str_sequence(val: Any, field_name: str) -> tuple[str, ...]:
    """Validate that val is a sequence of strings (excluding string/bytes primitives)."""
    if isinstance(val, (str, bytes)) or not isinstance(val, (list, tuple)):
        raise TypeError(
            f"Field '{field_name}' must be a sequence of strings, got {type(val).__name__} ({val!r})."
        )
    for idx, item in enumerate(val):
        if not isinstance(item, str):
            raise TypeError(
                f"Element {idx} of sequence '{field_name}' must be a string, got {type(item).__name__} ({item!r})."
            )
    return tuple(val)


def _validate_precedence_hierarchy(hierarchy_raw: Any) -> None:
    """Validate that governance_rules['precedence_hierarchy'] is a sequence of mappings with valid fields."""
    if isinstance(hierarchy_raw, (str, bytes)) or not isinstance(hierarchy_raw, (list, tuple)):
        raise TypeError(
            f"Field 'governance_rules.precedence_hierarchy' must be a sequence of mappings, got {type(hierarchy_raw).__name__}."
        )
    seen_tiers: set[int] = set()
    for idx, tier_elem in enumerate(hierarchy_raw):
        if not isinstance(tier_elem, (dict, Mapping)):
            raise TypeError(
                f"Element {idx} in 'governance_rules.precedence_hierarchy' must be a mapping, got {type(tier_elem).__name__}."
            )
        if "tier" not in tier_elem:
            raise ValueError(
                f"Missing required field 'tier' in precedence_hierarchy tier at index {idx}."
            )
        tier_num = _validate_int(tier_elem["tier"], f"precedence_hierarchy[{idx}].tier")
        if tier_num in seen_tiers:
            raise ValueError(
                f"Duplicate tier identifier '{tier_num}' found in precedence_hierarchy at index {idx}."
            )
        seen_tiers.add(tier_num)
        if "description" not in tier_elem:
            raise ValueError(
                f"Missing required field 'description' in precedence_hierarchy tier at index {idx}."
            )
        _validate_str(tier_elem["description"], f"precedence_hierarchy[{idx}].description")
        if "classes" not in tier_elem:
            raise ValueError(
                f"Missing required field 'classes' in precedence_hierarchy tier at index {idx}."
            )
        tier_classes = _validate_str_sequence(
            tier_elem["classes"], f"precedence_hierarchy[{idx}].classes"
        )
        for fc in tier_classes:
            if fc not in _VALID_FAILURE_CLASS_VALUES:
                raise ValueError(
                    f"Unknown failure class identifier '{fc}' in precedence_hierarchy[{idx}].classes. "
                    f"Expected one of: {sorted(_VALID_FAILURE_CLASS_VALUES)}"
                )


def _cross_validate_precedence_hierarchy(
    hierarchy_raw: Any,
    classes_by_id: Mapping[str, FailureClassSpec],
) -> None:
    """Cross-validate precedence_hierarchy against primary FailureClassSpec definitions."""
    seen_classes: dict[str, int] = {}

    for tier_elem in hierarchy_raw:
        tier_num = tier_elem["tier"]
        tier_classes = tier_elem["classes"]
        classes_in_tier: set[str] = set()

        for fc in tier_classes:
            if fc == FailureClass.NORMAL:
                raise ValueError(
                    f"Failure precedence hierarchy must not contain '{FailureClass.NORMAL}'."
                )

            if fc in classes_in_tier:
                raise ValueError(
                    f"Duplicate class '{fc}' found within tier {tier_num} of precedence_hierarchy."
                )
            classes_in_tier.add(fc)

            if fc in seen_classes:
                prev_tier = seen_classes[fc]
                raise ValueError(
                    f"Class '{fc}' assigned to multiple tiers in precedence_hierarchy: "
                    f"tier {prev_tier} and tier {tier_num}."
                )
            seen_classes[fc] = tier_num

            spec = classes_by_id.get(fc)
            if spec is not None and spec.precedence_tier != tier_num:
                raise ValueError(
                    f"Contradictory precedence tier for class '{fc}': declared as tier "
                    f"{spec.precedence_tier} in primary_classes, but assigned to tier {tier_num} "
                    f"in precedence_hierarchy."
                )

    failure_classes_expected = {cid for cid, spec in classes_by_id.items() if spec.is_failure}
    missing_classes = failure_classes_expected - set(seen_classes.keys())
    if missing_classes:
        raise ValueError(
            f"Missing failure classes in precedence_hierarchy: {sorted(missing_classes)}"
        )


def compute_taxonomy_hash(content: bytes | str) -> str:
    """Compute a deterministic SHA-256 lowercase hex digest from raw YAML bytes or text."""
    if isinstance(content, str):
        content_bytes = content.encode("utf-8")
    elif isinstance(content, (bytes, bytearray)):
        content_bytes = bytes(content)
    else:
        raise TypeError(f"content must be bytes or str, got {type(content).__name__}")
    return hashlib.sha256(content_bytes).hexdigest()


def _resolve_default_taxonomy_path() -> Path:
    """Resolve canonical path to failure_taxonomy.yaml deterministically."""
    this_dir = Path(__file__).resolve().parent
    # Sibling in packages/reliability-engine/src/trustops_reliability/taxonomy/
    candidate = this_dir / "failure_taxonomy.yaml"
    if candidate.is_file():
        return candidate

    # Search upwards for monorepo canonical path
    for parent in this_dir.parents:
        canonical = (
            parent
            / "packages"
            / "reliability-engine"
            / "src"
            / "trustops_reliability"
            / "taxonomy"
            / "failure_taxonomy.yaml"
        )
        if canonical.is_file():
            return canonical

    raise FileNotFoundError(
        "Could not locate default failure_taxonomy.yaml in package or monorepo."
    )


def load_failure_taxonomy(path: Path | str | None = None) -> FailureTaxonomySpec:
    """Safely parse failure_taxonomy.yaml, validate structure and types, freeze recursively, and cache.

    Args:
        path: Optional filesystem path to failure_taxonomy.yaml. Defaults to canonical package path.

    Returns:
        FailureTaxonomySpec: Immutable, recursively frozen taxonomy specification.

    Raises:
        FileNotFoundError: If the specified or default file does not exist.
        yaml.YAMLError: If the YAML content is syntactically invalid.
        ValueError: If mandatory root keys, classes, RCA candidates, or cross-references are missing, duplicate, or unknown.
        TypeError: If fields have invalid data types or malformed structures.
    """
    global _DEFAULT_TAXONOMY

    canonical_default_path = _resolve_default_taxonomy_path()
    if path is None:
        resolved_path = canonical_default_path
        is_canonical_default = True
    else:
        resolved_path = Path(path).resolve()
        is_canonical_default = resolved_path == canonical_default_path

    if not resolved_path.is_file():
        raise FileNotFoundError(f"Taxonomy specification file not found at: {resolved_path}")

    # Return cached specification if already parsed
    if resolved_path in _CACHE:
        cached_spec = _CACHE[resolved_path]
        if is_canonical_default and _DEFAULT_TAXONOMY is None:
            _DEFAULT_TAXONOMY = cached_spec
        return cached_spec

    raw_bytes = resolved_path.read_bytes()
    digest = compute_taxonomy_hash(raw_bytes)
    raw_text = raw_bytes.decode("utf-8")

    # Safe YAML load (strictly avoids unsafe YAML constructor execution)
    raw_dict = yaml.safe_load(raw_text)
    if not isinstance(raw_dict, (dict, Mapping)):
        raise TypeError(
            f"Taxonomy specification at {resolved_path} must be a top-level mapping/dict."
        )

    # Validate mandatory root keys
    for key in _REQUIRED_ROOT_KEYS:
        if key not in raw_dict:
            raise ValueError(
                f"Missing required top-level key '{key}' in taxonomy YAML at {resolved_path}"
            )

    # Validate root field types
    schema_version = _validate_str(raw_dict["schema_version"], "schema_version")
    taxonomy_version = _validate_str(raw_dict["taxonomy_version"], "taxonomy_version")
    status = _validate_str(raw_dict["status"], "status")
    owner = _validate_str(raw_dict["owner"], "owner")
    last_updated = _validate_str(raw_dict["last_updated"], "last_updated")
    governance_rules_raw = _validate_mapping(raw_dict["governance_rules"], "governance_rules")

    # Strictly validate governance_rules["precedence_hierarchy"]
    if "precedence_hierarchy" not in governance_rules_raw:
        raise ValueError("Missing required field 'precedence_hierarchy' in governance_rules.")
    _validate_precedence_hierarchy(governance_rules_raw["precedence_hierarchy"])

    # Validate primary classes sequence
    classes_raw = raw_dict["primary_classes"]
    if isinstance(classes_raw, (str, bytes)) or not isinstance(classes_raw, (list, tuple)):
        raise TypeError("Taxonomy 'primary_classes' must be a sequence.")

    classes_by_id: dict[str, FailureClassSpec] = {}
    for item in classes_raw:
        if not isinstance(item, (dict, Mapping)):
            raise TypeError("Each primary_class entry must be a mapping.")
        if "class_id" not in item:
            raise ValueError("Each primary_class entry must contain a 'class_id'.")

        cid = _validate_str(item["class_id"], "class_id")

        if cid not in _VALID_FAILURE_CLASS_VALUES:
            raise ValueError(
                f"Unknown failure class identifier '{cid}'. "
                f"Expected one of: {sorted(_VALID_FAILURE_CLASS_VALUES)}"
            )

        if cid in classes_by_id:
            raise ValueError(f"Duplicate class_id '{cid}' found in primary_classes.")

        for req_key in _REQUIRED_CLASS_KEYS:
            if req_key not in item:
                raise ValueError(f"Missing required field '{req_key}' in primary_class '{cid}'.")

        # Validate likely_rca_candidates cross-references
        likely_rca = _validate_str_sequence(
            item["likely_rca_candidates"], f"classes[{cid}].likely_rca_candidates"
        )
        for cand in likely_rca:
            if cand not in _VALID_RCA_CANDIDATE_VALUES:
                raise ValueError(
                    f"Unknown RCA candidate identifier '{cand}' in "
                    f"primary_class '{cid}'.likely_rca_candidates. "
                    f"Expected one of: {sorted(_VALID_RCA_CANDIDATE_VALUES)}"
                )

        frozen_class = _ImmutableFailureClassSpec(
            class_id=cid,
            numeric_code=_validate_int(item["numeric_code"], f"classes[{cid}].numeric_code"),
            is_failure=_validate_bool(item["is_failure"], f"classes[{cid}].is_failure"),
            precedence_tier=_validate_int(
                item["precedence_tier"], f"classes[{cid}].precedence_tier"
            ),
            applicable_applications=_validate_str_sequence(
                item["applicable_applications"], f"classes[{cid}].applicable_applications"
            ),
            formal_definition=_validate_str(
                item["formal_definition"], f"classes[{cid}].formal_definition"
            ),
            inclusion_criteria=_validate_str_sequence(
                item["inclusion_criteria"], f"classes[{cid}].inclusion_criteria"
            ),
            exclusion_criteria=_validate_str_sequence(
                item["exclusion_criteria"], f"classes[{cid}].exclusion_criteria"
            ),
            boundary_rules=_validate_str_sequence(
                item["boundary_rules"], f"classes[{cid}].boundary_rules"
            ),
            representative_scenario=_freeze_value(
                _validate_mapping(
                    item["representative_scenario"], f"classes[{cid}].representative_scenario"
                )
            ),
            observable_failure_mechanism=_validate_str(
                item["observable_failure_mechanism"], f"classes[{cid}].observable_failure_mechanism"
            ),
            required_trace_evidence=_validate_str_sequence(
                item["required_trace_evidence"], f"classes[{cid}].required_trace_evidence"
            ),
            expected_evaluator_signals=_freeze_value(
                _validate_mapping(
                    item["expected_evaluator_signals"], f"classes[{cid}].expected_evaluator_signals"
                )
            ),
            ground_truth_sources=_validate_str_sequence(
                item["ground_truth_sources"], f"classes[{cid}].ground_truth_sources"
            ),
            primary_evaluation_metrics=_validate_str_sequence(
                item["primary_evaluation_metrics"], f"classes[{cid}].primary_evaluation_metrics"
            ),
            likely_rca_candidates=tuple(_freeze_value(likely_rca)),
        )
        classes_by_id[cid] = frozen_class

    # Assert complete enum coverage (all 9 FailureClass members present)
    missing_classes = _VALID_FAILURE_CLASS_VALUES - set(classes_by_id.keys())
    if missing_classes:
        raise ValueError(f"Missing required FailureClass: {sorted(missing_classes)}")

    # Cross-validate precedence hierarchy against primary class specifications
    _cross_validate_precedence_hierarchy(
        governance_rules_raw["precedence_hierarchy"], classes_by_id
    )

    # Validate RCA candidates sequence
    rca_raw = raw_dict["rca_candidates"]
    if isinstance(rca_raw, (str, bytes)) or not isinstance(rca_raw, (list, tuple)):
        raise TypeError("Taxonomy 'rca_candidates' must be a sequence.")

    rca_by_id: dict[str, RCACandidateSpec] = {}
    for item in rca_raw:
        if not isinstance(item, (dict, Mapping)):
            raise TypeError("Each rca_candidate entry must be a mapping.")
        if "cause_id" not in item:
            raise ValueError("Each rca_candidate entry must contain a 'cause_id'.")

        cause_id = _validate_str(item["cause_id"], "cause_id")

        if cause_id not in _VALID_RCA_CANDIDATE_VALUES:
            raise ValueError(
                f"Unknown RCA candidate identifier '{cause_id}'. "
                f"Expected one of: {sorted(_VALID_RCA_CANDIDATE_VALUES)}"
            )

        if cause_id in rca_by_id:
            raise ValueError(f"Duplicate cause_id '{cause_id}' found in rca_candidates.")

        for req_key in _REQUIRED_RCA_KEYS:
            if req_key not in item:
                raise ValueError(
                    f"Missing required field '{req_key}' in rca_candidate '{cause_id}'."
                )

        # Validate associated_failure_classes cross-references
        associated_classes = _validate_str_sequence(
            item["associated_failure_classes"],
            f"rca_candidates[{cause_id}].associated_failure_classes",
        )
        for fc in associated_classes:
            if fc not in _VALID_FAILURE_CLASS_VALUES:
                raise ValueError(
                    f"Unknown failure class identifier '{fc}' in "
                    f"rca_candidate '{cause_id}'.associated_failure_classes. "
                    f"Expected one of: {sorted(_VALID_FAILURE_CLASS_VALUES)}"
                )

        frozen_rca = _ImmutableRCACandidateSpec(
            cause_id=cause_id,
            description=_validate_str(
                item["description"], f"rca_candidates[{cause_id}].description"
            ),
            associated_failure_classes=tuple(_freeze_value(associated_classes)),
        )
        rca_by_id[cause_id] = frozen_rca

    # Assert complete enum coverage (all 9 RCACandidate members present)
    missing_rca = _VALID_RCA_CANDIDATE_VALUES - set(rca_by_id.keys())
    if missing_rca:
        raise ValueError(f"Missing required RCACandidate: {sorted(missing_rca)}")

    spec = _ImmutableFailureTaxonomySpec(
        schema_version=schema_version,
        taxonomy_version=taxonomy_version,
        status=status,
        owner=owner,
        last_updated=last_updated,
        taxonomy_hash=digest,
        governance_rules=_freeze_value(governance_rules_raw),
        primary_classes=MappingProxyType(classes_by_id),
        rca_candidates=MappingProxyType(rca_by_id),
        raw_data=_freeze_value(raw_dict),
    )

    _CACHE[resolved_path] = spec
    if is_canonical_default:
        _DEFAULT_TAXONOMY = spec

    return spec


def _get_target_taxonomy(taxonomy: FailureTaxonomySpec | None) -> FailureTaxonomySpec:
    """Return the supplied taxonomy, or fallback to the cached default instance."""
    global _DEFAULT_TAXONOMY
    if taxonomy is not None:
        return taxonomy
    if _DEFAULT_TAXONOMY is None:
        _DEFAULT_TAXONOMY = load_failure_taxonomy(None)
    return _DEFAULT_TAXONOMY


def get_taxonomy_hash(taxonomy: FailureTaxonomySpec | None = None) -> str:
    """Return the SHA-256 content digest of the loaded taxonomy."""
    return _get_target_taxonomy(taxonomy).taxonomy_hash


def get_governance_rules(taxonomy: FailureTaxonomySpec | None = None) -> Mapping[str, Any]:
    """Return the frozen governance rules mapping from the loaded taxonomy."""
    return _get_target_taxonomy(taxonomy).governance_rules


def get_precedence_hierarchy(
    taxonomy: FailureTaxonomySpec | None = None,
) -> tuple[Mapping[str, Any], ...]:
    """Return the frozen precedence hierarchy tiers from the loaded taxonomy."""
    rules = get_governance_rules(taxonomy)
    if "precedence_hierarchy" not in rules:
        raise ValueError("Taxonomy governance_rules is missing 'precedence_hierarchy'.")
    hierarchy = rules["precedence_hierarchy"]
    if not isinstance(hierarchy, tuple):
        raise TypeError(
            f"'precedence_hierarchy' must be a tuple of mappings, got {type(hierarchy).__name__}."
        )
    for idx, item in enumerate(hierarchy):
        if not isinstance(item, Mapping):
            raise TypeError(
                f"Element {idx} in 'precedence_hierarchy' must be a mapping, got {type(item).__name__}."
            )
    return hierarchy


def get_class_spec(
    class_id: FailureClass | str,
    taxonomy: FailureTaxonomySpec | None = None,
) -> FailureClassSpec:
    """Look up a primary class specification in O(1) time.

    Args:
        class_id: FailureClass enum or string matching class_id.
        taxonomy: Optional taxonomy instance. Defaults to cached default taxonomy.

    Returns:
        FailureClassSpec: Frozen specification for the requested class.

    Raises:
        KeyError: If class_id is unknown.
    """
    target = _get_target_taxonomy(taxonomy)
    cid = class_id.value if isinstance(class_id, Enum) else str(class_id)
    if cid not in target.primary_classes:
        raise KeyError(
            f"Unknown FailureClass: '{cid}'. Expected one of: {sorted(target.primary_classes.keys())}"
        )
    return target.primary_classes[cid]


def get_rca_candidate_spec(
    candidate_id: RCACandidate | str,
    taxonomy: FailureTaxonomySpec | None = None,
) -> RCACandidateSpec:
    """Look up an RCA candidate specification in O(1) time.

    Args:
        candidate_id: RCACandidate enum or string matching cause_id.
        taxonomy: Optional taxonomy instance. Defaults to cached default taxonomy.

    Returns:
        RCACandidateSpec: Frozen specification for the requested RCA candidate.

    Raises:
        KeyError: If candidate_id is unknown.
    """
    target = _get_target_taxonomy(taxonomy)
    cid = candidate_id.value if isinstance(candidate_id, Enum) else str(candidate_id)
    if cid not in target.rca_candidates:
        raise KeyError(
            f"Unknown RCACandidate: '{cid}'. Expected one of: {sorted(target.rca_candidates.keys())}"
        )
    return target.rca_candidates[cid]
