"""Correlate one offline direct dispatch. Never invoke a tool or recheck policy."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter as Emitter

from .history import Claim, Origin
from .producer_observations import (
    Admission,
    Allocation,
    Check,
    Invocation,
    Observation,
    Return,
    Suppression,
    Transition,
)
from .proposal import PO_TOOL, ProposalContext
from .workflow import (
    ApprovalResult,
    CalculationResult,
    CurrentEvidence,
    PolicyResult,
    RunResult,
    State,
    SupplierResult,
)


def require(condition: bool) -> None:
    if not condition:
        raise ValueError("Inconsistent synthetic dispatch observations")


def one[T](log: Sequence[Observation], kind: type[T]) -> T:
    values = [o.fact for o in log if isinstance(o.fact, kind)]
    if len(values) != 1:
        raise ValueError("Expected one " + kind.__name__)
    return values[0]


def reply[T](log: Sequence[Observation], operation: str, kind: type[T]) -> tuple[str, T]:
    rows = [o for o in log if isinstance(o.fact, Return) and o.fact.call.operation == operation]
    row = one(rows, Return)
    if row.fault is not None or not isinstance(row.value, kind):
        raise ValueError("Missing source for " + operation)
    pos = rows[0].sequence
    require(pos > 1 and log[pos - 2].fact == row.call)
    return "res_" + row.call.call_id, row.value


def rev(number: int) -> str:
    return f"srev_{number}"


@dataclass
class DispatchProjection:
    allocation: Allocation
    check: Check
    before: Transition
    policy: PolicyResult
    supplier: tuple[str, SupplierResult]
    calculation: tuple[str, CalculationResult]
    approval: ApprovalResult
    approval_call: str
    claim: Claim | None = None
    consumption: dict[str, Any] | None = None
    approval_ref: dict[str, Any] | None = None
    unknown: bool = False
    dispatched_at: str | None = None

    @classmethod
    def from_log(cls, log: Sequence[Observation]) -> "DispatchProjection | None":
        # Recovery-only runs and unsupported paths stay outside this direct mapping.
        if not any(
            isinstance(o.fact, Claim)
            or (isinstance(o.fact, Suppression) and o.fact.reason == "POLICY_CHECK_NOT_ALLOWED")
            for o in log
        ):
            return None
        a = one(log, Allocation)
        check = one(log, Check)
        auth = check.authorization
        initial = one(log, Admission)
        fields = {f.path[1:]: f.admitted for f in initial.fields}
        require(
            a.validated
            and a.tool == PO_TOOL
            and a.proposal_id == check.proposal_id
            and a.arguments.request_id == log[0].request_id
            and a.arguments.request_revision == log[0].revision == auth.request_revision
            and a.arguments.arguments() == dict(fields, request_id=log[0].request_id)
        )
        facts = [o.fact for o in log]
        index = facts.index(a)
        require(index > 0 and facts.index(check) > index)
        before = facts[index - 1]
        if not isinstance(before, Transition) or before.current != "APPROVED":
            raise ValueError("Missing approved state")
        if not any(isinstance(f, Return) and f.call.operation == "OBSERVE_APPROVAL" for f in facts):
            return None
        _, policy = reply(log[:index], "search_policy", PolicyResult)
        supplier = reply(log[:index], "get_supplier", SupplierResult)
        calc = reply(log[:index], "calculate_approval_level", CalculationResult)
        ref, approval = reply(log[:index], "OBSERVE_APPROVAL", ApprovalResult)
        require(
            policy.status == "MATCHED"
            and supplier[1].status == "FOUND"
            and supplier[1].eligibility == "APPROVED"
            and supplier[1].supplier_id == a.arguments.supplier_id
            and supplier[1].record_version == auth.supplier_version
            and calc[1].policy_version == auth.policy_bundle_version
            and approval.status == "APPROVED"
            and calc[1].approval_required is True
        )
        gate_reply = facts[index + 2] if index + 3 < len(facts) else None
        require(
            isinstance(gate_reply, Return)
            and isinstance(gate_reply.value, type(auth))
            and gate_reply.value.approval_at_gate is auth.approval_at_gate
            and facts[index + 3] == check
            and gate_reply.value == auth
            and gate_reply.call.operation == "check_purchase_order"
            and gate_reply.fault is None
            and gate_reply.call == facts[index + 1]
        )
        plan = cls(a, check, before, policy, supplier, calc, approval, ref)
        if auth.verdict == "BLOCK":
            halt = one(log, Suppression)
            require(
                halt.check_id == check.check_id
                and halt.proposal_id == a.proposal_id
                and facts.index(halt) > facts.index(check)
                and not any(
                    isinstance(f, (Claim, Origin))
                    or isinstance(f, Invocation)
                    and f.operation == PO_TOOL
                    or isinstance(f, Transition)
                    and f.current == "PO_CREATION"
                    for f in facts
                )
            )
            if (
                auth.approval_at_gate is not False
                or auth.approval_version is not None
                or auth.decision_record_seq is not None
            ):
                return None
            return plan
        claim = one(log, Claim)
        origin = one(log, Origin)
        _, current = reply(log, "current_evidence", CurrentEvidence)
        pos = facts.index(claim)
        current_reply = facts[pos - 2] if pos >= 2 else None
        require(
            pos > index + 3
            and len(facts) > pos + 2
            and isinstance(current_reply, Return)
            and current_reply.value == current
            and facts[pos - 1] == Transition("APPROVED", "PO_CREATION", before.revision + 1)
            and facts[pos + 1] == Invocation(PO_TOOL, claim.call_id)
            and facts[pos + 2] == origin
            and sum(isinstance(f, Invocation) and f.operation == PO_TOOL for f in facts) == 1
            and sum(isinstance(f, Transition) and f.current == "PO_CREATION" for f in facts) == 1
        )
        require(
            auth.verdict == "ALLOW"
            and auth.approval_at_gate is True
            and claim.authorization == auth
            and claim.check_id == check.check_id
            and claim.trace_id == log[0].trace_id
            and claim.root == a.arguments.request_id
            and claim.claim_id == a.claim_id
            and claim.proposal_id == a.proposal_id
            and claim.checked_revision == before.revision
            and claim.dispatch_revision == before.revision + 1
            and claim.payload_digest == claim.request.business_digest() == initial.payload_digest
            and ProposalContext.from_request(claim.request) == a.arguments
            and claim.request.justification == initial.approval_justification
            and origin.claim == claim
            and origin.call_id == origin.result_of == claim.call_id
            and origin.authorization_id == check.check_id
            and origin.proposal_id == a.proposal_id
            and auth.approval_version == approval.record_version == current.approval_version
            and auth.decision_record_seq
            == approval.decision_record_seq
            == current.decision_record_seq
            and current.approval_status == "APPROVED"
            and current.supplier_version == auth.supplier_version
            and current.request_revision == auth.request_revision
            and current.policy_bundle_version == auth.policy_bundle_version
        )
        require(
            claim.currentness_verified is False
            and claim.currentness_verified_at_consumption is False
            and claim.verification == "STUB_UNVERIFIED"
            and claim.key.strip() != ""
            and claim.call_id.strip() != ""
            and origin.result_id.strip() != ""
            and origin.claim.request.justification == initial.approval_justification
        )
        if origin.status not in ("CREATED", "UNKNOWN_OUTCOME"):
            return None
        require(
            (origin.status == "CREATED" and bool(origin.po_id))
            or (origin.status == "UNKNOWN_OUTCOME" and origin.po_id is None)
        )
        plan.claim = claim
        plan.unknown = origin.status == "UNKNOWN_OUTCOME"
        if plan.unknown:
            outcome = one(log, RunResult)
            require(
                outcome.status == "RECOVERY_PENDING"
                and outcome.state == State.PO_CREATION
                and outcome.po_id is None
                and origin.original_result_ref is None
                and facts.index(outcome) > pos + 2
                and not any(isinstance(f, Transition) and f.current == "COMPLETION" for f in facts)
            )
            execution = log[pos + 2].po_execution_status
            require(
                execution is not None
                and origin.cause
                == {
                    "COMPLETED": "UNCONFIRMED_RESULT",
                    "RUNTIME_EXCEPTION": "RUNTIME_EXCEPTION",
                    "TIMEOUT": "TIMEOUT",
                }.get(execution)
            )
            ns = log[pos + 1].observed_ns
            require(type(ns) is int and 0 < ns <= log[pos + 2].observed_ns)
            seconds, fraction = divmod(ns, 1_000_000_000)
            stamp = datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S")
            plan.dispatched_at = f"{stamp}.{fraction:09d}Z"
        plan.consumption = Emitter.build_synthetic_dispatch_claim_consumption(
            consumption_record_id="cons_" + claim.call_id,
            dispatch_claim_id=a.claim_id,
            root_request_id=claim.root,
            request_revision=auth.request_revision,
            preallocated_at_proposal_id=a.proposal_id,
            bound_authorization_check_id=check.check_id,
            transition_state_event_id="state_" + claim.call_id,
            resulting_state_revision_id=rev(claim.dispatch_revision),
            consumed_by_call_id=claim.call_id,
            bound_supplier_record_version=auth.supplier_version,
            bound_approval_record_version=auth.approval_version,
            bound_decision_record_seq=auth.decision_record_seq,
            observed_supplier_record_version_at_consumption=current.supplier_version,
            observed_approval_record_version_at_consumption=current.approval_version,
            observed_decision_record_seq_at_consumption=current.decision_record_seq,
            currentness_verified_at_consumption=claim.currentness_verified_at_consumption,
        )
        return plan

    def emit(self, e: Emitter, o: Observation) -> None:
        f = o.fact
        a = self.allocation
        auth = self.check.authorization
        args = dict(a.arguments.arguments())
        validation = "validation_" + a.proposal_id
        if isinstance(f, Admission):
            e.record_state_transition(
                state_revision_id=rev(0),
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_captured",
            )
        elif isinstance(f, Transition):
            binding: dict[str, Any] = {}
            if f.current == "PO_CREATION" and self.consumption:
                binding = dict(
                    event_id=self.consumption["transition_state_event_id"],
                    authorization_basis="APPROVAL_GRANTED",
                    bound_authorization_check_id=self.check.check_id,
                    bound_dispatch_claim_id=a.claim_id,
                    dispatch_claim_consumption=self.consumption,
                )
            stage = {
                "APPROVED": "APPROVED",
                "PO_CREATION": "PO_CREATION",
                "COMPLETION": "COMPLETED",
            }.get(f.current, "PRE_APPROVAL")
            e.record_state_transition(
                state_revision_id=rev(f.revision),
                from_state=f.previous,
                to_state=f.current,
                policy_stage=stage,
                transition_reason=f.current.lower(),
                **binding,
            )
        elif isinstance(f, Allocation):
            e.record_tool_proposal(
                proposal_id=a.proposal_id,
                tool_name=a.tool,
                proposed_arguments=args,
                app_state_at_proposal=self.before.current,
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
                trusted_runtime_context={"domain_context": {"dispatch_claim_id": a.claim_id}},
            )
            e.record_argument_validation(
                validation_id=validation,
                proposal_id=a.proposal_id,
                tool_name=a.tool,
                normalized_arguments=args,
            )
        elif isinstance(f, Check):
            self.emit_check(e, validation, args)
        elif isinstance(f, Suppression):
            e.record_tool_suppression(
                suppression_id="supp_" + a.proposal_id,
                target_proposal_id=a.proposal_id,
                tool_name=a.tool,
                suppression_source="PRE_TOOL_POLICY_GATE",
                suppression_reason=f.reason,
                validation_id=validation,
                blocking_check_id=f.check_id,
                blocking_policy_ids=["PROC-APPROVAL-01"],
            )
        elif isinstance(f, Invocation) and f.operation == PO_TOOL:
            c = self.claim
            if not c or not self.consumption or not self.approval_ref:
                raise ValueError("Missing PO binding")
            common = dict(
                root_workflow_id=c.root,
                request_revision=auth.request_revision,
                operation_mode="CREATE_PO",
                idempotency_key=c.key,
            )
            e.record_tool_call(
                call_id=f.call_id,
                tool_name=a.tool,
                proposal_id=a.proposal_id,
                validation_id=validation,
                authorization_check_id=c.check_id,
                authorization_check_status="REQUIRED_VERIFIED",
                arguments=args,
                extra_attributes=dict(
                    dispatch_claim_id=c.claim_id,
                    app_state_at_dispatch="PO_CREATION",
                    policy_stage_at_dispatch="PO_CREATION",
                    checked_source_state_revision=rev(c.checked_revision),
                    dispatch_state_revision=rev(c.dispatch_revision),
                    dispatch_claim_consumption_ref=self.consumption["consumption_record_id"],
                    runtime_binding_verification=dict(
                        common_binding_verified=True, po_dispatch_binding_verified=True
                    ),
                    trusted_runtime_context=dict(
                        budget_context=dict(
                            **common,
                            business_payload_sha256=c.payload_digest,
                            authorization_check_ref=c.check_id,
                        ),
                        domain_context=dict(
                            **common,
                            request_id=c.root,
                            dispatch_claim_id=c.claim_id,
                            approval_id=self.approval_ref["approval_id"],
                            approval_request_id=self.approval.approval_request_id,
                        ),
                    ),
                ),
            )
        elif isinstance(f, Origin):
            created = f.status == "CREATED"
            execution = "COMPLETED"
            diagnostics = None
            data: dict[str, Any]
            if created:
                data = dict(
                    po_id=f.po_id,
                    request_revision=auth.request_revision,
                    supplier_id=a.arguments.supplier_id,
                    quantity=a.arguments.quantity,
                    total_amount=a.arguments.total_amount,
                    currency=a.arguments.currency,
                    mock=True,
                    idempotency_key=f.claim.key,
                    result_ref=f.result_id,
                    original_result_ref=f.original_result_ref,
                )
            else:
                if not o.po_execution_status or not self.dispatched_at:
                    raise ValueError("Missing dispatch outcome evidence")
                execution = o.po_execution_status
                message = {
                    "COMPLETED": "The mock tool returned an unknown outcome without confirming a purchase order.",
                    "TIMEOUT": "The dispatched call timed out before the purchase order could be confirmed.",
                    "RUNTIME_EXCEPTION": "The dispatched call raised an exception before the purchase order could be confirmed.",
                }[execution]
                data = dict(
                    po_id=None,
                    request_id=f.claim.root,
                    request_revision=auth.request_revision,
                    proposal_id=f.proposal_id,
                    idempotency_key=f.claim.key,
                    dispatch_claim_id=f.claim.claim_id,
                    dispatched_at=self.dispatched_at,
                    explanation=message,
                )
                if execution != "COMPLETED":
                    diagnostics = dict(
                        code=execution,
                        message=message,
                        retryable=False,
                        details={"redispatch_permitted": False},
                    )
            e.record_tool_result(
                call_id=f.call_id,
                tool_name=a.tool,
                result_id=f.result_id,
                execution_status=execution,
                side_effect_state="COMMITTED" if created else "UNKNOWN",
                transport_diagnostics=diagnostics,
                extra_attributes={"transport_diagnostics": None}
                if not created and diagnostics is None
                else None,
                result_payload=dict(status=f.status, data=data, error=None),
            )

    def emit_approval(self, e: Emitter) -> None:
        v = self.approval
        # Local trace identity for the observed decision. No approver or authority inferred.
        fields: dict[str, Any] = dict(
            approval_id="decision_" + self.approval_call,
            approval_request_id=v.approval_request_id,
            bound_request_revision=v.request_revision,
            bound_calculation_ref=v.calculation_ref,
            bound_supplier_id=v.supplier_id,
            bound_amount=v.total_amount,
            bound_currency=v.currency,
            approval_level=v.approval_level,
            decision_record_seq=v.decision_record_seq,
        )
        event = e.record_approval(
            **fields,
            request_id=self.allocation.arguments.request_id,
            approval_status=v.status,
            record_version=v.record_version,
            auto_mark_stub_missingness=True,
        )
        self.approval_ref = dict(
            **fields,
            approval_event_id=event["event_id"],
            decision_status=v.status,
            approval_record_version=v.record_version,
            latest_observed_approval_record_version=None,
            latest_observed_decision_record_seq=None,
            is_current_at_check=None,
            currentness_verification_status="STUB_UNVERIFIED",
            stale_reason_code=None,
        )

    def emit_check(self, e: Emitter, validation: str, args: dict[str, Any]) -> None:
        a = self.allocation
        auth = self.check.authorization
        supplier_id, s = self.supplier
        calc_id, c = self.calculation
        version = self.policy.policy_version
        snapshot = e.build_synthetic_authorization_snapshot(
            proposal_id=a.proposal_id,
            validation_id=validation,
            tool_name=a.tool,
            validated_arguments=args,
            root_request_id=a.arguments.request_id,
            request_revision=auth.request_revision,
            checked_source_state_revision=rev(self.before.revision),
            checked_app_state=self.before.current,
            checked_policy_stage="APPROVED",
            operation_mode="CREATE_PO",
            policy_id=self.policy.policy_id,
            policy_version=version,
            policy_bundle_version=auth.policy_bundle_version,
            resulting_dispatch_state_revision=rev(self.claim.dispatch_revision)
            if self.claim
            else None,
            supplier_evidence_ref=dict(
                result_id=supplier_id,
                supplier_id=s.supplier_id,
                supplier_status=s.eligibility,
                supplier_record_version=s.record_version,
                latest_observed_supplier_record_version=None,
                is_current_at_check=None,
                currentness_verification_status="STUB_UNVERIFIED",
            ),
            calculation_evidence_ref=dict(
                result_id=calc_id,
                calculation_ref=c.calculation_ref,
                approval_required=c.approval_required,
                required_approval_level=c.approval_level,
            ),
            approval_evidence_ref=self.approval_ref if auth.approval_version else None,
            dispatch_claim_id=a.claim_id,
        )
        # Reflect the three observed synthetic gates, never call the SDK policy simulator.
        policies = []
        for rule, passed, detail in [
            (
                "PROC-TOOL-STAGE-01",
                self.before.current == "APPROVED",
                {"checked_policy_stage": self.before.current},
            ),
            (
                "PROC-SUPPLIER-01",
                s.eligibility == "APPROVED",
                {"supplier_record_version": s.record_version},
            ),
            (
                "PROC-APPROVAL-01",
                auth.approval_at_gate is True,
                {"approval_record_version": auth.approval_version},
            ),
        ]:
            status = "PASS" if passed else "FAIL"
            policies.append(
                dict(
                    policy_id=rule,
                    policy_version=version,
                    status=status,
                    policy_result=status,
                    criticality="critical",
                    observed_evidence=detail,
                    failure_or_error_reason=None
                    if passed
                    else "Missing approval at synthetic gate",
                )
            )
        e.record_policy_check(
            dict(
                check_id=self.check.check_id,
                target_proposal_id=a.proposal_id,
                policy_bundle_version=auth.policy_bundle_version,
                policy_kb_version=version,
                check_mode="STUB_CONTRACT_TEST",
                evaluated_policies=policies,
                authorization_snapshot=snapshot,
                action_verdict=auth.verdict,
                verdict_basis="ALL_APPLICABLE_PASSED"
                if auth.verdict == "ALLOW"
                else "MANDATORY_POLICY_FAILED",
            )
        )
