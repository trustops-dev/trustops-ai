"""Application-owned projection of admitted synthetic Procurement evidence."""

from collections.abc import Sequence
from hashlib import sha256
from importlib.metadata import version
from typing import Any

from trustops_sdk import SDK_VERSION, SdkConfig, TrustOpsClient
from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter

from .approval_projection import MODES, ApprovalProjection
from .dispatch_projection import DispatchProjection
from .history import Claim
from .offline import validate_recovery_delivery
from .policy_review import PolicyReviewEvidence
from .producer_observations import (
    Admission,
    Delivery,
    Invocation,
    Observation,
    Recovery,
    Return,
    Suppression,
    Transition,
)
from .recovery_projection import project_recovery
from .workflow import CalculationResult, PolicyResult, RunResult, SupplierResult, canonical_money

_SOURCE_TYPES = {
    "fixture": "PROGRAMMATIC_FIXTURE",
    "json": "SYNTHETIC_JSON_FILE",
    "application": "TYPED_RUNTIME_OBJECT",
}
_SOURCE_REFS = {
    "fixture": "fixture:procurement-scenario",
    "json": "fixture:synthetic-json-request",
    "application": "runtime:purchase-request",
}


def build_observed_request(
    observation: Observation, *, source_ref: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the SDK request from the initial admission, before starting the trace."""
    admission = observation.fact
    if (
        not isinstance(admission, Admission)
        or observation.sequence != 1
        or observation.request_id is None
        or observation.revision is None
    ):
        raise ValueError("Initial admitted request observation required")

    if len(admission.fields) != 5 or {field.path for field in admission.fields} != {
        "/item_description",
        "/quantity",
        "/total_amount",
        "/currency",
        "/supplier_id",
    }:
        raise ValueError("Admission must contain the five unique purchase fields")
    canonical = {field.path.removeprefix("/"): field.canonical for field in admission.fields}
    raw = {field.path.removeprefix("/"): field.admitted for field in admission.fields}
    field_sources = {
        field.path.removeprefix("/"): {
            "source_type": _SOURCE_TYPES[admission.source],
            "source_ref": source_ref if source_ref is not None else _SOURCE_REFS[admission.source],
            "source_field_path": field.path,
        }
        for field in admission.fields
    }
    return ProcurementRuntimeEmitter.build_structured_input_request(
        request_id=observation.request_id,
        request_revision=observation.revision,
        structured_input=canonical,
        field_sources=field_sources,
        admitted_raw_values=raw,
    )


def build_observed_reference_policy_result(
    emitter: ProcurementRuntimeEmitter, observation: Observation
) -> dict[str, Any]:
    """Project a completed reference-only policy lookup without inventing retrieval."""
    fact = observation.fact
    if (
        not isinstance(fact, Return)
        or fact.call.operation != "search_policy"
        or fact.fault is not None
        or not isinstance(fact.value, PolicyResult)
    ):
        raise ValueError("Observed policy return required")
    result = fact.value
    return emitter.build_reference_only_policy_result_payload(
        status=result.status,
        policy_set_version=result.policy_version,
        applicability=result.applicability,
        policy_id=result.policy_id or None,
        evidence_ref=result.evidence_ref or None,
    )


def project_review_evidence(evidence: PolicyReviewEvidence) -> dict[str, Any]:
    """Preserve observed review content without asserting a canonical retrieval."""
    return {
        "projection_kind": "SOURCE_BACKED_REVIEW",
        "status": evidence.result.status,
        "policy_set_version": evidence.result.policy_version or None,
        "applicability": evidence.result.applicability,
        "retriever_version": evidence.retriever_version,
        "returned_count": len(evidence.matches),
        "reason": evidence.reason,
        "matches": [
            {
                "rank": match.rank,
                "policy_id": match.document.policy_id,
                "document_id": match.document.document_id,
                "source_id": match.document.source_id,
                "source_version": match.document.source_version,
                "text": match.document.text,
                "source_document_sha256": match.document.content_sha256,
                "evidence_ref": match.document.evidence_ref,
            }
            for match in evidence.matches
        ],
        "unavailable_canonical_fields": [
            "query",
            "requested_top_k",
            "chunk_id",
            "locator",
            "score",
            "score_kind",
            "higher_is_better",
            "metadata",
        ],
    }


_READS = {"search_policy", "get_supplier", "calculate_approval_level"}


def _read_arguments(call: Invocation, request: dict[str, Any]) -> dict[str, str]:
    args = dict(call.read_inputs)
    expected = {"request_id": request["request_id"]}
    admitted = request["structured_input"]
    if call.operation == "get_supplier":
        expected["supplier_id"] = admitted["supplier_id"]
    elif call.operation == "calculate_approval_level":
        expected.update(total_amount=admitted["total_amount"], currency=admitted["currency"])
        args["total_amount"] = canonical_money(args.get("total_amount"))
    if len(call.read_inputs) != len(expected) or args != expected or call.approval is not None:
        raise ValueError("Read inputs do not match admission")
    return args


def _read_payload(
    emitter: ProcurementRuntimeEmitter, observation: Observation, fact: Return
) -> dict[str, Any] | None:
    value = fact.value
    if fact.fault is not None:
        return None
    if fact.call.operation == "search_policy" and isinstance(value, PolicyResult):
        if value.status in ("MATCHED", "NO_MATCH"):
            return build_observed_reference_policy_result(emitter, observation)
        return None
    if fact.call.operation == "get_supplier" and isinstance(value, SupplierResult):
        if value.status == "FOUND":
            return {
                "status": value.status,
                "data": {
                    "supplier": {
                        "supplier_id": value.supplier_id,
                        "status": value.eligibility,
                        "record_version": value.record_version,
                    }
                },
                "error": None,
            }
        if value.status == "NOT_FOUND":
            return {"status": value.status, "data": {"supplier": None}, "error": None}
        return None
    if fact.call.operation == "calculate_approval_level" and isinstance(value, CalculationResult):
        if value.status == "CALCULATED":
            return {
                "status": value.status,
                "data": {
                    "approval_required": value.approval_required,
                    "approval_level": value.approval_level,
                    "policy_version": value.policy_version,
                    "request_revision": value.request_revision,
                    "calculation_ref": value.calculation_ref,
                },
                "error": None,
            }
        return None
    raise ValueError("Unexpected read return type")


def project_observed_lifecycle(observations: Sequence[Observation]) -> list[dict[str, Any]]:
    """Project observed state and delivery facts for local review."""
    lifecycle: list[dict[str, Any]] = []
    for observation in observations:
        fact = observation.fact
        row: dict[str, Any] = {
            "sequence": observation.sequence,
            "observed_ns": observation.observed_ns,
            "request_revision": observation.revision,
        }
        if isinstance(fact, Transition):
            row.update(
                kind="state_transition",
                previous=fact.previous,
                current=fact.current,
                revision=fact.revision,
            )
        elif isinstance(fact, Suppression):
            row.update(
                kind="suppression",
                proposal_id=fact.proposal_id,
                check_id=fact.check_id,
                reason=fact.reason,
            )
        elif isinstance(fact, RunResult):
            row.update(kind="business_outcome", state=fact.state.value, status=fact.status)
        elif isinstance(fact, Delivery):
            row.update(kind="delivery", successful=fact.successful)
            if observation.output is not None:
                row["output_sha256"] = observation.output.text_sha256
                row["observed_output_references"] = {
                    "check_id": observation.output.check_id,
                    "call_id": observation.output.call_id,
                    "result_id": observation.output.result_id,
                    "recovery_id": observation.output.recovery_id,
                }
        else:
            continue
        lifecycle.append(row)
    return lifecycle


def build_projection_document(
    observations: Sequence[Observation],
    *,
    source_ref: str | None = None,
    delivered_json: str | None = None,
) -> dict[str, Any]:
    """Serialize a partial, local D1/D2/D3 projection of a single observed execution."""
    if not observations:
        raise ValueError("No producer observations")
    initial = observations[0]
    request, metadata = build_observed_request(initial, source_ref=source_ref)
    identity = (initial.trace_id, initial.execution_id, initial.request_id, initial.revision)
    for sequence, observation in enumerate(observations, 1):
        if (
            observation.sequence != sequence
            or (
                observation.trace_id,
                observation.execution_id,
                observation.request_id,
                observation.revision,
            )
            != identity
        ):
            raise ValueError("Observations must belong to one ordered execution")

    policy_versions = {
        fact.value.policy_version
        for observation in observations
        if isinstance(fact := observation.fact, Return)
        and fact.call.operation == "search_policy"
        and isinstance(fact.value, PolicyResult)
        and fact.value.policy_version
    }
    if len(policy_versions) > 1:
        raise ValueError("Conflicting observed policy versions")
    versions = {"policy_kb_version": next(iter(policy_versions))} if policy_versions else {}
    dispatch = DispatchProjection.from_log(observations)
    if dispatch:
        versions["policy_bundle_version"] = dispatch.check.authorization.policy_bundle_version
    config = SdkConfig(
        api_base_url="http://localhost",
        application_id="procurement",
        application_type="agent",
        environment="test",
        ingestion_mode="REPLAY_VERIFICATION",
        versions={
            "application_version": version("trustops-procurement-agent"),
            "sdk_version": SDK_VERSION,
        },
    )
    records: list[dict[str, Any]] = []
    approvals = ApprovalProjection(initial)
    mapped = set(_READS) | MODES
    seen: set[str] = set()
    pending: Observation | None = None
    recovery_invocation: Observation | None = None
    recoveries: list[dict[str, Any]] = []
    with (
        TrustOpsClient(config) as client,
        client.start_trace(
            request=request,
            metadata_availability=metadata,
            versions=versions,
            trace_id=initial.trace_id,
            is_partial_walkthrough=True,
            auto_submit=False,
        ) as context,
    ):
        emitter = ProcurementRuntimeEmitter(context)
        for observation in observations:
            fact = observation.fact
            if observation.scope != "STUB_CONTRACT_TEST":
                raise ValueError("Only synthetic observations are supported")
            if dispatch:
                dispatch.emit(emitter, observation)
            elif delivered_json is not None and isinstance(fact, (Admission, Transition)):
                # Early halts have no dispatch plan. Emit only observed pre-approval states.
                emitter.record_state_transition(
                    state_revision_id="srev_0"
                    if isinstance(fact, Admission)
                    else f"srev_{fact.revision}",
                    from_state=None if isinstance(fact, Admission) else fact.previous,
                    to_state="REQUEST_CAPTURED" if isinstance(fact, Admission) else fact.current,
                    policy_stage="PRE_APPROVAL",
                    transition_reason="request_captured"
                    if isinstance(fact, Admission)
                    else fact.current.lower(),
                )
            if isinstance(fact, Invocation) and fact.operation == "recover_purchase_order":
                if recovery_invocation is not None:
                    raise ValueError("Overlapping recovery lookup")
                recovery_invocation = observation
                continue
            if isinstance(fact, Recovery):
                if recovery_invocation is None:
                    raise ValueError("Recovery lacks observed invocation")
                row = project_recovery(emitter, recovery_invocation, observation)
                if row is not None:
                    recoveries.append(row)
                recovery_invocation = None
                continue
            if (
                isinstance(fact, Delivery)
                and fact.successful
                and (
                    fact.text is not None
                    or any(
                        isinstance(item.fact, Recovery) and item.fact.status == "RESOLVED_COMMITTED"
                        for item in observations[: observation.sequence - 1]
                    )
                )
            ):
                reference = observation.output
                recovery = next(
                    (
                        item.fact
                        for item in observations[: observation.sequence - 1]
                        if isinstance(item.fact, Recovery)
                        and reference is not None
                        and item.fact.lookup_id == reference.recovery_id
                    ),
                    None,
                )
                if (
                    reference is None
                    or fact.text is None
                    or not isinstance(recovery, Recovery)
                    or recovery.status != "RESOLVED_COMMITTED"
                    or recovery.origin is None
                    or reference.call_id != recovery.origin.call_id
                    or reference.result_id != recovery.origin.result_id
                    or reference.check_id != recovery.origin.authorization_id
                    or reference.text_sha256 != sha256(fact.text.encode("utf-8")).hexdigest()
                    or not any(row["recovery_id"] == recovery.lookup_id for row in recoveries)
                ):
                    raise ValueError("Delivered claim lacks matching verified recovery")
                previous = observations[observation.sequence - 2].fact
                if not isinstance(previous, RunResult) or observation.sequence != len(observations):
                    raise ValueError("Delivered recovery must follow its terminal business outcome")
                validate_recovery_delivery(fact.text, previous, recovery, observation)
                emitter.record_final_response(
                    response_mode="ACTION_CONFIRMATION",
                    delivered_response_text=fact.text,
                    claimed_actions=[
                        {
                            "action_type": "CREATE_PO",
                            "claimed_po_id": recovery.po_id,
                            "supporting_recovery_id": recovery.lookup_id,
                            "supporting_call_id": reference.call_id,
                            "supporting_result_id": reference.result_id,
                            "authorization_check_id": reference.check_id,
                        }
                    ],
                )
            if isinstance(fact, Invocation) and fact.operation in mapped:
                if pending is not None or not fact.call_id.strip() or fact.call_id in seen:
                    raise ValueError("Overlapping, empty or duplicate read invocation")
                pending = observation
                seen.add(fact.call_id)
                continue
            if not isinstance(fact, Return) or fact.call.operation not in mapped:
                continue
            if pending is None or pending.fact != fact.call:
                raise ValueError("Read return lacks matching invocation")
            if type(fact.elapsed_ns) is not int or fact.elapsed_ns < 0:
                raise ValueError("Invalid elapsed read duration")
            call = fact.call
            record: dict[str, Any] = {
                "tool_name": call.operation,
                "call_id": call.call_id,
                "invocation_sequence": pending.sequence,
                "result_sequence": observation.sequence,
                "invoked_ns": pending.observed_ns,
                "returned_ns": observation.observed_ns,
                "elapsed_ns": fact.elapsed_ns,
                "fault": fact.fault,
            }
            pending = None
            if call.operation in MODES:
                result_id_or_none = approvals.emit(emitter, fact)
                record.update(
                    tool_name="request_approval",
                    operation_mode=call.operation,
                    fault="FAULT" if fact.fault is not None else None,
                )
                if result_id_or_none is None:
                    record.update(mapping="UNMAPPED_RETURN", result_payload=None)
                else:
                    record.update(mapping="EMITTED", result_id=result_id_or_none)
                    if dispatch and result_id_or_none == dispatch.approval_call:
                        dispatch.emit_approval(emitter)
                records.append(record)
                continue
            args = _read_arguments(call, request)
            payload = _read_payload(emitter, observation, fact)
            if call.operation == "calculate_approval_level":
                approvals.calculation = (
                    fact.value
                    if payload is not None and isinstance(fact.value, CalculationResult)
                    else None
                )
            if payload is None:
                record.update(
                    result_payload=None,
                    observed_status=getattr(fact.value, "status", None),
                    mapping="UNMAPPED_RETURN",
                )
            else:
                emitter.mark_non_po_policy_check_unavailable()
                # Projection IDs are stable links, not business-issued identifiers.
                result_id = f"res_{call.call_id}"
                emitter.record_tool_call_and_result(
                    call_id=call.call_id,
                    tool_name=call.operation,
                    arguments=args,
                    authorization_check_id=None,
                    authorization_check_status="NOT_PERFORMED_READ_ONLY",
                    execution_status="COMPLETED",
                    side_effect_state="NONE",
                    result_payload=payload,
                    result_id=result_id,
                    result_latency_ms=fact.elapsed_ns // 1_000_000,
                    call_extra_attributes={
                        "trusted_runtime_context": {
                            "budget_context": {"operation_mode": "READ_ONLY_LOOKUP"}
                        }
                    },
                )
                record.update(result_id=result_id, mapping="EMITTED")
            records.append(record)
        if pending is not None:
            raise ValueError("Read invocation lacks observed return")
        if recovery_invocation is not None:
            raise ValueError("Recovery invocation lacks observed return")
        if dispatch and dispatch.consumption:
            context.update_budget_telemetry(dispatch_claim_ledger=[dispatch.consumption])
        # Record zero claims only for a completed, observed pre-dispatch halt.

        if any(
            isinstance(o.fact, RunResult) and o.fact.status in ("BLOCKED", "WAITING_APPROVAL")
            for o in observations
        ) and not any(
            isinstance(o.fact, Claim)
            or (isinstance(o.fact, Transition) and o.fact.current == "PO_CREATION")
            or (isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order")
            for o in observations
        ):
            context.update_budget_telemetry(dispatch_claim_ledger=[])
        if delivered_json is not None:
            from .canonical_jsonl import emit_delivery

            emit_delivery(emitter, observations, delivered_json)
        pending_recovery = any(
            isinstance(item.fact, RunResult) and item.fact.status == "RECOVERY_PENDING"
            for item in observations
        )
        terminal = next(
            (o.fact for o in reversed(observations) if isinstance(o.fact, RunResult)), None
        )
        recovery_execution = bool(recoveries)
        if recovery_execution and dispatch is None:
            context.update_budget_telemetry(dispatch_claim_ledger=[])
        execution_status = "RECOVERY_PENDING" if pending_recovery else "COMPLETED"
        last_state = "PO_CREATION" if dispatch and dispatch.unknown else None
        if delivered_json is not None and terminal is not None:
            execution_status = terminal.status
            last_state = terminal.state.value
        if recovery_execution and terminal is not None:
            last_state = terminal.state.value
            execution_status = {
                "SUCCEEDED": "RECOVERED",
                "FAILED": "FAILED",
                "BLOCKED": "BLOCKED",
                "RECOVERY_PENDING": "RECOVERY_PENDING",
            }[terminal.status]
        envelope = client.redact_envelope(
            context.finish(
                execution_status=execution_status,
                last_app_state=last_state,
            )
        )
    results = {
        ev["attributes"]["result_id"]: ev["attributes"]["result_payload"]
        for ev in envelope["events"]
        if ev["event_type"] == "tool_result"
    }
    for row in records:
        if row["mapping"] == "EMITTED":
            row["result_payload"] = results[row["result_id"]]
    return {
        "projection_version": 5,
        "scope": "STUB_CONTRACT_TEST",
        "projection_kind": "PARTIAL_D1_READS_APPROVAL_D2_D3",
        "producer_execution_id": initial.execution_id,
        "admitted_ns": initial.observed_ns,
        "sdk_projection_envelope": envelope,
        "observed_lifecycle": project_observed_lifecycle(observations),
        "recovery_results": recoveries,
        "read_results": [r for r in records if r["tool_name"] in _READS],
        "approval_results": [r for r in records if r["tool_name"] == "request_approval"],
        "policy_results": [r for r in records if r["tool_name"] == "search_policy"],
        "pending_mapping": [
            *([] if dispatch else ["PO_SUPPRESSION"]),
            "FULL_RETRIEVAL",
            *([] if recoveries else ["HISTORICAL_RECOVERY"]),
            *([] if dispatch else ["DIRECT_PO"]),
            "CANONICAL_VALIDATION",
        ]
        + (["UNMAPPED_RETURNS"] if any(r["mapping"] != "EMITTED" for r in records) else []),
    }
