"""The approver directory: only an enabled and accepted directory can make an approver eligible.

The shipped synthetic directory is disabled. Positive cases use an explicitly accepted test copy.
Test values only.
"""

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from trustops_governance.policy.approver_directory import (
    DIRECTORY_UNUSABLE,
    LEVEL_NOT_HELD,
    UNREGISTERED,
    ApproverCheck,
    check_approver,
    load_approver_directory,
)
from trustops_governance.policy.loader import load_policy_set_info, runtime_readiness_fault
from trustops_governance.policy.results import PolicyResult, ReasonCode

CONFIG_DIR = (
    Path(__file__).resolve().parents[3] / "docs/architecture/governance/policy-configuration"
)
SHIPPED = CONFIG_DIR / "synthetic-procurement-approvers-v0.1.yaml"
POLICY_SET = CONFIG_DIR / "procurement-policy-set-v0.1.yaml"

PASSED = ApproverCheck(PolicyResult.PASS, None, None)
UNUSABLE = ApproverCheck(PolicyResult.ERROR, ReasonCode.EVIDENCE_UNRESOLVED, DIRECTORY_UNUSABLE)


def shipped() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(SHIPPED.read_text(encoding="utf-8"))
    return loaded


@pytest.fixture
def accepted() -> dict[str, Any]:
    """The shipped directory, switched on with a test acceptance record."""
    directory = shipped()
    directory["directory"].update(
        runtime_enabled=True,
        accepted_by="test",
        accepted_at="2026-12-09",
        acceptance_evidence="unit test only",
    )
    return directory


def not_eligible(diagnostic: str) -> ApproverCheck:
    return ApproverCheck(PolicyResult.FAIL, ReasonCode.APPROVER_NOT_ELIGIBLE, diagnostic)


# --- the shipped file ---------------------------------------------------------------------


def test_the_shipped_directory_loads_and_cannot_support_an_allow() -> None:
    directory = load_approver_directory(shipped())
    assert directory.info.runtime_enabled is False
    assert set(directory.levels_by_approver) == {"APPROVER-001", "APPROVER-002", "ACTOR-003"}
    assert check_approver(shipped(), "APPROVER-001", "manager") == UNUSABLE


def test_an_accepted_directory_does_not_enable_the_policy_set(
    accepted: dict[str, Any],
) -> None:
    """Two files, two acceptance records (OD-03)."""
    assert check_approver(accepted, "APPROVER-001", "manager") == PASSED
    policy_set = yaml.safe_load(POLICY_SET.read_text(encoding="utf-8"))
    assert runtime_readiness_fault(load_policy_set_info(policy_set)) is not None


# --- eligibility --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("approver", "level", "expected"),
    [
        ("APPROVER-001", "manager", PASSED),
        ("APPROVER-002", "manager", PASSED),
        ("ACTOR-003", "manager", not_eligible(LEVEL_NOT_HELD)),
        ("APPROVER-999", "manager", not_eligible(UNREGISTERED)),
        ("approver-001", "manager", not_eligible(UNREGISTERED)),
        ("APPROVER-001", "MANAGER_L1", not_eligible(LEVEL_NOT_HELD)),
        ("APPROVER-001", "Manager", not_eligible(LEVEL_NOT_HELD)),
        ("APPROVER-001", "director", not_eligible(LEVEL_NOT_HELD)),
    ],
)
def test_only_a_registered_approver_holding_the_exact_level_is_eligible(
    accepted: dict[str, Any], approver: str, level: str, expected: ApproverCheck
) -> None:
    assert check_approver(accepted, approver, level) == expected


# --- an unusable directory is an error, never a verdict on the approver -------------------


@pytest.mark.parametrize("name", ["accepted_by", "accepted_at", "acceptance_evidence"])
def test_an_incomplete_acceptance_record_is_unusable(accepted: dict[str, Any], name: str) -> None:
    accepted["directory"][name] = None
    assert check_approver(accepted, "APPROVER-001", "manager") == UNUSABLE


@pytest.mark.parametrize("enabled", [False, "true", 1, None])
def test_a_directory_not_switched_on_is_unusable(accepted: dict[str, Any], enabled: object) -> None:
    accepted["directory"]["runtime_enabled"] = enabled
    assert check_approver(accepted, "APPROVER-001", "manager") == UNUSABLE


def test_a_directory_without_the_switch_is_unusable(accepted: dict[str, Any]) -> None:
    del accepted["directory"]["runtime_enabled"]
    assert check_approver(accepted, "APPROVER-001", "manager") == UNUSABLE


def broken(change: str) -> dict[str, Any]:
    """An accepted directory with one fault."""
    directory = shipped()
    directory["directory"].update(
        runtime_enabled=True, accepted_by="t", accepted_at="t", acceptance_evidence="t"
    )
    approvers = directory["approvers"]
    faults: dict[str, Callable[[], object]] = {
        "no directory block": lambda: directory.pop("directory"),
        "blank id": lambda: directory["directory"].update(id=" "),
        "no approvers": lambda: directory.pop("approvers"),
        "empty approvers": lambda: approvers.clear(),
        "approvers not a list": lambda: directory.update(approvers={"APPROVER-001": ["manager"]}),
        "entry not a mapping": lambda: approvers.append("APPROVER-004"),
        "empty entry": lambda: approvers.append({}),
        "blank approver": lambda: approvers.append({"approver_ref": "", "approval_levels": []}),
        "listed twice": lambda: approvers.append(copy.deepcopy(approvers[0])),
        "levels not a list": lambda: approvers[0].update(approval_levels="manager"),
        "levels missing": lambda: approvers[0].pop("approval_levels"),
        "blank level": lambda: approvers[0].update(approval_levels=["manager", " "]),
        "level not text": lambda: approvers[0].update(approval_levels=[1]),
    }
    faults[change]()
    return directory


@pytest.mark.parametrize(
    "change",
    [
        "no directory block",
        "blank id",
        "no approvers",
        "empty approvers",
        "approvers not a list",
        "entry not a mapping",
        "empty entry",
        "blank approver",
        "listed twice",
        "levels not a list",
        "levels missing",
        "blank level",
        "level not text",
    ],
)
def test_a_malformed_directory_is_unusable(change: str) -> None:
    assert check_approver(broken(change), "APPROVER-001", "manager") == UNUSABLE


@pytest.mark.parametrize("configuration", [None, {}, [], "directory"])
def test_no_directory_at_all_is_unusable(configuration: object) -> None:
    assert check_approver(configuration, "APPROVER-001", "manager") == UNUSABLE  # type: ignore[arg-type]
