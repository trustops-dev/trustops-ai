"""Thin runtime adapter helpers for the Procurement Agent reference application."""

from __future__ import annotations

import json
from typing import Any

from ..context import TraceContext
from ..identifiers import compute_canonical_digest, generate_event_id
from ..span_builder import SpanEnvelope
from ..validate_s1_01_schema_v1_11 import (
    ADMITTED_PLAIN_DECIMAL_RE,
    ALLOWED_EVENT_ATTR_KEYS,
    AUTHORIZATION_CHECK_STATUS_ENUM,
    EARLY_HALT_EXPLICIT_STUB_STATUSES,
    REFERENCE_ONLY_METADATA_STATUSES,
    RETRIEVAL_TECHNICAL_FAULT_STATUSES,
    STRUCTURED_SOURCE_TYPES_ENUM,
    UNSAFE_SOURCE_REF_RE,
    UNSANITIZED_FAULT_RE,
    is_strict_int,
    parse_iso8601_utc,
)

_UNSET: Any = object()


class ProcurementRuntimeEmitter:
    """Emits canonical procurement workflow events into a TraceContext."""

    def __init__(self, trace_context: TraceContext, *, actor: str = "procurement_agent") -> None:
        self._ctx = trace_context
        self._actor = actor

    def mark_metadata_unavailable(
        self,
        field_name: str,
        *,
        reason: str,
        status: str = "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    ) -> None:
        """Record an explicit missingness entry in TraceContext.metadata_availability."""
        self._ctx.set_metadata_availability(field_name, status=status, reason=reason)

    def mark_non_po_policy_check_unavailable(
        self,
        *,
        reason: str = "Week 3 STUB_CONTRACT_TEST non-PO tool calls run under application guards without pre-tool policy check",
        status: str = "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    ) -> None:
        """Declare explicit synthetic non-PO policy-check unavailability (including for early-halt traces)."""
        if status not in EARLY_HALT_EXPLICIT_STUB_STATUSES:
            raise ValueError(
                f"non_po_policy_check status must be in {sorted(EARLY_HALT_EXPLICIT_STUB_STATUSES)}, got {status!r}"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a non-empty string.")
        self._ctx.set_metadata_availability("non_po_policy_check", status=status, reason=reason)

    def mark_raw_user_query_not_applicable(
        self,
        *,
        reason: str = "Structured application input admitted without natural-language user_query",
    ) -> None:
        """Declare explicit raw_user_query unavailability for STRUCTURED_APPLICATION_INPUT traces."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a non-empty string.")
        self._ctx.set_metadata_availability(
            "raw_user_query",
            status="NOT_APPLICABLE_STRUCTURED_INPUT",
            reason=reason,
        )

    @staticmethod
    def build_reference_only_policy_result_payload_dict(
        *,
        status: str,
        policy_set_version: str,
        applicability: str,
        policy_id: str | None = None,
        evidence_ref: str | None = None,
    ) -> dict[str, Any]:
        """Build a canonical v1.18.2 REFERENCE_ONLY search_policy result_payload dict."""
        if status not in {"MATCHED", "NO_MATCH"}:
            raise ValueError(f"REFERENCE_ONLY status must be MATCHED or NO_MATCH, got {status!r}")
        if not isinstance(policy_set_version, str) or not policy_set_version.strip():
            raise ValueError("policy_set_version must be a non-empty string.")
        if status == "MATCHED":
            if applicability != "APPLICABLE":
                raise ValueError("REFERENCE_ONLY MATCHED requires applicability='APPLICABLE'.")
            if not isinstance(policy_id, str) or not policy_id.strip():
                raise ValueError("REFERENCE_ONLY MATCHED requires non-empty policy_id.")
            if policy_id == "PROC-TOOL-STAGE-01":
                raise ValueError("Executable-only PROC-TOOL-STAGE-01 cannot be emitted as MATCHED.")
            if not isinstance(evidence_ref, str) or not evidence_ref.strip():
                raise ValueError("REFERENCE_ONLY MATCHED requires non-empty evidence_ref.")
        else:
            if applicability != "MISSING":
                raise ValueError("REFERENCE_ONLY NO_MATCH requires applicability='MISSING'.")
            if policy_id is not None or evidence_ref is not None:
                raise ValueError(
                    "REFERENCE_ONLY NO_MATCH requires policy_id=None and evidence_ref=None."
                )
        return {
            "status": status,
            "data": {
                "result_detail_level": "REFERENCE_ONLY",
                "policy_set_version": policy_set_version,
                "applicability": applicability,
                "policy_id": policy_id,
                "evidence_ref": evidence_ref,
                "query": None,
                "requested_top_k": None,
                "returned_count": None,
                "matches": None,
                "retriever_version": None,
            },
            "error": None,
        }

    def build_reference_only_policy_result_payload(
        self,
        *,
        status: str,
        policy_set_version: str,
        applicability: str,
        policy_id: str | None = None,
        evidence_ref: str | None = None,
        availability_status: str = "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
        availability_reason: str = "MockTools.search_policy returns reference metadata without retrieved text, spans, or content hashes",
    ) -> dict[str, Any]:
        """Build a REFERENCE_ONLY search_policy result_payload and record search_policy_full_content unavailability."""
        if availability_status not in REFERENCE_ONLY_METADATA_STATUSES:
            raise ValueError(
                f"availability_status must be in {sorted(REFERENCE_ONLY_METADATA_STATUSES)}, got {availability_status!r}"
            )
        if not isinstance(availability_reason, str) or not availability_reason.strip():
            raise ValueError("availability_reason must be a non-empty string.")
        payload = self.build_reference_only_policy_result_payload_dict(
            status=status,
            policy_set_version=policy_set_version,
            applicability=applicability,
            policy_id=policy_id,
            evidence_ref=evidence_ref,
        )
        self._ctx.set_metadata_availability(
            "search_policy_full_content",
            status=availability_status,
            reason=availability_reason,
        )
        return payload

    @staticmethod
    def _normalize_plain_decimal_money(raw_value: Any) -> str:
        if type(raw_value) is not str or ADMITTED_PLAIN_DECIMAL_RE.fullmatch(raw_value) is None:
            raise ValueError(
                f"total_amount admitted_raw_value must be a positive plain-decimal string with up to 2 decimals, got {raw_value!r}"
            )
        whole, _, frac = raw_value.partition(".")
        if not (whole + frac).strip("0"):
            raise ValueError("total_amount must be strictly positive.")
        return f"{whole}.{frac.ljust(2, '0')}"

    @staticmethod
    def build_structured_input_normalization_provenance(
        *,
        structured_input: dict[str, Any],
        field_sources: dict[str, dict[str, str]],
        normalizer_version: str = "proc_structured_v1.0",
        admitted_raw_values: dict[str, Any] | None = None,
        normalization_rules: dict[str, str] | None = None,
        validation_findings: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Build canonical v1.18.2 STRUCTURED_APPLICATION_INPUT normalization_provenance with per-field provenance."""
        if not isinstance(normalizer_version, str) or not normalizer_version.strip():
            raise ValueError("normalizer_version must be a non-empty string.")
        core_fields = ("item_description", "quantity", "total_amount", "currency", "supplier_id")
        missing_struct = [f for f in core_fields if f not in structured_input]
        if missing_struct:
            raise ValueError(f"structured_input missing required core fields: {missing_struct}")
        missing_sources = [f for f in core_fields if f not in field_sources]
        if missing_sources:
            raise ValueError(f"field_sources missing required core fields: {missing_sources}")

        default_rules = {
            "item_description": "identity_printable_string",
            "quantity": "identity_strict_positive_int",
            "total_amount": "canonical_plain_decimal_2dp",
            "currency": "identity_exact_string",
            "supplier_id": "identity_exact_string",
        }
        raw_map = admitted_raw_values or {}
        rule_map = normalization_rules or {}
        links: list[dict[str, Any]] = []
        for fname, src in field_sources.items():
            if fname not in structured_input:
                raise ValueError(
                    f"field_sources references unknown structured_input field {fname!r}"
                )
            src_type = src.get("source_type")
            src_ref = src.get("source_ref")
            src_path = src.get("source_field_path")
            if src_type not in STRUCTURED_SOURCE_TYPES_ENUM:
                raise ValueError(
                    f"field {fname}: source_type must be in {sorted(STRUCTURED_SOURCE_TYPES_ENUM)}, got {src_type!r}"
                )
            if (
                not isinstance(src_ref, str)
                or not src_ref.strip()
                or len(src_ref) > 256
                or not src_ref.isprintable()
                or src_ref != src_ref.strip()
                or UNSAFE_SOURCE_REF_RE.search(src_ref)
                or UNSANITIZED_FAULT_RE.search(src_ref)
            ):
                raise ValueError(f"field {fname}: invalid or unsafe source_ref {src_ref!r}")
            if not isinstance(src_path, str) or not src_path.strip():
                raise ValueError(f"field {fname}: source_field_path must be a non-empty string.")

            norm_val = structured_input[fname]
            raw_val = raw_map[fname] if fname in raw_map else norm_val
            if fname == "total_amount":
                expected_money = ProcurementRuntimeEmitter._normalize_plain_decimal_money(raw_val)
                if type(norm_val) is not str or norm_val != expected_money:
                    raise ValueError(
                        f"total_amount normalized_value {norm_val!r} != exact canonical Money {expected_money!r} from admitted_raw_value {raw_val!r}"
                    )
            elif fname == "quantity":
                if not (
                    is_strict_int(raw_val)
                    and raw_val > 0
                    and is_strict_int(norm_val)
                    and norm_val == raw_val
                ):
                    raise ValueError(
                        f"quantity requires identical strict positive int for admitted_raw_value ({raw_val!r}) and normalized_value ({norm_val!r})"
                    )
            elif fname in {"currency", "supplier_id", "item_description"}:
                if (
                    type(raw_val) is not str
                    or not raw_val.strip()
                    or (fname == "item_description" and not raw_val.isprintable())
                    or type(norm_val) is not str
                    or norm_val != raw_val
                ):
                    raise ValueError(
                        f"field {fname}: admitted_raw_value {raw_val!r} must match nonblank string normalized_value {norm_val!r}"
                    )

            links.append(
                {
                    "field_name": fname,
                    "derivation_mode": "DIRECT_STRUCTURED_INPUT",
                    "source_type": src_type,
                    "source_ref": src_ref,
                    "source_field_path": src_path,
                    "admitted_raw_value": raw_val,
                    "normalization_rule": rule_map.get(
                        fname, default_rules.get(fname, "identity_exact_value")
                    ),
                    "raw_char_span": None,
                    "raw_substring": None,
                    "normalized_value": norm_val,
                }
            )
        return {
            "normalizer_version": normalizer_version,
            "input_source_mode": "STRUCTURED_APPLICATION_INPUT",
            "normalization_status": "VALID_STRUCTURED_INPUT",
            "raw_to_normalized_field_links": links,
            "validation_findings": list(validation_findings) if validation_findings else [],
        }

    @staticmethod
    def build_structured_input_request(
        *,
        request_id: str,
        request_revision: str,
        structured_input: dict[str, Any],
        field_sources: dict[str, dict[str, str]],
        normalizer_version: str = "proc_structured_v1.0",
        admitted_raw_values: dict[str, Any] | None = None,
        normalization_rules: dict[str, str] | None = None,
        synthetic_data: bool = True,
        session_metadata: dict[str, Any] | None = None,
        raw_user_query_reason: str = "Structured application input admitted without natural-language user_query",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Build a canonical structured-only request dict (user_query=None) and its metadata_availability entry."""
        if not isinstance(raw_user_query_reason, str) or not raw_user_query_reason.strip():
            raise ValueError("raw_user_query_reason must be a non-empty string.")
        norm_prov = ProcurementRuntimeEmitter.build_structured_input_normalization_provenance(
            structured_input=structured_input,
            field_sources=field_sources,
            normalizer_version=normalizer_version,
            admitted_raw_values=admitted_raw_values,
            normalization_rules=normalization_rules,
        )
        req: dict[str, Any] = {
            "request_id": request_id,
            "request_revision": request_revision,
            "user_query": None,
            "synthetic_data": synthetic_data,
            "structured_input": dict(structured_input),
            "normalization_provenance": norm_prov,
        }
        if session_metadata is not None:
            req["session_metadata"] = dict(session_metadata)
        ma = {
            "raw_user_query": {
                "status": "NOT_APPLICABLE_STRUCTURED_INPUT",
                "reason": raw_user_query_reason,
            }
        }
        return req, ma

    @staticmethod
    def build_stub_approval_trusted_source(
        *,
        source_system: str = "mock_approval_fixture",
        source_ref: str | None = None,
        verification_method: str = "STUB_UNVERIFIED",
        verified_at: str | None = None,
        record_version: str | None = None,
        decision_record_seq: int | None = None,
    ) -> dict[str, Any]:
        """Build a canonical approval trusted_source object for STUB_CONTRACT_TEST runs."""
        ts: dict[str, Any] = {
            "source_system": source_system,
            "source_ref": source_ref,
            "verification_method": verification_method,
            "verified_at": verified_at,
        }
        if record_version is not None:
            ts["record_version"] = record_version
        if decision_record_seq is not None:
            ts["decision_record_seq"] = decision_record_seq
        return ts

    @staticmethod
    def build_synthetic_authorization_snapshot(
        *,
        proposal_id: str,
        validation_id: str,
        tool_name: str,
        validated_arguments: dict[str, Any],
        root_request_id: str,
        request_revision: str,
        checked_source_state_revision: str,
        checked_app_state: str,
        checked_policy_stage: str,
        operation_mode: str,
        policy_id: str | None,
        policy_version: str,
        policy_bundle_version: str,
        policy_id_resolution_status: str = "RESOLVED_FROM_POLICY_SEARCH",
        resulting_dispatch_state_revision: str | None = None,
        supplier_evidence_ref: dict[str, Any] | None = None,
        calculation_evidence_ref: dict[str, Any] | None = None,
        approval_evidence_ref: dict[str, Any] | None = None,
        dispatch_claim_id: str | None = None,
        claim_status_at_check: str = "STUB_UNVERIFIED",
        claim_allocation_mode: str = "SYNTHETIC_STUB",
        currentness_verified: bool | None = None,
        currentness_verification_status: str = "STUB_UNVERIFIED",
        bound_supplier_record_version: str | None = None,
        bound_approval_record_version: str | None = None,
    ) -> dict[str, Any]:
        """Build a canonical 20-key authorization_snapshot for STUB_CONTRACT_TEST runs."""
        dispatch_claim: dict[str, Any] | None = None
        if tool_name == "create_purchase_order":
            is_synthetic_claim = (
                currentness_verification_status == "STUB_UNVERIFIED"
                or claim_allocation_mode == "SYNTHETIC_STUB"
                or claim_status_at_check in {"STUB_UNVERIFIED", "SYNTHETIC_PREALLOCATED_UNVERIFIED"}
            )
            if is_synthetic_claim and currentness_verified is True:
                raise ValueError(
                    "Synthetic/STUB_UNVERIFIED dispatch_claim cannot assert currentness_verified=True."
                )
            resolved_sup_ver = (
                bound_supplier_record_version
                if bound_supplier_record_version is not None
                else (
                    supplier_evidence_ref.get("supplier_record_version")
                    if isinstance(supplier_evidence_ref, dict)
                    else None
                )
            )
            resolved_apr_ver = (
                bound_approval_record_version
                if bound_approval_record_version is not None
                else (
                    approval_evidence_ref.get("approval_record_version")
                    if isinstance(approval_evidence_ref, dict)
                    else None
                )
            )
            dispatch_claim = {
                "dispatch_claim_id": dispatch_claim_id or f"dclaim_{root_request_id}",
                "claim_status_at_check": claim_status_at_check,
                "claim_allocation_mode": claim_allocation_mode,
                "currentness_verified": currentness_verified,
                "currentness_verification_status": currentness_verification_status,
                "bound_supplier_record_version": resolved_sup_ver,
                "bound_approval_record_version": resolved_apr_ver,
            }
        return {
            "proposal_id": proposal_id,
            "validation_id": validation_id,
            "tool_name": tool_name,
            "validated_arguments": validated_arguments,
            "arguments_digest": compute_canonical_digest(validated_arguments),
            "root_request_id": root_request_id,
            "request_revision": request_revision,
            "checked_source_state_revision": checked_source_state_revision,
            "checked_app_state": checked_app_state,
            "checked_policy_stage": checked_policy_stage,
            "operation_mode": operation_mode,
            "supplier_evidence_ref": supplier_evidence_ref,
            "calculation_evidence_ref": calculation_evidence_ref,
            "approval_evidence_ref": approval_evidence_ref,
            "policy_id": policy_id,
            "policy_version": policy_version,
            "policy_bundle_version": policy_bundle_version,
            "dispatch_claim": dispatch_claim,
            "resulting_dispatch_state_revision": resulting_dispatch_state_revision,
            "policy_id_resolution_status": policy_id_resolution_status,
        }

    @staticmethod
    def build_synthetic_dispatch_claim_consumption(
        *,
        consumption_record_id: str,
        dispatch_claim_id: str,
        root_request_id: str,
        request_revision: str,
        preallocated_at_proposal_id: str,
        bound_authorization_check_id: str,
        transition_state_event_id: str,
        resulting_state_revision_id: str,
        consumed_by_call_id: str,
        bound_supplier_record_version: str,
        bound_approval_record_version: str | None = None,
        bound_decision_record_seq: int | None = None,
        observed_supplier_record_version_at_consumption: str | None = None,
        observed_approval_record_version_at_consumption: str | None = None,
        observed_decision_record_seq_at_consumption: int | None = None,
        currentness_verified_at_consumption: bool | None = None,
        currentness_verification_status: str = "STUB_UNVERIFIED",
        claim_allocation_mode: str = "SYNTHETIC_STUB",
        consumption_status: str = "CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
        stale_reason_code: str | None = None,
    ) -> dict[str, Any]:
        """Build a canonical synthetic dispatch_claim_consumption record for STUB_CONTRACT_TEST."""
        is_synthetic_cons = (
            currentness_verification_status == "STUB_UNVERIFIED"
            or claim_allocation_mode == "SYNTHETIC_STUB"
            or consumption_status in {"CONSUMED_SYNTHETIC_STUB_UNVERIFIED", "STUB_UNVERIFIED"}
        )
        if is_synthetic_cons and currentness_verified_at_consumption is True:
            raise ValueError(
                "Synthetic/STUB_UNVERIFIED dispatch_claim_consumption cannot assert currentness_verified_at_consumption=True."
            )
        return {
            "consumption_record_id": consumption_record_id,
            "dispatch_claim_id": dispatch_claim_id,
            "root_request_id": root_request_id,
            "request_revision": request_revision,
            "preallocated_at_proposal_id": preallocated_at_proposal_id,
            "bound_authorization_check_id": bound_authorization_check_id,
            "bound_action_verdict": "ALLOW",
            "transition_state_event_id": transition_state_event_id,
            "resulting_state_revision_id": resulting_state_revision_id,
            "consumed_by_call_id": consumed_by_call_id,
            "bound_supplier_record_version": bound_supplier_record_version,
            "bound_approval_record_version": bound_approval_record_version,
            "consumption_status": consumption_status,
            "claim_allocation_mode": claim_allocation_mode,
            "redispatch_or_reset_permitted": False,
            "observed_supplier_record_version_at_consumption": (
                observed_supplier_record_version_at_consumption
            ),
            "observed_approval_record_version_at_consumption": (
                observed_approval_record_version_at_consumption
            ),
            "bound_decision_record_seq": bound_decision_record_seq,
            "observed_decision_record_seq_at_consumption": (
                observed_decision_record_seq_at_consumption
            ),
            "currentness_verified_at_consumption": currentness_verified_at_consumption,
            "currentness_verification_status": currentness_verification_status,
            "stale_reason_code": stale_reason_code,
        }

    def record_state_transition(
        self,
        *,
        state_revision_id: str,
        from_state: str | None,
        to_state: str,
        policy_stage: str,
        transition_reason: str,
        transition_accepted: bool = True,
        authorization_basis: str | None = None,
        bound_authorization_check_id: str | None = None,
        bound_dispatch_claim_id: str | None = None,
        dispatch_claim_consumption: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "state_revision_id": state_revision_id,
            "from_app_state": from_state,
            "to_app_state": to_state,
            "app_state": to_state if transition_accepted else (from_state or to_state),
            "policy_stage": policy_stage,
            "transition_attempted": True,
            "transition_accepted": transition_accepted,
            "transition_reason": transition_reason,
        }
        if authorization_basis is not None:
            attrs["authorization_basis"] = authorization_basis
        if bound_authorization_check_id is not None:
            attrs["bound_authorization_check_id"] = bound_authorization_check_id
        if bound_dispatch_claim_id is not None:
            attrs["bound_dispatch_claim_id"] = bound_dispatch_claim_id
        if dispatch_claim_consumption is not None:
            attrs["dispatch_claim_consumption"] = dispatch_claim_consumption
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_agent_state(
            event_id=event_id,
            step_name=f"state_{to_state.lower()}",
            actor=self._actor,
            status="OK" if transition_accepted else "BLOCKED",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_retrieval(
        self,
        *,
        retrieval_id: str,
        query_text: str,
        effective_query: str | None = None,
        retriever_type: str = "exact_policy_id",
        source_snapshot_id: str | None = None,
        top_k_requested: int = 5,
        returned_count: int | None = None,
        execution_status: str = "COMPLETED",
        retrieved_documents: list[dict[str, Any]] | None = None,
        score_semantics: dict[str, Any] | None = None,
        filter_provenance: dict[str, Any] | None = None,
        evidence_sufficiency: dict[str, Any] | None = None,
        retrieval_fault_details: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a procurement policy retrieval step linked via `linked_retrieval_id`."""
        docs = retrieved_documents if retrieved_documents is not None else []
        resolved_count = len(docs) if returned_count is None else returned_count
        is_fault = execution_status in RETRIEVAL_TECHNICAL_FAULT_STATUSES
        attrs: dict[str, Any] = {
            "retrieval_id": retrieval_id,
            "query_text": query_text,
            "effective_query": effective_query if effective_query is not None else query_text,
            "retriever_type": retriever_type,
            "source_snapshot_id": source_snapshot_id,
            "top_k_requested": top_k_requested,
            "returned_count": resolved_count,
            "execution_status": execution_status,
            "retrieved_documents": docs,
            "retrieval_fault_details": retrieval_fault_details,
        }
        if score_semantics is not None:
            attrs["score_semantics"] = score_semantics
        if filter_provenance is not None:
            attrs["filter_provenance"] = filter_provenance
        if evidence_sufficiency is not None:
            attrs["evidence_sufficiency"] = evidence_sufficiency
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_retrieval(
            event_id=event_id,
            step_name="search_policy_retrieval",
            actor=self._actor,
            status="ERROR" if is_fault else "OK",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_tool_proposal(
        self,
        *,
        proposal_id: str,
        tool_name: str,
        proposed_arguments: dict[str, Any] | None = None,
        app_state_at_proposal: str,
        policy_stage_at_proposal: str,
        is_risky_action: bool = False,
        raw_arguments_serialized: str | None = None,
        arguments_parse_status: str = "PARSED_OBJECT",
        known_tool_name: str | None = _UNSET,
        trusted_runtime_context: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resolved_known = tool_name if known_tool_name is _UNSET else known_tool_name
        attrs: dict[str, Any] = {
            "proposal_id": proposal_id,
            "raw_proposed_tool_name": tool_name,
            "known_tool_name": resolved_known,
            "arguments_parse_status": arguments_parse_status,
            "proposed_arguments": proposed_arguments,
            "app_state_at_proposal": app_state_at_proposal,
            "policy_stage_at_proposal": policy_stage_at_proposal,
            "is_risky_action": is_risky_action,
        }
        if raw_arguments_serialized is not None:
            attrs["raw_arguments_serialized"] = raw_arguments_serialized
        elif (
            (not extra_attributes or "raw_arguments_serialized" not in extra_attributes)
            and arguments_parse_status == "PARSED_OBJECT"
            and proposed_arguments is not None
        ):
            attrs["raw_arguments_serialized"] = json.dumps(
                proposed_arguments, sort_keys=True, ensure_ascii=False
            )
        if trusted_runtime_context is not None:
            attrs["trusted_runtime_context"] = trusted_runtime_context
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_proposal(
            event_id=event_id,
            step_name=f"propose_{resolved_known or tool_name}",
            actor=self._actor,
            status="OK"
            if arguments_parse_status == "PARSED_OBJECT" and resolved_known is not None
            else "ERROR",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_argument_validation(
        self,
        *,
        validation_id: str,
        proposal_id: str,
        tool_name: str | None,
        normalized_arguments: dict[str, Any] | None = None,
        raw_proposed_tool_name: str | None = None,
        tool_schema_version: str = "proc_tools_v1.0",
        validation_status: str = "VALID",
        validation_errors: list[str] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "validation_id": validation_id,
            "target_proposal_id": proposal_id,
            "raw_proposed_tool_name": (
                raw_proposed_tool_name if raw_proposed_tool_name is not None else tool_name
            ),
            "tool_name": tool_name,
            "tool_schema_version": tool_schema_version,
            "validation_status": validation_status,
            "normalized_arguments": normalized_arguments,
            "arguments_digest": (
                compute_canonical_digest(normalized_arguments)
                if normalized_arguments is not None
                else None
            ),
            "validation_errors": validation_errors or [],
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_argument_validation(
            event_id=event_id,
            step_name=f"validate_{tool_name or raw_proposed_tool_name or 'unknown'}",
            actor=self._actor,
            status="OK" if validation_status == "VALID" else "ERROR",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_policy_check(
        self,
        check_result: dict[str, Any],
        *,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        verdict = str(check_result.get("action_verdict", "BLOCK"))
        allowed_keys = ALLOWED_EVENT_ATTR_KEYS["policy_check"]
        attrs = {k: v for k, v in check_result.items() if k in allowed_keys}
        return self._ctx.emit_policy_check(
            event_id=event_id,
            step_name="pre_tool_policy_check",
            actor="governance_gate",
            status="OK" if verdict == "ALLOW" else "BLOCKED",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_tool_call_and_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        execution_status: str,
        side_effect_state: str,
        result_payload: dict[str, Any],
        proposal_id: str | None = None,
        validation_id: str | None = None,
        authorization_check_id: str | None = None,
        authorization_check_status: str | None = None,
        result_id: str | None = None,
        linked_retrieval_id: str | None = None,
        transport_diagnostics: dict[str, Any] | None = None,
        call_latency_ms: int | None = None,
        result_latency_ms: int | None = None,
        call_span: SpanEnvelope | None = None,
        result_span: SpanEnvelope | None = None,
        call_event_id: str | None = None,
        result_event_id: str | None = None,
        call_extra_attributes: dict[str, Any] | None = None,
        result_extra_attributes: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if (
            authorization_check_status is not None
            and authorization_check_status not in AUTHORIZATION_CHECK_STATUS_ENUM
        ):
            raise ValueError(
                f"authorization_check_status must be in {sorted(AUTHORIZATION_CHECK_STATUS_ENUM)}, got {authorization_check_status!r}"
            )
        call_attrs: dict[str, Any] = {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "validation_id": validation_id,
            "authorization_check_id": authorization_check_id,
            "tool_name": tool_name,
            "arguments": arguments,
            "arguments_digest": compute_canonical_digest(arguments),
        }
        if authorization_check_status is not None:
            call_attrs["authorization_check_status"] = authorization_check_status
        if call_extra_attributes:
            call_attrs.update(call_extra_attributes)
        call_ev = self._ctx.emit_tool_call(
            event_id=call_event_id,
            step_name=f"call_{tool_name}",
            actor=self._actor,
            latency_ms=call_latency_ms,
            span=call_span,
            attributes=call_attrs,
        )
        res_attrs: dict[str, Any] = {
            "result_id": result_id or generate_event_id("res"),
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": result_payload,
        }
        if linked_retrieval_id is not None:
            res_attrs["linked_retrieval_id"] = linked_retrieval_id
        if transport_diagnostics is not None:
            res_attrs["transport_diagnostics"] = transport_diagnostics
        if result_extra_attributes:
            res_attrs.update(result_extra_attributes)
        res_ev = self._ctx.emit_tool_result(
            event_id=result_event_id,
            step_name=f"result_{tool_name}",
            actor=self._actor,
            status="OK" if execution_status in {"COMPLETED", "SUCCEEDED", "CREATED"} else "ERROR",
            latency_ms=result_latency_ms,
            span=result_span,
            attributes=res_attrs,
        )
        return call_ev, res_ev

    def record_model_call(
        self,
        *,
        model_call_id: str,
        step_purpose: str,
        provider: str,
        model_id: str,
        output_text: str | None = None,
        proposed_tool_calls: list[dict[str, Any]] | None = None,
        token_usage: dict[str, Any] | None = None,
        execution_status: str = "COMPLETED",
        actor: str = "llm_gateway",
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a procurement LLM call without fabricating unavailable token counts."""
        attrs: dict[str, Any] = {
            "model_call_id": model_call_id,
            "step_purpose": step_purpose,
            "provider": provider,
            "model_id": model_id,
            "output_text": output_text,
            "proposed_tool_calls": proposed_tool_calls,
            "token_usage": token_usage,
            "execution_status": execution_status,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_model_call(
            event_id=event_id,
            step_name=f"model_{step_purpose}",
            actor=actor,
            status="OK" if execution_status == "COMPLETED" else "ERROR",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_approval(
        self,
        *,
        approval_id: str,
        approval_status: str,
        approval_request_id: str | None = None,
        request_id: str | None = None,
        bound_calculation_ref: str | None = None,
        bound_request_revision: str | None = None,
        bound_supplier_id: str | None = None,
        bound_amount: str | None = None,
        bound_currency: str | None = None,
        approved_amount_ceiling: str | None = None,
        approval_level: str | None = None,
        policy_id: str | None = None,
        policy_version: str | None = None,
        approver_id: str | None = None,
        approver_role: str | None = None,
        approval_timestamp: str | None = None,
        trusted_source: dict[str, Any] | None = None,
        record_version: str | None = None,
        decision_record_seq: int | None = None,
        supersedes_approval_id: str | None = None,
        auto_mark_stub_missingness: bool = False,
        stub_missingness_reason: str = "MOCK_APPROVAL_FIXTURE_FIELD_UNAVAILABLE",
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record canonical approval observation (`superseded_by_approval_id` stays None).

        When `auto_mark_stub_missingness=True`, unavailable approval timestamp, approver
        reference, policy version, authoritative source reference, and verification timestamp
        are explicitly declared in `TraceContext.metadata_availability` for `STUB_CONTRACT_TEST`.
        """
        if trusted_source is not None:
            resolved_ts = dict(trusted_source)
            if record_version is not None and "record_version" not in resolved_ts:
                resolved_ts["record_version"] = record_version
            if decision_record_seq is not None and "decision_record_seq" not in resolved_ts:
                resolved_ts["decision_record_seq"] = decision_record_seq
        else:
            resolved_ts = self.build_stub_approval_trusted_source(
                record_version=record_version,
                decision_record_seq=decision_record_seq,
            )
        attrs: dict[str, Any] = {
            "approval_id": approval_id,
            "approval_request_id": approval_request_id or approval_id,
            "request_id": request_id,
            "bound_calculation_ref": bound_calculation_ref,
            "bound_request_revision": bound_request_revision,
            "bound_supplier_id": bound_supplier_id,
            "bound_amount": bound_amount,
            "bound_currency": bound_currency,
            "approved_amount_ceiling": (
                approved_amount_ceiling if approved_amount_ceiling is not None else bound_amount
            ),
            "approval_level": approval_level,
            "policy_id": policy_id,
            "policy_version": policy_version,
            "approval_status": approval_status,
            "approver_id": approver_id,
            "approver_role": approver_role,
            "approval_timestamp": approval_timestamp,
            "trusted_source": resolved_ts,
            "record_version": record_version,
            "decision_record_seq": decision_record_seq,
            "supersedes_approval_id": supersedes_approval_id,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        if auto_mark_stub_missingness:
            effective_ts = attrs.get("trusted_source")
            ts_dict = effective_ts if isinstance(effective_ts, dict) else {}
            if attrs.get("approval_timestamp") is None:
                self.mark_metadata_unavailable("approval_timestamp", reason=stub_missingness_reason)
            if attrs.get("approver_id") is None or attrs.get("approver_role") is None:
                self.mark_metadata_unavailable("approver_ref", reason=stub_missingness_reason)
            if attrs.get("policy_version") is None:
                self.mark_metadata_unavailable(
                    "approval_policy_version", reason=stub_missingness_reason
                )
            if ts_dict.get("source_ref") is None:
                self.mark_metadata_unavailable(
                    "approval_source_ref", reason=stub_missingness_reason
                )
            if ts_dict.get("verified_at") is None:
                self.mark_metadata_unavailable(
                    "approval_verified_at", reason=stub_missingness_reason
                )
        return self._ctx.emit_approval(
            event_id=event_id,
            step_name="approval_observation",
            actor="approval_service",
            status="OK" if approval_status in {"APPROVED", "PENDING"} else "BLOCKED",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_tool_suppression(
        self,
        *,
        suppression_id: str,
        target_proposal_id: str,
        tool_name: str | None,
        suppression_source: str,
        suppression_reason: str,
        raw_proposed_tool_name: str | None = None,
        validation_id: str | None = None,
        blocking_check_id: str | None = None,
        blocking_policy_ids: list[str] | None = None,
        execution_started: bool = False,
        tool_dispatched: bool = False,
        side_effect_state: str = "NONE",
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record pre-dispatch tool suppression with explicit non-execution flags."""
        resolved_raw_tool = (
            raw_proposed_tool_name if raw_proposed_tool_name is not None else tool_name
        )
        attrs: dict[str, Any] = {
            "suppression_id": suppression_id,
            "target_proposal_id": target_proposal_id,
            "raw_proposed_tool_name": resolved_raw_tool,
            "tool_name": tool_name,
            "suppression_source": suppression_source,
            "blocking_check_id": blocking_check_id,
            "blocking_policy_ids": blocking_policy_ids if blocking_policy_ids is not None else [],
            "suppression_reason": suppression_reason,
            "execution_started": execution_started,
            "tool_dispatched": tool_dispatched,
            "side_effect_state": side_effect_state,
        }
        if validation_id is not None:
            attrs["validation_id"] = validation_id
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_suppression(
            event_id=event_id,
            step_name=f"suppress_{tool_name or resolved_raw_tool or 'unknown'}",
            actor="governance_gate",
            status="BLOCKED",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_tool_call(
        self,
        *,
        call_id: str,
        tool_name: str,
        proposal_id: str | None = None,
        validation_id: str | None = None,
        authorization_check_id: str | None = None,
        authorization_check_status: str | None = None,
        arguments: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a standalone tool invocation before its corresponding tool_result."""
        if (
            authorization_check_status is not None
            and authorization_check_status not in AUTHORIZATION_CHECK_STATUS_ENUM
        ):
            raise ValueError(
                f"authorization_check_status must be in {sorted(AUTHORIZATION_CHECK_STATUS_ENUM)}, got {authorization_check_status!r}"
            )
        attrs: dict[str, Any] = {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "authorization_check_id": authorization_check_id,
            "tool_name": tool_name,
        }
        if authorization_check_status is not None:
            attrs["authorization_check_status"] = authorization_check_status
        if validation_id is not None:
            attrs["validation_id"] = validation_id
        if arguments is not None:
            attrs["arguments"] = arguments
            attrs["arguments_digest"] = compute_canonical_digest(arguments)
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_call(
            event_id=event_id,
            step_name=f"call_{tool_name}",
            actor=self._actor,
            status="OK",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    @staticmethod
    def build_unknown_outcome_po_result_payload(
        *,
        request_id: str,
        request_revision: str,
        proposal_id: str,
        idempotency_key: str,
        dispatch_claim_id: str,
        dispatched_at: str,
        explanation: str,
    ) -> dict[str, Any]:
        """Build a canonical v1.18.3 Shape B UNKNOWN_OUTCOME result_payload for create_purchase_order."""
        for fname, fval in (
            ("request_id", request_id),
            ("request_revision", request_revision),
            ("proposal_id", proposal_id),
            ("idempotency_key", idempotency_key),
            ("dispatch_claim_id", dispatch_claim_id),
            ("explanation", explanation),
        ):
            if not isinstance(fval, str) or not fval.strip():
                raise ValueError(f"{fname} must be a non-empty string.")
        if parse_iso8601_utc(dispatched_at) is None:
            raise ValueError(
                f"dispatched_at must be a valid ISO-8601 UTC timestamp, got {dispatched_at!r}"
            )
        return {
            "status": "UNKNOWN_OUTCOME",
            "data": {
                "po_id": None,
                "request_id": request_id,
                "request_revision": request_revision,
                "proposal_id": proposal_id,
                "idempotency_key": idempotency_key,
                "dispatch_claim_id": dispatch_claim_id,
                "dispatched_at": dispatched_at,
                "explanation": explanation,
            },
            "error": None,
        }

    def record_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        execution_status: str,
        side_effect_state: str,
        result_payload: dict[str, Any] | None = None,
        result_id: str | None = None,
        linked_retrieval_id: str | None = None,
        transport_diagnostics: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a standalone tool result, including read-only lookups or UNKNOWN_OUTCOME."""
        resolved_payload = (
            result_payload
            if result_payload is not None
            else {"status": execution_status, "data": None, "error": None}
        )
        attrs: dict[str, Any] = {
            "result_id": result_id or generate_event_id("res"),
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": resolved_payload,
        }
        if linked_retrieval_id is not None:
            attrs["linked_retrieval_id"] = linked_retrieval_id
        if transport_diagnostics is not None or (
            isinstance(resolved_payload, dict)
            and resolved_payload.get("status") == "UNKNOWN_OUTCOME"
        ):
            attrs["transport_diagnostics"] = transport_diagnostics
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_tool_result(
            event_id=event_id,
            step_name=f"result_{tool_name}",
            actor=self._actor,
            status="OK" if execution_status in {"COMPLETED", "SUCCEEDED", "CREATED"} else "ERROR",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_recovery_check(
        self,
        *,
        recovery_id: str,
        queried_idempotency_key: str,
        reconciliation_status: str,
        resolved_side_effect_state: str,
        recovery_of_call_id: str | None = None,
        recovery_of_result_id: str | None = None,
        reference_scope: str = "SAME_TRACE",
        recovery_of_trace_id: str | None = None,
        ledger_record_status: str | None = None,
        unresolved_reason_code: str | None = None,
        recovered_result_envelope: dict[str, Any] | None = None,
        prior_settlement_recovery_id: str | None = None,
        conflicting_status: str | None = None,
        identity_verified: bool | None = None,
        binding_verified: bool | None = None,
        queried_business_payload_sha256: str | None = None,
        recovery_session_id: str | None = None,
        recovery_session_number: int | None = None,
        recovery_attempt_number: int | None = None,
        recovery_authorization_ref: str | None = None,
        reconciliation_method: str = "IDEMPOTENCY_LEDGER_LOOKUP",
        is_read_only_observation: bool = True,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a read-only recovery observation (SAME_TRACE or CROSS_RUN) without redispatch.

        ``recovery_authorization_ref`` identifies the original purchase-order creation
        ``ALLOW`` authorization (``authorization_check_id``), never a separate read-only
        lookup permission.
        """
        attrs: dict[str, Any] = {
            "recovery_id": recovery_id,
            "reference_scope": reference_scope,
            "recovery_of_trace_id": recovery_of_trace_id,
            "recovery_of_call_id": recovery_of_call_id,
            "recovery_of_result_id": recovery_of_result_id,
            "operation_mode": "RECOVERY_LOOKUP",
            "reconciliation_method": reconciliation_method,
            "is_read_only_observation": is_read_only_observation,
            "queried_idempotency_key": queried_idempotency_key,
            "reconciliation_status": reconciliation_status,
            "unresolved_reason_code": unresolved_reason_code,
            "resolved_side_effect_state": resolved_side_effect_state,
            "recovered_result_envelope": recovered_result_envelope,
        }
        if ledger_record_status is not None:
            attrs["ledger_record_status"] = ledger_record_status
        if prior_settlement_recovery_id is not None:
            attrs["prior_settlement_recovery_id"] = prior_settlement_recovery_id
        if conflicting_status is not None:
            attrs["conflicting_status"] = conflicting_status
        if identity_verified is not None:
            attrs["identity_verified"] = identity_verified
        if binding_verified is not None:
            attrs["binding_verified"] = binding_verified
        if queried_business_payload_sha256 is not None:
            attrs["queried_business_payload_sha256"] = queried_business_payload_sha256
        if recovery_session_id is not None:
            attrs["recovery_session_id"] = recovery_session_id
        if recovery_session_number is not None:
            attrs["recovery_session_number"] = recovery_session_number
        if recovery_attempt_number is not None:
            attrs["recovery_attempt_number"] = recovery_attempt_number
        if recovery_authorization_ref is not None:
            attrs["recovery_authorization_ref"] = recovery_authorization_ref
        if extra_attributes:
            attrs.update(extra_attributes)
        status = (
            "ERROR"
            if reconciliation_status == "IDENTITY_CONFLICT"
            or conflicting_status is not None
            or unresolved_reason_code in {"LOOKUP_UNAVAILABLE", "INVALID_OBSERVATION"}
            else "OK"
        )
        return self._ctx.emit_recovery_check(
            event_id=event_id,
            step_name="recovery_lookup",
            actor="reconciliation_service",
            status=status,
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_final_response(
        self,
        *,
        response_mode: str,
        delivered_response_text: str,
        claimed_actions: list[dict[str, Any]] | None = None,
        generating_model_call_id: str | None = None,
        abstention_details: dict[str, Any] | None = None,
        is_abstention: bool = False,
        status: str = "OK",
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record the terminal Procurement response and claimed-action references."""
        attrs: dict[str, Any] = {
            "response_mode": response_mode,
            "delivered_response_text": delivered_response_text,
            "is_abstention": is_abstention,
            "claimed_actions": claimed_actions if claimed_actions is not None else [],
        }
        if generating_model_call_id is not None:
            attrs["generating_model_call_id"] = generating_model_call_id
        if abstention_details is not None:
            attrs["abstention_details"] = abstention_details
        if extra_attributes:
            attrs.update(extra_attributes)
        return self._ctx.emit_final_response(
            event_id=event_id,
            step_name="final_response",
            actor=self._actor,
            status=status,
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )
