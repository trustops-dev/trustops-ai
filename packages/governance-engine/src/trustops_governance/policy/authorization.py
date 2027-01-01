"""The pre-tool check a runtime calls before dispatching a purchase order.

It adds four things to the policy check: the source records the attempt names, the findings
that stop an ``ALLOW`` which could not be tied to exact values, the ``authorization_snapshot`` of
what was checked, and replay.

Source records (GD-24). The application's supplier and approval values are claims. The policies
judge the records looked up through the platform's ``EvidenceResolver`` instead, and the claims
are compared with those records (EC-01 to EC-04, EC-07). Governance derives the approval's
decision order, agreement and approver eligibility itself, against the approver directory.
Anything that does not resolve to exactly one readable record blocks. What was looked up, and
where each record came from, is reported in ``evidence_resolution``.

Replay (truth tables, AG-09): the same trace, proposal and attempt get the original answer back,
with the same ``check_id``. The input, the configuration and the approver directory must also be
the same. If any changed, there is no answer at all (``ReplayConflict``), so an earlier ``ALLOW``
is never handed out for other values or after the policy set or the directory was changed or
switched off. Records are looked up only when the attempt is first answered.

The check never consumes the dispatch claim. The runtime verifies currentness and consumes it
once, atomically, after an ``ALLOW`` (GD-28, GD-30).
"""

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from ..ports.check_ledger import AttemptKey, CheckLedger, RecordedCheck
from ..ports.evidence_resolver import EvidenceResolver
from .approval_evidence import DerivedApproval, derive_approval, derive_undecided
from .approval_rule import evaluate_approval
from .authorization_context import AuthorizationContext, parse_authorization_context
from .binding_findings import approval_requirement, binding_findings
from .boundary import check_outcome_to_dict, parse_check_input
from .canonical import digest
from .evidence import CREATE_PURCHASE_ORDER
from .evidence_consistency import attempt_findings, supplier_evidence
from .evidence_resolution import AttemptEvidence, resolution_report, resolve_attempt
from .input_readers import InvalidCheckInput
from .loader import Configuration
from .pre_tool_check import CheckInput, run_check
from .snapshot import build_snapshot

Clock = Callable[[], datetime]


class ReplayConflict(InvalidCheckInput):
    """This attempt was already answered for a different input or configuration. No verdict."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def authorize(
    check_input: Mapping[str, Any],
    configuration: Configuration,
    ledger: CheckLedger,
    clock: Clock = _utc_now,
    *,
    resolver: EvidenceResolver,
    approver_directory: Configuration,
) -> dict[str, Any]:
    """Answer one attempt once. Raising means no verdict, so nothing may be dispatched."""
    # Private copies: what is fingerprinted is exactly what is evaluated.
    given, active = copy.deepcopy(dict(check_input)), copy.deepcopy(configuration)
    directory = copy.deepcopy(approver_directory)
    parsed, context = parse_check_input(given), parse_authorization_context(given)
    if parsed.proposal.tool != CREATE_PURCHASE_ORDER:
        raise InvalidCheckInput(f"proposal.tool: only {CREATE_PURCHASE_ORDER} is authorized here")
    key = AttemptKey(context.trace_id, context.proposal_id, context.attempt_id)
    fingerprint = _fingerprint(given, active, directory)
    recorded = ledger.find(key)
    if recorded is None:
        check_id = _check_id(key, fingerprint)
        response = _evaluate(parsed, context, active, resolver, directory)
        response.update(check_id=check_id, evaluated_at=_timestamp(clock()))
        record = RecordedCheck(fingerprint, json.dumps(response))
        recorded = ledger.record_once(key, record)
    return _original_answer(recorded, fingerprint)


def _fingerprint(
    given: Mapping[str, Any], configuration: Configuration, directory: Configuration
) -> str:
    try:
        # A configuration may hold dates; repr keeps them distinct from the same words as text.
        return digest(
            {
                "input": digest(given),
                "configuration": digest(configuration, repr),
                "approver_directory": digest(directory, repr),
            }
        )
    except (TypeError, ValueError) as error:
        raise InvalidCheckInput(f"the check cannot be encoded: {error}") from None


def _check_id(key: AttemptKey, fingerprint: str) -> str:
    """Derived, not random: the same attempt keeps its id even if the ledger was lost."""
    identity = [key.trace_id, key.proposal_id, key.attempt_id, fingerprint]
    return "chk_" + digest(identity).removeprefix("sha256:")[:32]


def _evaluate(
    check_input: CheckInput,
    context: AuthorizationContext,
    configuration: Configuration,
    resolver: EvidenceResolver,
    directory: Configuration,
) -> dict[str, Any]:
    # Governance's own answer to "is approval required?", from the amount alone (contract §5.1).
    requirement = evaluate_approval(check_input.proposal, None, configuration)
    required, rule_version = approval_requirement(requirement), requirement.policy_version
    named = bool(required) and context.approval_record is not None
    evidence = resolve_attempt(resolver, check_input, context, look_up_approval=named)
    derived = _derive_approval(evidence, directory, rule_version)
    supplier = evidence.supplier.resolved.record
    # What the policies judge: the source records, never the application's copies.
    judged = replace(
        check_input,
        supplier=None if supplier is None else supplier_evidence(supplier),
        supplier_unresolved=supplier is None,
        approval=None if derived is None else derived.evidence,
        approval_unresolved=derived is not None and derived.evidence is None,
    )
    consistency = attempt_findings(evidence, derived, check_input, context, required, rule_version)
    found = binding_findings(judged, context, requirement)
    findings = judged.findings
    new = tuple(dict.fromkeys((*consistency, *found)))
    combined = (*findings.evidence_consistency_findings, *new)
    checked = replace(judged, findings=replace(findings, evidence_consistency_findings=combined))
    outcome = run_check(checked, configuration)
    return {
        **check_outcome_to_dict(outcome),
        "evidence_consistency_findings": list(combined),
        "evidence_resolution": resolution_report(evidence, derived),
        "authorization_snapshot": build_snapshot(checked, context, outcome, required),
    }


def _derive_approval(
    evidence: AttemptEvidence, directory: Configuration, rule_version: str | None
) -> DerivedApproval | None:
    """None when no approval was looked up. Without a decision event only the record is judged."""
    if evidence.approval_record is None:
        return None
    sources = evidence.approval_sources
    if sources is None:
        return derive_undecided(evidence.approval_record.resolved)
    return derive_approval(sources, directory, rule_version)


def _timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _original_answer(recorded: RecordedCheck, fingerprint: str) -> dict[str, Any]:
    if recorded.fingerprint != fingerprint:
        raise ReplayConflict("the attempt was already answered for a different check")
    answer: dict[str, Any] = json.loads(recorded.response_json)
    return answer
