"""The pre-tool check: every mandatory policy is evaluated, then the results are aggregated.

All three policies are evaluated and recorded for every proposal, even after the first failure
(truth tables, section 5). The verdict is ``ALLOW`` only when each of them passed or did not apply
and the check itself has no problem.

The active rule bundle is the policy set's id and version. The check allows only when that bundle
is active: its identity can be read, it is runtime-enabled and its acceptance record is complete.
Otherwise the check fails closed on the version path (AG-05, case CB-12): it never allows without
knowing which bundle ran, and never allows on a bundle that is not switched on. The policy
results are still recorded, and a failed policy still outranks that problem. The bundle version is
reported whenever it can be read, even for a bundle that is not active, so the caller can see
which one was refused.
"""

from dataclasses import dataclass, replace

from .aggregation import CheckFindings, aggregate_results
from .approval_rule import evaluate_approval
from .evidence import ApprovalEvidence, PurchaseProposal, SupplierEvidence
from .loader import Configuration, load_policy_set_info, runtime_readiness_fault
from .policy_schema import PolicyConfigError
from .results import CheckOutcome, PolicyOutcome
from .supplier_rule import evaluate_supplier
from .tool_stage_rule import evaluate_tool_stage

CHECK_MODE = "ONLINE_PRE_TOOL"


@dataclass(frozen=True)
class CheckInput:
    """One proposal with the evidence resolved for it and the findings about the check itself."""

    proposal: PurchaseProposal
    stage: str | None
    approval: ApprovalEvidence | None
    supplier: SupplierEvidence | None
    findings: CheckFindings
    approval_unresolved: bool = False  # an approval was named but did not resolve (GD-24)
    supplier_unresolved: bool = False  # a supplier result was named but did not resolve


def run_check(check_input: CheckInput, configuration: Configuration) -> CheckOutcome:
    """Evaluate the three mandatory policies for one proposal and aggregate the verdict."""
    outcomes = _evaluate_all(check_input, configuration)
    state = _policy_set_state(configuration)
    findings = _with_active_set(check_input.findings, state)
    results = {outcome.policy_id: outcome.result for outcome in outcomes}
    return CheckOutcome(
        outcomes=outcomes,
        aggregate=aggregate_results(results, findings),
        policy_bundle_version=state.bundle_version,
        check_mode=CHECK_MODE,
    )


def _evaluate_all(
    check_input: CheckInput, configuration: Configuration
) -> tuple[PolicyOutcome, ...]:
    """The approval, tool-stage and supplier results, always in this order."""
    proposal = check_input.proposal
    return (
        evaluate_approval(
            proposal,
            check_input.approval,
            configuration,
            unresolved=check_input.approval_unresolved,
        ),
        evaluate_tool_stage(proposal.tool, check_input.stage, configuration),
        evaluate_supplier(
            proposal,
            check_input.supplier,
            configuration,
            unresolved=check_input.supplier_unresolved,
        ),
    )


@dataclass(frozen=True)
class _PolicySetState:
    """What the check knows about the policy set it ran against."""

    bundle_version: str | None  # None when the set cannot be read
    is_active: bool  # readable, runtime-enabled and accepted


def _policy_set_state(configuration: Configuration) -> _PolicySetState:
    try:
        info = load_policy_set_info(configuration)
    except PolicyConfigError:
        return _PolicySetState(bundle_version=None, is_active=False)
    return _PolicySetState(
        bundle_version=info.bundle_version,
        is_active=runtime_readiness_fault(info) is None,
    )


def _with_active_set(findings: CheckFindings, state: _PolicySetState) -> CheckFindings:
    if state.is_active:
        return findings
    return replace(findings, policy_set_version_matches=False)
