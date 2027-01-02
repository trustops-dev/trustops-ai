"""The approver directory: who may grant an approval, and at which level (source records, section 4).

The directory is its own versioned file with its own acceptance record. It supports an ``ALLOW``
only when it is runtime-enabled **and** accepted. Enabling it does not enable the policy set
(OD-03), and the shipped synthetic directory is disabled.

An unusable directory is not a verdict on the approver: it is ``ERROR`` with
``EVIDENCE_UNRESOLVED``. Levels are matched exactly, and nothing is translated: the level is
``manager``, agreed with the platform owner (GD-24), and ``MANAGER_L1`` is not ``manager``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from ._readers import child_block, flag, invalid, missing, optional_text, require_block, text
from .loader import Configuration
from .policy_schema import ConfigErrorCode, PolicyConfigError
from .results import PolicyResult, ReasonCode

# Diagnostic codes (proposed names, section 6).
DIRECTORY_UNUSABLE = "APPROVER_DIRECTORY_UNUSABLE"
UNREGISTERED = "APPROVER_UNREGISTERED"
LEVEL_NOT_HELD = "APPROVER_LEVEL_NOT_HELD"


@dataclass(frozen=True)
class DirectoryInfo:
    id: str
    version: str
    runtime_enabled: bool
    accepted_by: str | None
    accepted_at: str | None
    acceptance_evidence: str | None


@dataclass(frozen=True)
class ApproverDirectory:
    info: DirectoryInfo
    levels_by_approver: Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class ApproverCheck:
    """Whether one approver may grant one level. ``diagnostic`` separates the failure kinds."""

    result: PolicyResult
    reason: ReasonCode | None
    diagnostic: str | None


def check_approver(configuration: Configuration, approver_ref: str, level: str) -> ApproverCheck:
    """Never raises for a bad directory: an unusable one is an error, never a pass."""
    try:
        directory = load_approver_directory(configuration)
    except PolicyConfigError:
        return _unusable()
    if directory_fault(directory.info) is not None:
        return _unusable()
    levels = directory.levels_by_approver.get(approver_ref)
    if levels is None:
        return ApproverCheck(PolicyResult.FAIL, ReasonCode.APPROVER_NOT_ELIGIBLE, UNREGISTERED)
    if level not in levels:
        return ApproverCheck(PolicyResult.FAIL, ReasonCode.APPROVER_NOT_ELIGIBLE, LEVEL_NOT_HELD)
    return ApproverCheck(PolicyResult.PASS, None, None)


def _unusable() -> ApproverCheck:
    return ApproverCheck(PolicyResult.ERROR, ReasonCode.EVIDENCE_UNRESOLVED, DIRECTORY_UNUSABLE)


def load_approver_directory(configuration: Configuration) -> ApproverDirectory:
    root = require_block(configuration, "approver_directory")
    return ApproverDirectory(
        info=_directory_info(child_block(root, "directory", "")),
        levels_by_approver=_approvers(root.get("approvers")),
    )


def directory_fault(info: DirectoryInfo) -> PolicyConfigError | None:
    """Why the directory may not support an ``ALLOW``, or None when it is enabled and accepted."""
    if not info.runtime_enabled:
        return _not_enabled("directory.runtime_enabled", "the directory is not runtime-enabled")
    recorded = (info.accepted_by, info.accepted_at, info.acceptance_evidence)
    if None in recorded:
        return _not_enabled("directory", "the acceptance record is incomplete")
    return None


def _not_enabled(path: str, detail: str) -> PolicyConfigError:
    return PolicyConfigError(ConfigErrorCode.POLICY_CONFIG_NOT_ENABLED, path, detail)


def _directory_info(block: Mapping[str, Any]) -> DirectoryInfo:
    path = "directory"
    return DirectoryInfo(
        id=text(block, "id", path),
        version=text(block, "version", path),
        runtime_enabled=flag(block, "runtime_enabled", path),
        accepted_by=optional_text(block, "accepted_by", path),
        accepted_at=optional_text(block, "accepted_at", path),
        acceptance_evidence=optional_text(block, "acceptance_evidence", path),
    )


def _approvers(value: object) -> Mapping[str, frozenset[str]]:
    """Each approver once, with the levels it holds. An approver may hold no level."""
    if not isinstance(value, list) or not value:
        raise missing("approvers", "the directory lists no approvers")
    levels: dict[str, frozenset[str]] = {}
    for index, entry in enumerate(value):
        path = f"approvers[{index}]"
        block = require_block(entry, path)
        ref = text(block, "approver_ref", path)
        if ref in levels:
            raise invalid(f"{path}.approver_ref", "is listed twice")
        levels[ref] = _levels(block.get("approval_levels"), f"{path}.approval_levels")
    return MappingProxyType(levels)


def _levels(value: object, path: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise invalid(path, "must be a list")
    if not all(isinstance(level, str) and level.strip() for level in value):
        raise invalid(path, "every level must be non-empty text")
    return frozenset(value)
