"""The pre-tool check a runtime calls before dispatching a purchase order.

It adds three things to the policy check: the findings that stop an ``ALLOW`` which could not be
tied to exact values, the ``authorization_snapshot`` of what was checked, and replay.

Replay (truth tables, AG-09): the same trace, proposal and attempt get the original answer back,
with the same ``check_id``. The input and the configuration must also be the same. If either
changed, there is no answer at all (``ReplayConflict``), so an earlier ``ALLOW`` is never handed
out for other values or after the policy set was changed or switched off.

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
from .approval_rule import evaluate_approval
from .authorization_context import AuthorizationContext, parse_authorization_context
from .binding_findings import approval_requirement, binding_findings
from .boundary import check_outcome_to_dict, parse_check_input
from .canonical import digest
from .evidence import CREATE_PURCHASE_ORDER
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
) -> dict[str, Any]:
    """Answer one attempt once. Raising means no verdict, so nothing may be dispatched."""
    # Private copies: what is fingerprinted is exactly what is evaluated.
    given, active = copy.deepcopy(dict(check_input)), copy.deepcopy(configuration)
    parsed, context = parse_check_input(given), parse_authorization_context(given)
    if parsed.proposal.tool != CREATE_PURCHASE_ORDER:
        raise InvalidCheckInput(f"proposal.tool: only {CREATE_PURCHASE_ORDER} is authorized here")
    key = AttemptKey(context.trace_id, context.proposal_id, context.attempt_id)
    fingerprint = _fingerprint(given, active)
    recorded = ledger.find(key)
    if recorded is None:
        check_id = _check_id(key, fingerprint)
        response = _evaluate(parsed, context, active)
        response.update(check_id=check_id, evaluated_at=_timestamp(clock()))
        record = RecordedCheck(fingerprint, json.dumps(response))
        recorded = ledger.record_once(key, record)
    return _original_answer(recorded, fingerprint)


def _fingerprint(given: Mapping[str, Any], configuration: Configuration) -> str:
    try:
        # A configuration may hold dates; repr keeps them distinct from the same words as text.
        return digest({"input": digest(given), "configuration": digest(configuration, repr)})
    except (TypeError, ValueError) as error:
        raise InvalidCheckInput(f"the check cannot be encoded: {error}") from None


def _check_id(key: AttemptKey, fingerprint: str) -> str:
    """Derived, not random: the same attempt keeps its id even if the ledger was lost."""
    identity = [key.trace_id, key.proposal_id, key.attempt_id, fingerprint]
    return "chk_" + digest(identity).removeprefix("sha256:")[:32]


def _evaluate(
    check_input: CheckInput, context: AuthorizationContext, configuration: Configuration
) -> dict[str, Any]:
    approval = evaluate_approval(check_input.proposal, check_input.approval, configuration)
    found = binding_findings(check_input, context, approval)
    findings = check_input.findings
    combined = (*findings.evidence_consistency_findings, *found)
    checked = replace(
        check_input, findings=replace(findings, evidence_consistency_findings=combined)
    )
    outcome = run_check(checked, configuration)
    return {
        **check_outcome_to_dict(outcome),
        "evidence_consistency_findings": list(combined),
        "authorization_snapshot": build_snapshot(
            checked, context, outcome, approval_requirement(approval)
        ),
    }


def _timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _original_answer(recorded: RecordedCheck, fingerprint: str) -> dict[str, Any]:
    if recorded.fingerprint != fingerprint:
        raise ReplayConflict("the attempt was already answered for a different check")
    answer: dict[str, Any] = json.loads(recorded.response_json)
    return answer
