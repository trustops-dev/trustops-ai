"""Project observed approval pairs without running the workflow again."""

from dataclasses import dataclass

from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter

from .producer_observations import Admission, ApprovalInvocation, Observation, Return
from .workflow import ApprovalResult, CalculationResult

CREATE = "CREATE_APPROVAL_REQUEST"
OBSERVE = "OBSERVE_APPROVAL"
MODES = {CREATE, OBSERVE}


def nonblank(value: object) -> bool:
    return type(value) is str and bool(value.strip())


@dataclass
class ApprovalProjection:
    initial: Observation
    calculation: CalculationResult | None = None
    submission: ApprovalInvocation | None = None
    created_id: str | None = None
    created_sequence: int = 0

    def emit(self, emitter: ProcurementRuntimeEmitter, reply: Return) -> str | None:
        call = reply.call
        op = call.approval
        admission = self.initial.fact
        calc = self.calculation
        if (
            not isinstance(admission, Admission)
            or op is None
            or op.operation != call.operation
            or call.read_inputs
        ):
            raise ValueError("Missing approval evidence")
        args, ctx = op.arguments, op.trusted_context
        fields = {v.path: v.admitted for v in admission.fields}
        if (
            not nonblank(admission.approval_justification)
            or args.justification != admission.approval_justification
            or args.request_id != self.initial.request_id
            or ctx.request_revision != self.initial.revision
            or ctx.supplier_id != fields["/supplier_id"]
            or ctx.total_amount != fields["/total_amount"]
            or ctx.currency != fields["/currency"]
            or calc is None
            or calc.approval_required is not True
            or not nonblank(ctx.calculation_ref)
            or not nonblank(ctx.approval_level)
            or calc.request_revision != ctx.request_revision
            or calc.calculation_ref != ctx.calculation_ref
            or calc.approval_level != ctx.approval_level
            or op.is_retry is not False
            or type(op.attempt_number) is not int
            or op.attempt_number != 1
        ):
            raise ValueError("Approval does not match admission and calculation")
        create = op.operation == CREATE
        if create:
            if self.submission is not None or args.approval_request_id is not None:
                raise ValueError("Approval submission must be initial")
            self.submission = op
        else:
            if not nonblank(args.approval_request_id):
                raise ValueError("Missing approval identity")
            if self.submission is None:
                return None  # No verified historical receipt in this log.
            if (
                not op.matches_submission(self.submission)
                or args.approval_request_id != self.created_id
            ):
                raise ValueError("Unmatched approval observation")
        value = reply.value
        if reply.fault is not None or not isinstance(value, ApprovalResult):
            return None
        if value.status not in (
            ("PENDING",) if create else ("PENDING", "APPROVED", "DENIED", "CANCELLED")
        ):
            return None
        if (
            not nonblank(value.approval_request_id)
            or not nonblank(value.record_version)
            or type(value.decision_record_seq) is not int
            or value.decision_record_seq <= 0
            or (value.status == "APPROVED" and value.decision_record_seq <= self.created_sequence)
            or (not create and value.approval_request_id != self.created_id)
            or value.request_revision != ctx.request_revision
            or value.calculation_ref != ctx.calculation_ref
            or value.supplier_id != ctx.supplier_id
            or value.total_amount != ctx.total_amount
            or value.currency != ctx.currency
            or value.approval_level != ctx.approval_level
        ):
            raise ValueError("Inconsistent approval receipt")
        if create:
            self.created_id = value.approval_request_id
            self.created_sequence = value.decision_record_seq
        result_id = f"res_{call.call_id}"
        emitter.record_tool_call_and_result(
            call_id=call.call_id,
            tool_name="request_approval",
            arguments=args.public_arguments(),
            authorization_check_id=None,
            authorization_check_status="NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
            if create
            else "NOT_PERFORMED_READ_ONLY",
            execution_status="COMPLETED",
            side_effect_state="COMMITTED" if create else "NONE",
            result_id=result_id,
            result_payload={
                "status": value.status,
                "data": {
                    "approval_request_id": value.approval_request_id,
                    "decision_status": value.status,
                },
                "error": None,
            },
            result_latency_ms=reply.elapsed_ns // 1_000_000,
            call_extra_attributes={
                "trusted_runtime_context": {
                    "budget_context": {"operation_mode": op.operation},
                    "calculation_ref": ctx.calculation_ref,
                },
                "dispatch_claim_id": None,
                "dispatch_claim_consumption_ref": None,
                "retry_accounting": {"is_retry": op.is_retry, "attempt_number": op.attempt_number},
            },
        )
        return result_id
