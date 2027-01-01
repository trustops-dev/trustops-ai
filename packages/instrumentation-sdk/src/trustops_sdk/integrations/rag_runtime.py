"""Thin runtime adapter helpers for the Enterprise RAG Assistant reference application."""

from __future__ import annotations

import math
from typing import Any

from ..context import TraceContext
from ..identifiers import compute_content_hash
from ..span_builder import SpanEnvelope
from ..validate_s1_01_schema_v1_11 import (
    BARE_SHA256_RE,
    OFFLINE_MODEL_PROVIDERS,
    RETRIEVAL_FAULT_ENGINES,
    RETRIEVAL_TECHNICAL_FAULT_STATUSES,
    SQLITE_FTS5_BM25_DIRECTION,
    SQLITE_FTS5_BM25_METRIC,
    SQLITE_FTS5_BM25_TIE_BREAK_RULE,
    UNSANITIZED_FAULT_RE,
    is_strict_int,
)

OFFLINE_PROVIDER_ID = "offline_deterministic_mock"


class RagRuntimeEmitter:
    """Emits canonical Enterprise RAG workflow events into a TraceContext."""

    def __init__(self, trace_context: TraceContext, *, actor: str = "rag_assistant") -> None:
        self._ctx = trace_context
        self._actor = actor

    @staticmethod
    def build_offline_metadata_availability(
        *,
        token_reason: str = "Offline deterministic mock execution produces no LLM token usage.",
        transport_reason: str = "Offline deterministic mock executes locally without network transport.",
        latency_status: str = "AVAILABLE",
        latency_reason: str | None = None,
        retriever_scores_status: str = "AVAILABLE",
        retriever_scores_reason: str | None = None,
    ) -> dict[str, Any]:
        """Build truthful metadata_availability declarations for offline RAG execution."""
        if not isinstance(token_reason, str) or not token_reason.strip():
            raise ValueError("token_reason must be a non-empty string.")
        if not isinstance(transport_reason, str) or not transport_reason.strip():
            raise ValueError("transport_reason must be a non-empty string.")
        return {
            "token_usage": {
                "status": "UNAVAILABLE_OFFLINE_MOCK",
                "reason": token_reason.strip(),
            },
            "provider_transport_evidence": {
                "status": "NOT_APPLICABLE_OFFLINE_MOCK",
                "reason": transport_reason.strip(),
            },
            "returned_model_version": {
                "status": "UNAVAILABLE_OFFLINE_MOCK",
                "reason": "Offline deterministic mock has no remote provider build version.",
            },
            "generation_parameters_enforcement": {
                "status": "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK",
                "reason": (
                    "Declared operation-profile generation_parameters are preserved for schema "
                    "parity; the deterministic mock neither samples nor enforces a token cap."
                ),
            },
            "latency_ms": {"status": latency_status, "reason": latency_reason},
            "retriever_scores": {
                "status": retriever_scores_status,
                "reason": retriever_scores_reason,
            },
        }

    @staticmethod
    def build_offline_declared_generation_parameters(
        *,
        temperature: float = 0.0,
        top_p: float = 1.0,
        max_output_tokens: int = 1024,
        structured_output_schema: str = "RagGroundedAnswer_v1",
    ) -> dict[str, Any]:
        """Build declared-only generation_parameters for deterministic offline mock calls (Decision 2A)."""
        return {
            "temperature": temperature,
            "top_p": top_p,
            "max_output_tokens": max_output_tokens,
            "structured_output_schema": structured_output_schema,
            "parameter_enforcement_mode": "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK",
        }

    @staticmethod
    def build_max_tokens_truncation_fault_details(
        *,
        provider: str,
        error_code: str = "ERR_OUTPUT_TRUNCATED_MAX_TOKENS",
        sanitized_diagnostic_summary: str = (
            "Model generation reached configured max_output_tokens with partial output "
            "and no transport interruption."
        ),
        http_status: int | None = None,
        grpc_status_code: str | None = None,
    ) -> dict[str, Any]:
        """Build canonical Decision 1A provider_fault_details for controlled MAX_TOKENS truncation."""
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string.")
        if not isinstance(error_code, str) or not error_code.strip():
            raise ValueError("error_code must be a non-empty string.")
        summary = " ".join(sanitized_diagnostic_summary.splitlines()).strip()
        summary = UNSANITIZED_FAULT_RE.sub("[REDACTED]", summary)[:240]
        if not summary:
            raise ValueError("sanitized_diagnostic_summary must be non-empty.")
        return {
            "fault_stage": "RESPONSE_STREAM_OR_PARSE",
            "provider": provider.strip(),
            "error_category": "OUTPUT_TRUNCATED_MAX_TOKENS",
            "error_code": error_code.strip(),
            "http_status": http_status,
            "grpc_status_code": grpc_status_code,
            "retryable": False,
            "outcome_certainty": "PARTIAL_OUTPUT_TRUNCATED",
            "sanitized_diagnostic_summary": summary,
            "request_transport_evidence": None,
        }

    @staticmethod
    def build_sqlite_fts5_bm25_score_semantics(
        *,
        score_availability: str = "AVAILABLE",
    ) -> dict[str, Any]:
        """Build canonical E06 Option A SQLITE_FTS5_BM25 score_semantics metadata."""
        return {
            "metric_type": SQLITE_FTS5_BM25_METRIC,
            "score_direction": SQLITE_FTS5_BM25_DIRECTION,
            "score_availability": score_availability,
            "tie_break_rule": SQLITE_FTS5_BM25_TIE_BREAK_RULE,
        }

    @staticmethod
    def build_bm25_retrieved_document(
        *,
        doc_id: str,
        chunk_id: str,
        doc_version: str,
        source_id: str,
        rank: int,
        score: float,
        content_snippet: str,
        included_in_prompt: bool,
        selection_or_exclusion_reason: str,
        prompt_context_order: int | None = None,
        canonical_chunk_slice: str | None = None,
        formatting_prefix_applied: str = "",
        source_metadata: dict[str, Any] | None = None,
        source_document_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Build a retrieved_documents[] entry preserving exact native finite BM25 scores."""
        if not is_strict_int(rank) or rank < 1:
            raise ValueError(f"rank must be a positive int, got {rank!r}")
        if (
            not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not math.isfinite(float(score))
        ):
            raise ValueError(f"BM25 score must be a finite number, got {score!r}")
        doc: dict[str, Any] = {
            "doc_id": doc_id,
            "chunk_id": chunk_id,
            "doc_version": doc_version,
            "source_id": source_id,
            "rank": rank,
            "score": score,
            "content_snippet": content_snippet,
            "content_hash": compute_content_hash(content_snippet),
            "included_in_prompt": included_in_prompt,
            "selection_or_exclusion_reason": selection_or_exclusion_reason,
            "source_metadata": dict(source_metadata) if source_metadata is not None else {},
        }
        if source_document_sha256 is not None:
            if BARE_SHA256_RE.match(source_document_sha256) is None:
                raise ValueError(
                    "source_document_sha256 must be a bare 64-character lowercase hex SHA-256."
                )
            doc["source_document_sha256"] = source_document_sha256
        if included_in_prompt:
            if not is_strict_int(prompt_context_order) or prompt_context_order < 1:
                raise ValueError(
                    "included_in_prompt=True requires positive int prompt_context_order."
                )
            resolved_slice = (
                canonical_chunk_slice if canonical_chunk_slice is not None else content_snippet
            )
            if resolved_slice not in content_snippet:
                raise ValueError("canonical_chunk_slice must be a substring of content_snippet.")
            start_idx = content_snippet.index(resolved_slice)
            doc["prompt_context_order"] = prompt_context_order
            doc["canonical_chunk_slice"] = resolved_slice
            doc["canonical_chunk_char_span"] = {
                "start": start_idx,
                "end": start_idx + len(resolved_slice),
            }
            doc["formatting_prefix_applied"] = formatting_prefix_applied
            doc["exact_selected_text"] = f"{formatting_prefix_applied}{resolved_slice}"
        else:
            doc["prompt_context_order"] = None
            doc["canonical_chunk_slice"] = None
            doc["canonical_chunk_char_span"] = None
            doc["formatting_prefix_applied"] = None
            doc["exact_selected_text"] = None
        return doc

    @staticmethod
    def build_sqlite_fts5_retrieval_fault_details(
        *,
        fault_stage: str = "INDEX_OR_SQL_DISPATCH",
        error_category: str = "VECTOR_STORE_OR_SQL_ERROR",
        error_code: str = "ERR_SQLITE_FTS5_QUERY_FAILED",
        retryable: bool = False,
        outcome_certainty: str = "NO_RESULTS_RETURNED_ENGINE_FAULT",
        sanitized_diagnostic_summary: str = "SQLite FTS5 retrieval query failed.",
        provider_or_engine: str = "sqlite_fts5",
    ) -> dict[str, Any]:
        """Build canonical sanitized retrieval_fault_details for sqlite_fts5 faults."""
        if provider_or_engine not in RETRIEVAL_FAULT_ENGINES:
            raise ValueError(f"Unsupported retrieval fault engine: {provider_or_engine!r}")
        if not isinstance(error_code, str) or not error_code.strip():
            raise ValueError("error_code must be a non-empty string.")
        if not isinstance(retryable, bool):
            raise ValueError("retryable must be a boolean.")
        summary = " ".join(sanitized_diagnostic_summary.splitlines()).strip()
        summary = UNSANITIZED_FAULT_RE.sub("[REDACTED]", summary)[:240]
        if not summary:
            raise ValueError("sanitized_diagnostic_summary must be non-empty.")
        return {
            "fault_stage": fault_stage,
            "provider_or_engine": provider_or_engine,
            "error_category": error_category,
            "error_code": error_code.strip(),
            "retryable": retryable,
            "outcome_certainty": outcome_certainty,
            "sanitized_diagnostic_summary": summary,
        }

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
        if provider in OFFLINE_MODEL_PROVIDERS:
            if token_usage is not None:
                raise ValueError(
                    f"Offline provider {provider!r} must keep token_usage=None (no fabricated usage)."
                )
            if returned_model_version is not None:
                raise ValueError(
                    f"Offline provider {provider!r} must keep returned_model_version=None."
                )
            if (
                isinstance(provider_fault_details, dict)
                and provider_fault_details.get("request_transport_evidence") is not None
            ):
                raise ValueError(
                    f"Offline provider {provider!r} must keep request_transport_evidence=None."
                )
            if (
                isinstance(generation_parameters, dict)
                and generation_parameters.get("parameter_enforcement_mode")
                == "ENFORCED_BY_PROVIDER"
            ):
                raise ValueError(
                    f"Offline provider {provider!r} cannot assert parameter_enforcement_mode='ENFORCED_BY_PROVIDER'."
                )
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
        """Record the terminal RAG response or abstention with explicit citation/span fields.

        RC-07: Preserves observed raw_model_candidate_text verbatim and uses explicit None
        when absent (never falls back to delivered_response_text).
        """
        attrs: dict[str, Any] = {
            "generating_model_call_id": generating_model_call_id,
            "response_mode": response_mode,
            "delivered_response_text": delivered_response_text,
            "raw_model_candidate_text": raw_model_candidate_text,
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
