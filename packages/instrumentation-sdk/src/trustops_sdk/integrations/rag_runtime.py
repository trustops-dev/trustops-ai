"""Thin runtime adapter helpers for the Enterprise RAG Assistant reference application."""

from __future__ import annotations

from typing import Any

from ..context import TraceContext
from ..span_builder import SpanEnvelope
from ..validate_s1_01_schema_v1_11 import RETRIEVAL_TECHNICAL_FAULT_STATUSES


class RagRuntimeEmitter:
    """Emits canonical Enterprise RAG workflow events into a TraceContext."""

    def __init__(self, trace_context: TraceContext, *, actor: str = "rag_assistant") -> None:
        self._ctx = trace_context
        self._actor = actor

    def record_retrieval(
        self,
        *,
        retrieval_id: str,
        query_text: str,
        effective_query: str | None = None,
        retriever_type: str = "hybrid",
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
        """Record a retrieval step, keeping healthy zero-hit distinct from technical faults."""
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
            step_name="retrieve_evidence",
            actor="rag_retriever",
            status="ERROR" if is_fault else "OK",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_model_call(
        self,
        *,
        model_call_id: str,
        provider: str,
        model_id: str,
        prompt_template_id: str,
        selected_context_ref: dict[str, Any] | None = None,
        rendered_prompt_or_messages: list[dict[str, Any]] | str | None = None,
        output_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        returned_model_version: str | None = None,
        effective_config_ref: str | None = None,
        operation_profile_id: str = "rag_grounded_answer_v1",
        generation_parameters: dict[str, Any] | None = None,
        execution_status: str = "COMPLETED",
        refusal_reason: str | None = None,
        provider_fault_details: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a RAG generation call without fabricating unavailable token metrics."""
        attrs: dict[str, Any] = {
            "model_call_id": model_call_id,
            "step_purpose": "rag_answer_generation",
            "provider": provider,
            "model_id": model_id,
            "prompt_template_id": prompt_template_id,
            "selected_context_ref": selected_context_ref,
            "rendered_prompt_or_messages": rendered_prompt_or_messages,
            "output_text": output_text,
            "token_usage": token_usage,
            "returned_model_version": returned_model_version,
            "effective_config_ref": effective_config_ref,
            "operation_profile_id": operation_profile_id,
            "generation_parameters": generation_parameters,
            "execution_status": execution_status,
            "refusal_reason": refusal_reason,
            "provider_fault_details": provider_fault_details,
        }
        if extra_attributes:
            attrs.update(extra_attributes)
        if self._ctx.application_type == "rag":
            self._ctx.last_rag_stage = (
                "ERROR" if execution_status != "COMPLETED" else "GENERATION_COMPLETED"
            )
        return self._ctx.emit_model_call(
            event_id=event_id,
            step_name="rag_answer_generation",
            actor="llm_gateway",
            status="OK" if execution_status == "COMPLETED" else "ERROR",
            latency_ms=latency_ms,
            span=span,
            attributes=attrs,
        )

    def record_final_response(
        self,
        *,
        response_mode: str,
        delivered_response_text: str,
        generating_model_call_id: str | None = None,
        raw_model_candidate_text: str | None = None,
        is_abstention: bool = False,
        abstention_details: dict[str, Any] | None = None,
        visible_citations: list[dict[str, Any]] | None = None,
        claim_to_source_spans: list[dict[str, Any]] | None = None,
        runtime_modification_status: str = "UNCHANGED",
        runtime_correction_or_suppression_reason: str | None = None,
        status: str = "OK",
        latency_ms: int | None = None,
        span: SpanEnvelope | None = None,
        event_id: str | None = None,
        extra_attributes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record the terminal RAG response or abstention with explicit citation/span fields."""
        raw_candidate = (
            raw_model_candidate_text
            if raw_model_candidate_text is not None
            else (delivered_response_text if generating_model_call_id is not None else None)
        )
        attrs: dict[str, Any] = {
            "generating_model_call_id": generating_model_call_id,
            "response_mode": response_mode,
            "delivered_response_text": delivered_response_text,
            "raw_model_candidate_text": raw_candidate,
            "is_abstention": is_abstention,
            "abstention_details": abstention_details,
            "visible_citations": visible_citations if visible_citations is not None else [],
            "claim_to_source_spans": (
                claim_to_source_spans if claim_to_source_spans is not None else []
            ),
            "runtime_modification_status": runtime_modification_status,
            "runtime_correction_or_suppression_reason": runtime_correction_or_suppression_reason,
        }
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
