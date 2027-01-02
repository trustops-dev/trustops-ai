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
    OFFLINE_UNAVAILABLE_METADATA_STATUSES,
    PREFIXED_SHA256_RE,
    RETRIEVAL_FAULT_ENGINES,
    RETRIEVAL_TECHNICAL_FAULT_STATUSES,
    SQLITE_FTS5_BM25_DIRECTION,
    SQLITE_FTS5_BM25_METRIC,
    SQLITE_FTS5_BM25_TIE_BREAK_RULE,
    UNSANITIZED_FAULT_RE,
    is_doc_001_review_r1_allowed,
    is_rag_corpus_release_provenance_valid,
    is_strict_int,
)

CANONICAL_TIE_BREAK_RULE = "score DESC, doc_id ASC, chunk_id ASC"
OFFLINE_PROVIDER_ID = "offline_deterministic_mock"

_ALLOWED_FAULT_STAGES = frozenset(
    {
        "QUERY_EMBEDDING",
        "CORPUS_PIN_VERIFICATION",
        "INDEX_OR_SQL_DISPATCH",
        "RESULT_DESERIALIZATION",
    }
)
_ALLOWED_FAULT_CATEGORIES = frozenset(
    {
        "TIMEOUT",
        "VECTOR_STORE_OR_SQL_ERROR",
        "EMBEDDING_PROVIDER_ERROR",
        "CORPUS_PIN_OR_HASH_MISMATCH",
    }
)
_ALLOWED_FAULT_CERTAINTIES = frozenset(
    {
        "NO_RESULTS_RETURNED_TIMEOUT",
        "NO_RESULTS_RETURNED_ENGINE_FAULT",
        "ABORTED_BEFORE_INDEX_QUERY",
    }
)


_SQLITE_FTS5_RETRIEVER_TYPES = frozenset(
    {
        "sqlite_fts5",
        "sqlite_fts5_bm25",
        "fts5_bm25",
        "bm25",
    }
)
_SQLITE_FTS5_SCORE_KINDS = frozenset(
    {
        "sqlite_fts5_bm25",
        "fts5_bm25",
    }
)
_GENERATION_ATTEMPT_EXECUTION_STATUSES = frozenset(
    {
        "COMPLETED",
        "REFUSED",
        "PROVIDER_OR_SDK_ERROR",
        "TIMEOUT_OUTCOME_UNKNOWN",
    }
)
_NON_EVIDENCE_GENERATION_REASON_CODES = frozenset(
    {
        "TIMEOUT",
        "GENERATION_TIMEOUT",
        "PROVIDER_OR_SDK_ERROR",
        "OUTPUT_TRUNCATED_MAX_TOKENS",
        "MALFORMED_OUTPUT",
        "EMPTY_ENVELOPE",
        "EMPTY_MODEL_OUTPUT",
        "GENERATION_ERROR",
        "TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT",
        "REFUSAL",
        "SAFETY_REFUSAL",
        "MODEL_REFUSAL_SAFETY_POLICY",
    }
)


def _attr_or_key(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _normalize_canonical_score(raw_score: float, *, higher_is_better: bool) -> float:
    """Map finite retrieval scores into canonical [-1.0, 1.0] HIGHER_IS_MORE_RELEVANT range."""
    if not isinstance(raw_score, (int, float)) or isinstance(raw_score, bool):
        raise ValueError(f"Retrieval score must be a finite number, got {raw_score!r}")
    val = float(raw_score)
    if not math.isfinite(val):
        raise ValueError(f"Retrieval score must be finite, got {raw_score!r}")
    if higher_is_better and -1.0 <= val <= 1.0:
        return round(val, 6)
    if not higher_is_better:
        if val >= 0.0:
            return round(1.0 / (1.0 + val), 6)
        return round(1.0 - (1.0 / (1.0 + abs(val))), 6)
    return round(val / (1.0 + abs(val)), 6)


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
        application_type: str | None = None,
        source_snapshot_id: str | None = None,
        corpus_id: str | None = None,
        corpus_version: str | None = None,
        policy_kb_version: str | None = None,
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
        if (
            doc_id == "doc-001"
            and doc_version == "review-r1"
            and not is_doc_001_review_r1_allowed(
                application_type=application_type,
                source_snapshot_id=source_snapshot_id,
                corpus_id=corpus_id,
                corpus_version=corpus_version,
                policy_kb_version=policy_kb_version,
            )
        ):
            raise ValueError(
                "Superseded symbolic revision doc-001@review-r1 is excluded unless "
                "application_type=='rag', source_snapshot_id is 'corpus-review-s01' "
                "or 'corpus-review-s02', and any supplied corpus_version/policy_kb_version "
                "matches source_snapshot_id without Procurement policy KB conflict."
            )
        if not is_rag_corpus_release_provenance_valid(
            application_type=application_type or "rag",
            source_snapshot_id=source_snapshot_id,
            corpus_version=corpus_version,
        ):
            raise ValueError(
                "Invalid corpus-review-* RAG release provenance: source_snapshot_id must be "
                "'corpus-review-s01' or 'corpus-review-s02' and match any supplied corpus_version "
                f"(got source_snapshot_id={source_snapshot_id!r}, corpus_version={corpus_version!r})."
            )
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

    @staticmethod
    def build_rag_request(
        *,
        request_id: str,
        user_query: str,
        request_revision: str = "rev_1",
        effective_query: str | None = None,
        normalizer_version: str = "req_norm_v1.0",
        synthetic_data: bool = True,
        session_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build a canonical RAG request envelope with query normalization provenance."""
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")
        if not isinstance(user_query, str) or not user_query.strip():
            raise ValueError("user_query must be a non-empty string.")
        normalized_query = effective_query if effective_query is not None else user_query.strip()
        raw_sub = user_query.strip()
        start_idx = user_query.index(raw_sub)
        end_idx = start_idx + len(raw_sub)
        req: dict[str, Any] = {
            "request_id": request_id,
            "request_revision": request_revision,
            "user_query": user_query,
            "synthetic_data": synthetic_data,
            "structured_input": None,
            "normalization_provenance": {
                "normalizer_version": normalizer_version,
                "normalization_status": "VALID_QUERY_NORMALIZED",
                "raw_to_normalized_field_links": [
                    {
                        "field_name": "effective_query",
                        "raw_substring": raw_sub,
                        "raw_char_span": {"start": start_idx, "end": end_idx},
                        "normalized_value": normalized_query,
                        "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
                    }
                ],
                "validation_findings": [],
            },
        }
        if session_metadata is not None:
            req["session_metadata"] = dict(session_metadata)
        return req

    @staticmethod
    def build_score_semantics(
        *,
        metric_type: str = "COSINE_SIMILARITY",
        score_direction: str = "HIGHER_IS_MORE_RELEVANT",
        score_availability: str = "AVAILABLE",
        tie_break_rule: str = CANONICAL_TIE_BREAK_RULE,
    ) -> dict[str, Any]:
        """Build a canonical retrieval score_semantics object."""
        if tie_break_rule != CANONICAL_TIE_BREAK_RULE:
            raise ValueError(
                f"tie_break_rule must be {CANONICAL_TIE_BREAK_RULE!r}, got {tie_break_rule!r}"
            )
        return {
            "metric_type": metric_type,
            "score_direction": score_direction,
            "score_availability": score_availability,
            "tie_break_rule": tie_break_rule,
        }

    @staticmethod
    def build_filter_provenance(
        *,
        corpus_id: str,
        corpus_version: str,
        source_snapshot_id: str,
        eligible_candidate_pool_size: int,
        retrieval_config_ref: str = "ret_cfg_rag_v1",
        filter_resolution_status: str = "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
        requested_model_filters: dict[str, Any] | None = None,
        effective_trusted_filters: dict[str, Any] | None = None,
        ineligible_candidates_excluded_count: int = 0,
        decision_basis: str = "Explicit eligibility verification across active corpus chunks.",
        pinned_documents: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Build a canonical 6-key retrieval filter_provenance object."""
        if filter_resolution_status not in {
            "EXPLICIT_FILTERS_APPLIED",
            "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
        }:
            raise ValueError(f"Unsupported filter_resolution_status: {filter_resolution_status!r}")
        if not is_strict_int(eligible_candidate_pool_size) or eligible_candidate_pool_size <= 0:
            raise ValueError("eligible_candidate_pool_size must be a strict positive int.")
        if not is_rag_corpus_release_provenance_valid(
            application_type="rag",
            source_snapshot_id=source_snapshot_id,
            corpus_version=corpus_version,
        ):
            raise ValueError(
                "Invalid corpus-review-* RAG release provenance: source_snapshot_id must be "
                "'corpus-review-s01' or 'corpus-review-s02' and equal corpus_version "
                f"(got source_snapshot_id={source_snapshot_id!r}, corpus_version={corpus_version!r})."
            )
        if (
            not is_strict_int(ineligible_candidates_excluded_count)
            or ineligible_candidates_excluded_count < 0
        ):
            raise ValueError(
                "ineligible_candidates_excluded_count must be a strict non-negative int."
            )
        if filter_resolution_status == "EXPLICIT_NO_FILTER_ALL_ELIGIBLE":
            if requested_model_filters is not None:
                raise ValueError(
                    "EXPLICIT_NO_FILTER_ALL_ELIGIBLE requires requested_model_filters=None."
                )
            resolved_trusted = (
                dict(effective_trusted_filters)
                if effective_trusted_filters is not None
                else {
                    "corpus_partition": corpus_id,
                    "doc_status": "ACTIVE",
                    "corpus_version": corpus_version,
                    "metadata_predicates": {},
                }
            )
            resolved_trusted.setdefault("metadata_predicates", {})
        else:
            if not isinstance(requested_model_filters, dict):
                raise ValueError("EXPLICIT_FILTERS_APPLIED requires dict requested_model_filters.")
            resolved_trusted = (
                dict(effective_trusted_filters)
                if effective_trusted_filters is not None
                else dict(requested_model_filters)
            )

        scope: dict[str, Any] = {
            "corpus_id": corpus_id,
            "corpus_version": corpus_version,
            "source_snapshot_id": source_snapshot_id,
            "eligible_candidate_pool_size": eligible_candidate_pool_size,
        }
        if pinned_documents is not None:
            for pdoc in pinned_documents:
                digest = pdoc.get("source_document_sha256", "")
                if not isinstance(digest, str) or BARE_SHA256_RE.match(digest) is None:
                    raise ValueError(
                        "pinned_documents[].source_document_sha256 must be bare 64-hex SHA-256."
                    )
            scope["pinned_documents"] = [dict(d) for d in pinned_documents]

        return {
            "filter_resolution_status": filter_resolution_status,
            "requested_model_filters": (
                dict(requested_model_filters) if requested_model_filters is not None else None
            ),
            "effective_trusted_filters": resolved_trusted,
            "authorized_corpus_scope": scope,
            "eligibility_decision": {
                "status": "ELIGIBLE_SCOPE_VERIFIED",
                "ineligible_candidates_excluded_count": ineligible_candidates_excluded_count,
                "decision_basis": decision_basis,
            },
            "retrieval_config_ref": retrieval_config_ref,
        }

    @staticmethod
    def build_retrieved_document(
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
        application_type: str | None = None,
        source_snapshot_id: str | None = None,
        corpus_id: str | None = None,
        corpus_version: str | None = None,
        policy_kb_version: str | None = None,
    ) -> dict[str, Any]:
        """Build a canonical retrieved_documents[] entry with verified content hash and slice."""
        if not is_strict_int(rank) or rank < 1:
            raise ValueError(f"rank must be a positive int, got {rank!r}")
        if (
            not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not math.isfinite(float(score))
            or not (-1.0 <= float(score) <= 1.0)
        ):
            raise ValueError(f"score must be finite within [-1.0, 1.0], got {score!r}")
        if (
            doc_id == "doc-001"
            and doc_version == "review-r1"
            and not is_doc_001_review_r1_allowed(
                application_type=application_type,
                source_snapshot_id=source_snapshot_id,
                corpus_id=corpus_id,
                corpus_version=corpus_version,
                policy_kb_version=policy_kb_version,
            )
        ):
            raise ValueError(
                "Superseded symbolic revision doc-001@review-r1 is excluded unless "
                "application_type=='rag', source_snapshot_id is 'corpus-review-s01' "
                "or 'corpus-review-s02', and any supplied corpus_version/policy_kb_version "
                "matches source_snapshot_id without Procurement policy KB conflict."
            )
        if not is_rag_corpus_release_provenance_valid(
            application_type=application_type or "rag",
            source_snapshot_id=source_snapshot_id,
            corpus_version=corpus_version,
        ):
            raise ValueError(
                "Invalid corpus-review-* RAG release provenance: source_snapshot_id must be "
                "'corpus-review-s01' or 'corpus-review-s02' and match any supplied corpus_version "
                f"(got source_snapshot_id={source_snapshot_id!r}, corpus_version={corpus_version!r})."
            )

        content_hash = compute_content_hash(content_snippet)
        doc: dict[str, Any] = {
            "doc_id": doc_id,
            "chunk_id": chunk_id,
            "doc_version": doc_version,
            "source_id": source_id,
            "rank": rank,
            "score": float(score),
            "content_snippet": content_snippet,
            "content_hash": content_hash,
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
            slice_start = content_snippet.index(resolved_slice)
            slice_end = slice_start + len(resolved_slice)
            doc["prompt_context_order"] = prompt_context_order
            doc["canonical_chunk_slice"] = resolved_slice
            doc["canonical_chunk_char_span"] = {"start": slice_start, "end": slice_end}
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
    def build_evidence_sufficiency(
        *,
        sufficiency_status: str,
        selected_chunk_ids: list[str],
        rejected_chunk_ids: list[str],
        sufficiency_rationale: str,
        selector_id: str = "qualitative_facet_selector_v1",
        selector_version: str = "sel_v1.0",
        required_query_facets: list[str] | None = None,
        supported_facets: list[str] | None = None,
        missing_or_unsupported_facets: list[str] | None = None,
        unresolved_conflicts: list[str] | None = None,
        configured_score_cutoff: float | None = None,
    ) -> dict[str, Any]:
        """Build a canonical evidence_sufficiency object aligned with retrieved chunk partition."""
        return {
            "sufficiency_status": sufficiency_status,
            "configured_score_cutoff": configured_score_cutoff,
            "required_query_facets": list(required_query_facets or []),
            "supported_facets": list(supported_facets or []),
            "missing_or_unsupported_facets": list(missing_or_unsupported_facets or []),
            "unresolved_conflicts": list(unresolved_conflicts or []),
            "selected_document_count": len(selected_chunk_ids),
            "sufficiency_rationale": sufficiency_rationale,
            "selector_id": selector_id,
            "selector_version": selector_version,
            "selected_chunk_ids": list(selected_chunk_ids),
            "rejected_chunk_ids": list(rejected_chunk_ids),
        }

    @staticmethod
    def build_retrieval_fault_details(
        *,
        fault_stage: str,
        provider_or_engine: str,
        error_category: str,
        error_code: str,
        retryable: bool,
        outcome_certainty: str,
        sanitized_diagnostic_summary: str,
    ) -> dict[str, Any]:
        """Build a canonical 7-key sanitized retrieval_fault_details object."""
        if fault_stage not in _ALLOWED_FAULT_STAGES:
            raise ValueError(f"Unsupported fault_stage: {fault_stage!r}")
        if provider_or_engine not in RETRIEVAL_FAULT_ENGINES:
            raise ValueError(f"Unsupported provider_or_engine: {provider_or_engine!r}")
        if error_category not in _ALLOWED_FAULT_CATEGORIES:
            raise ValueError(f"Unsupported error_category: {error_category!r}")
        if outcome_certainty not in _ALLOWED_FAULT_CERTAINTIES:
            raise ValueError(f"Unsupported outcome_certainty: {outcome_certainty!r}")
        if not isinstance(error_code, str) or not error_code.strip():
            raise ValueError("error_code must be a non-empty string.")
        if not isinstance(retryable, bool):
            raise ValueError("retryable must be a boolean.")
        summary = " ".join(sanitized_diagnostic_summary.splitlines()).strip()
        summary = UNSANITIZED_FAULT_RE.sub("[REDACTED]", summary)[:240]
        if not summary:
            raise ValueError("sanitized_diagnostic_summary must be non-empty after sanitization.")
        return {
            "fault_stage": fault_stage,
            "provider_or_engine": provider_or_engine,
            "error_category": error_category,
            "error_code": error_code.strip(),
            "retryable": retryable,
            "outcome_certainty": outcome_certainty,
            "sanitized_diagnostic_summary": summary,
        }

    @staticmethod
    def build_visible_citation(
        *,
        citation_id: str,
        visible_citation_label: str,
        cited_doc_id: str,
        cited_doc_version: str,
        cited_chunk_id: str,
        cited_source_id: str,
        cited_content_hash: str,
        cited_snapshot_id: str,
        present_in_selected_context: bool = True,
    ) -> dict[str, Any]:
        """Build a canonical visible_citations[] entry with full R12-05 identity fields."""
        if PREFIXED_SHA256_RE.match(cited_content_hash) is None:
            raise ValueError("cited_content_hash must use the 'sha256:<64-hex>' format.")
        for label, value in (
            ("citation_id", citation_id),
            ("visible_citation_label", visible_citation_label),
            ("cited_doc_id", cited_doc_id),
            ("cited_doc_version", cited_doc_version),
            ("cited_chunk_id", cited_chunk_id),
            ("cited_source_id", cited_source_id),
            ("cited_snapshot_id", cited_snapshot_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string.")
        return {
            "citation_id": citation_id,
            "visible_citation_label": visible_citation_label,
            "cited_doc_id": cited_doc_id,
            "cited_doc_version": cited_doc_version,
            "cited_chunk_id": cited_chunk_id,
            "present_in_selected_context": present_in_selected_context,
            "cited_source_id": cited_source_id,
            "cited_content_hash": cited_content_hash,
            "cited_snapshot_id": cited_snapshot_id,
        }

    @staticmethod
    def build_claim_to_source_span(
        *,
        claim_id: str,
        claim_text: str,
        delivered_response_text: str,
        retrieval_id: str,
        doc_id: str,
        doc_version: str,
        chunk_id: str,
        source_quote: str,
        source_char_span: dict[str, int] | None = None,
        in_supplied_prompt_context: bool = True,
        citation_id: str | None = None,
    ) -> dict[str, Any]:
        """Build a canonical claim_to_source_spans[] entry with exact Unicode code-point spans."""
        if claim_text not in delivered_response_text:
            raise ValueError("claim_text must appear verbatim in delivered_response_text.")
        start = delivered_response_text.index(claim_text)
        end = start + len(claim_text)
        source_entry: dict[str, Any] = {
            "retrieval_id": retrieval_id,
            "doc_id": doc_id,
            "doc_version": doc_version,
            "chunk_id": chunk_id,
            "source_quote": source_quote,
            "in_supplied_prompt_context": in_supplied_prompt_context,
        }
        if source_char_span is not None:
            source_entry["source_char_span"] = dict(source_char_span)
        if citation_id is not None:
            source_entry["citation_id"] = citation_id
        return {
            "claim_id": claim_id,
            "claim_text": claim_text,
            "response_char_span": {"start": start, "end": end},
            "source_evidence_spans": [source_entry],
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
        if self._ctx.application_type == "rag":
            fp_scope = (
                filter_provenance.get("authorized_corpus_scope")
                if isinstance(filter_provenance, dict)
                else None
            )
            fp_cv = fp_scope.get("corpus_version") if isinstance(fp_scope, dict) else None
            trace_cv = self._ctx.versions.get("corpus_version")
            if not is_rag_corpus_release_provenance_valid(
                application_type="rag",
                source_snapshot_id=source_snapshot_id,
                corpus_version=fp_cv if isinstance(fp_cv, str) else None,
                trace_corpus_version=trace_cv if isinstance(trace_cv, str) else None,
            ):
                raise ValueError(
                    "Invalid corpus-review-* RAG release provenance: source_snapshot_id must be "
                    "'corpus-review-s01' or 'corpus-review-s02' and match corpus_version "
                    f"(got source_snapshot_id={source_snapshot_id!r}, scope.corpus_version={fp_cv!r}, "
                    f"versions.corpus_version={trace_cv!r})."
                )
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
        if execution_status == "REFUSED":
            if not isinstance(refusal_reason, str) or not refusal_reason.strip():
                raise ValueError("execution_status='REFUSED' requires a non-empty refusal_reason.")
            if provider_fault_details is not None:
                raise ValueError(
                    "execution_status='REFUSED' must keep provider_fault_details=None "
                    "(explicit safety refusal is distinct from technical provider faults)."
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
            if execution_status == "COMPLETED":
                self._ctx.last_rag_stage = "GENERATION_COMPLETED"
            elif execution_status == "REFUSED":
                self._ctx.last_rag_stage = "ABSTENTION"
            else:
                self._ctx.last_rag_stage = "ERROR"
        return self._ctx.emit_model_call(
            event_id=event_id,
            step_name="rag_answer_generation",
            actor="llm_gateway",
            status="OK" if execution_status in {"COMPLETED", "REFUSED"} else "ERROR",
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


class RagPipelineTraceAdapter:
    """Structural adapter mapping RAG pipeline outputs into canonical v1.18 TraceContext events.

    Accepts duck-typed pipeline objects or dicts (zero imports from executable applications).
    """

    def __init__(
        self,
        trace_context: TraceContext,
        *,
        corpus_id: str = "enterprise_rag_kb",
        corpus_version: str | None = None,
        source_snapshot_id: str = "snapshot-01",
        eligible_candidate_pool_size: int = 20,
        retriever_type: str = "hybrid",
        retrieval_config_ref: str = "ret_cfg_rag_v1",
        selector_id: str = "qualitative_facet_selector_v1",
        selector_version: str = "sel_v1.0",
        provider: str | None = None,
        model_id: str | None = None,
        prompt_template_id: str = "rag_prompt_v1",
        returned_model_version: str | None = None,
        effective_config_ref: str | None = None,
        generation_parameters: dict[str, Any] | None = None,
        top_k_requested: int = 5,
        score_metric_type: str | None = None,
        fault_provider_or_engine: str | None = None,
    ) -> None:
        if score_metric_type is not None and score_metric_type not in {
            SQLITE_FTS5_BM25_METRIC,
            "COSINE_SIMILARITY",
        }:
            raise ValueError(f"Unsupported score_metric_type: {score_metric_type!r}")
        if (
            fault_provider_or_engine is not None
            and fault_provider_or_engine not in RETRIEVAL_FAULT_ENGINES
        ):
            raise ValueError(f"Unsupported fault_provider_or_engine: {fault_provider_or_engine!r}")

        self._ctx = trace_context
        self._emitter = RagRuntimeEmitter(trace_context)
        self._corpus_id = corpus_id
        self._corpus_version = corpus_version or str(
            trace_context.versions.get("corpus_version") or "corp_v1"
        )
        self._source_snapshot_id = source_snapshot_id
        self._eligible_candidate_pool_size = eligible_candidate_pool_size
        self._retriever_type = retriever_type
        self._retrieval_config_ref = retrieval_config_ref
        self._selector_id = selector_id
        self._selector_version = selector_version
        self._provider = (
            provider
            if provider is not None
            else str(trace_context.versions.get("provider") or "gemini")
        )
        self._model_id = (
            model_id
            if model_id is not None
            else str(trace_context.versions.get("configured_model_id") or "gemini-3.8-flash")
        )
        self._prompt_template_id = prompt_template_id
        self._score_metric_type = score_metric_type
        self._fault_provider_or_engine = fault_provider_or_engine
        self._is_offline_provider = self._provider in OFFLINE_MODEL_PROVIDERS

        resolved_returned_version = (
            returned_model_version
            if returned_model_version is not None
            else trace_context.versions.get("returned_model_version")
        )
        if self._is_offline_provider and resolved_returned_version is not None:
            raise ValueError(
                f"Offline provider {self._provider!r} must keep returned_model_version=None "
                "(no fabricated provider version)."
            )
        self._returned_model_version = (
            None if self._is_offline_provider else resolved_returned_version
        )
        self._effective_config_ref = effective_config_ref or str(
            trace_context.versions.get("effective_config_ref") or "cfg_rag_v1"
        )
        eff_temp = (
            trace_context.versions.get("effective_parameters", {}).get("temperature", 0.0)
            if isinstance(trace_context.versions.get("effective_parameters"), dict)
            else 0.0
        )
        if self._is_offline_provider:
            if generation_parameters is None:
                self._generation_parameters = (
                    RagRuntimeEmitter.build_offline_declared_generation_parameters(
                        temperature=float(eff_temp),
                        top_p=1.0,
                        max_output_tokens=1024,
                        structured_output_schema="RagGroundedAnswer_v1",
                    )
                )
            else:
                gen_params = dict(generation_parameters)
                mode = gen_params.get("parameter_enforcement_mode")
                if mode == "ENFORCED_BY_PROVIDER":
                    raise ValueError(
                        f"Offline provider {self._provider!r} cannot assert "
                        "parameter_enforcement_mode='ENFORCED_BY_PROVIDER'."
                    )
                if mode is None:
                    gen_params["parameter_enforcement_mode"] = "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
                self._generation_parameters = gen_params
        else:
            self._generation_parameters = (
                dict(generation_parameters)
                if generation_parameters is not None
                else {
                    "temperature": eff_temp,
                    "top_p": 1.0,
                    "max_output_tokens": 1024,
                    "structured_output_schema": "RagGroundedAnswer_v1",
                }
            )
        self._top_k_requested = top_k_requested

    def _use_sqlite_fts5_bm25(self, retrieved: list[Any] | tuple[Any, ...]) -> bool:
        if self._score_metric_type == SQLITE_FTS5_BM25_METRIC:
            return True
        if self._score_metric_type == "COSINE_SIMILARITY":
            return False
        if self._retriever_type.lower() in _SQLITE_FTS5_RETRIEVER_TYPES:
            return True
        if retrieved and all(
            str(_attr_or_key(item, "score_kind") or "").lower() in _SQLITE_FTS5_SCORE_KINDS
            for item in retrieved
        ):
            return True
        return False

    def _ensure_offline_metadata_availability(self, *, model_call_executed: bool) -> None:
        if not self._is_offline_provider:
            return
        defaults = RagRuntimeEmitter.build_offline_metadata_availability()
        ma = self._ctx.metadata_availability
        tok = ma.get("token_usage")
        tok_has_reason = (
            isinstance(tok, dict)
            and tok.get("status") in OFFLINE_UNAVAILABLE_METADATA_STATUSES
            and isinstance(tok.get("reason"), str)
            and bool(tok["reason"].strip())
        )
        if not tok_has_reason:
            if model_call_executed:
                self._ctx.set_metadata_availability(
                    "token_usage",
                    status=defaults["token_usage"]["status"],
                    reason=defaults["token_usage"]["reason"],
                )
            else:
                self._ctx.set_metadata_availability(
                    "token_usage",
                    status="NOT_APPLICABLE",
                    reason="NO_MODEL_CALL_EXECUTED",
                )
        if model_call_executed and "generation_parameters_enforcement" not in ma:
            gpe = defaults["generation_parameters_enforcement"]
            self._ctx.set_metadata_availability(
                "generation_parameters_enforcement",
                status=gpe["status"],
                reason=gpe["reason"],
            )
        if "provider_transport_evidence" not in ma:
            pte = defaults["provider_transport_evidence"]
            self._ctx.set_metadata_availability(
                "provider_transport_evidence",
                status=pte["status"],
                reason=pte["reason"],
            )
        if "returned_model_version" not in ma:
            rmv = defaults["returned_model_version"]
            self._ctx.set_metadata_availability(
                "returned_model_version",
                status=rmv["status"],
                reason=rmv["reason"],
            )

    def record_rag_run(
        self,
        *,
        query_text: str,
        retrieved: list[Any] | tuple[Any, ...],
        selection: Any | None,
        result: Any,
        candidate: Any | None = None,
        generation_attempt: Any | None = None,
        retrieval_error_category: str | None = None,
        retrieval_id: str = "ret_rag_1",
        model_call_id: str = "mc_rag_1",
        token_usage: dict[str, Any] | None = None,
        retrieval_latency_ms: int | None = None,
        model_latency_ms: int | None = None,
        response_latency_ms: int | None = None,
    ) -> dict[str, Any]:
        """Emit retrieval, optional model_call, and final_response events, and finalize the trace."""
        attempt_token_usage = (
            _attr_or_key(generation_attempt, "token_usage")
            if generation_attempt is not None
            and _attr_or_key(generation_attempt, "token_usage") is not None
            else token_usage
        )
        if self._is_offline_provider and attempt_token_usage is not None:
            raise ValueError(
                f"Offline provider {self._provider!r} must keep token_usage=None "
                "(no fabricated usage)."
            )

        # W44-RV04 (Option 1): Fail closed early if a generation failure or refusal is passed
        # without structured generation_attempt evidence (never downgrade to ABSTAINED).
        pre_result_status = str(_attr_or_key(result, "status", "ABSTENTION"))
        pre_result_reason = _attr_or_key(result, "reason")
        if retrieval_error_category is None and generation_attempt is None:
            if pre_result_status not in {"ANSWER", "ABSTENTION"}:
                raise ValueError(
                    f"Generation result status={pre_result_status!r} without structured "
                    "generation_attempt cannot be recorded as ABSTAINED without model_call; "
                    "pass structured generation_attempt evidence."
                )
            if (
                pre_result_status == "ABSTENTION"
                and isinstance(pre_result_reason, str)
                and pre_result_reason.strip().upper() in _NON_EVIDENCE_GENERATION_REASON_CODES
            ):
                raise ValueError(
                    f"Generation failure/refusal reason={pre_result_reason!r} requires structured "
                    "generation_attempt evidence and cannot be downgraded to evidence-based ABSTAINED."
                )

        # Validate structured generation_attempt before emitting events so invalid calls fail closed.
        parsed_attempt: dict[str, Any] | None = None
        if retrieval_error_category is None and generation_attempt is not None:
            att_exec = _attr_or_key(generation_attempt, "execution_status")
            if (
                not isinstance(att_exec, str)
                or att_exec not in _GENERATION_ATTEMPT_EXECUTION_STATUSES
            ):
                raise ValueError(
                    f"generation_attempt.execution_status must be one of "
                    f"{sorted(_GENERATION_ATTEMPT_EXECUTION_STATUSES)}, got {att_exec!r}"
                )
            raw_att_id = (
                _attr_or_key(generation_attempt, "model_call_id")
                or _attr_or_key(generation_attempt, "attempt_id")
                or model_call_id
            )
            if not isinstance(raw_att_id, str) or not raw_att_id.strip():
                raise ValueError(
                    "generation_attempt requires a non-empty model_call_id/attempt_id."
                )
            att_output = _attr_or_key(generation_attempt, "output_text")
            if att_output is not None and not isinstance(att_output, str):
                raise ValueError("generation_attempt.output_text must be a string or None.")
            att_fault = _attr_or_key(generation_attempt, "provider_fault_details")
            att_refusal = _attr_or_key(generation_attempt, "refusal_reason")
            att_latency = _attr_or_key(generation_attempt, "latency_ms")
            att_prompt = _attr_or_key(generation_attempt, "rendered_prompt_or_messages")
            att_emit_fr = _attr_or_key(generation_attempt, "emit_final_response", True)
            if not isinstance(att_emit_fr, bool):
                raise ValueError("generation_attempt.emit_final_response must be a bool.")

            if att_exec in {"PROVIDER_OR_SDK_ERROR", "TIMEOUT_OUTCOME_UNKNOWN"}:
                if not isinstance(att_fault, dict):
                    raise ValueError(
                        f"generation_attempt with execution_status={att_exec!r} requires "
                        "non-null dict provider_fault_details."
                    )
                if att_refusal is not None:
                    raise ValueError(
                        f"generation_attempt with execution_status={att_exec!r} must keep "
                        "refusal_reason=None (technical faults are distinct from safety refusals)."
                    )
            elif att_exec == "REFUSED":
                if not isinstance(att_refusal, str) or not att_refusal.strip():
                    raise ValueError(
                        "generation_attempt with execution_status='REFUSED' requires "
                        "a non-empty refusal_reason."
                    )
                if att_fault is not None:
                    raise ValueError(
                        "generation_attempt with execution_status='REFUSED' must keep "
                        "provider_fault_details=None (safety refusals are distinct from faults)."
                    )
            else:
                if att_fault is not None:
                    raise ValueError(
                        "generation_attempt with execution_status='COMPLETED' must keep "
                        "provider_fault_details=None."
                    )
                if att_refusal is not None:
                    raise ValueError(
                        "generation_attempt with execution_status='COMPLETED' must keep "
                        "refusal_reason=None."
                    )

            parsed_attempt = {
                "model_call_id": raw_att_id.strip(),
                "execution_status": att_exec,
                "output_text": att_output,
                "provider_fault_details": dict(att_fault) if isinstance(att_fault, dict) else None,
                "refusal_reason": att_refusal.strip() if isinstance(att_refusal, str) else None,
                "latency_ms": att_latency if att_latency is not None else model_latency_ms,
                "rendered_prompt_or_messages": att_prompt,
                "emit_final_response": att_emit_fr,
            }

        snapshot_id = self._source_snapshot_id
        if retrieved:
            first_snap = _attr_or_key(retrieved[0], "snapshot_ref")
            if isinstance(first_snap, str) and first_snap.strip():
                snapshot_id = first_snap.strip()

        use_bm25 = self._use_sqlite_fts5_bm25(retrieved)
        fault_engine = self._fault_provider_or_engine or (
            "sqlite_fts5" if use_bm25 else "pgvector_sql"
        )

        filter_provenance = RagRuntimeEmitter.build_filter_provenance(
            corpus_id=self._corpus_id,
            corpus_version=self._corpus_version,
            source_snapshot_id=snapshot_id,
            eligible_candidate_pool_size=max(self._eligible_candidate_pool_size, len(retrieved), 1),
            retrieval_config_ref=self._retrieval_config_ref,
        )
        score_semantics = (
            RagRuntimeEmitter.build_sqlite_fts5_bm25_score_semantics()
            if use_bm25
            else RagRuntimeEmitter.build_score_semantics(
                metric_type="COSINE_SIMILARITY",
                score_direction="HIGHER_IS_MORE_RELEVANT",
                score_availability="AVAILABLE",
            )
        )

        # 1. Technical retrieval fault branch (distinct from healthy zero-hit abstention)
        if retrieval_error_category is not None:
            is_timeout = retrieval_error_category == "TIMEOUT"
            exec_status = "RETRIEVAL_TIMEOUT" if is_timeout else "VECTOR_STORE_OR_SQL_ERROR"
            fault_details = RagRuntimeEmitter.build_retrieval_fault_details(
                fault_stage="INDEX_OR_SQL_DISPATCH",
                provider_or_engine=fault_engine,
                error_category="TIMEOUT" if is_timeout else "VECTOR_STORE_OR_SQL_ERROR",
                error_code=(
                    "ERR_RETRIEVAL_TIMEOUT" if is_timeout else "ERR_RETRIEVAL_BACKEND_FAILURE"
                ),
                retryable=is_timeout,
                outcome_certainty=(
                    "NO_RESULTS_RETURNED_TIMEOUT"
                    if is_timeout
                    else "NO_RESULTS_RETURNED_ENGINE_FAULT"
                ),
                sanitized_diagnostic_summary=f"Retrieval failed with category {retrieval_error_category}.",
            )
            sufficiency = RagRuntimeEmitter.build_evidence_sufficiency(
                sufficiency_status="UNAVAILABLE_DUE_TO_RETRIEVAL_FAULT",
                selected_chunk_ids=[],
                rejected_chunk_ids=[],
                sufficiency_rationale="Evidence sufficiency unavailable due to retrieval fault.",
                selector_id=self._selector_id,
                selector_version=self._selector_version,
            )
            self._emitter.record_retrieval(
                retrieval_id=retrieval_id,
                query_text=query_text,
                retriever_type=self._retriever_type,
                source_snapshot_id=snapshot_id,
                top_k_requested=self._top_k_requested,
                returned_count=0,
                execution_status=exec_status,
                retrieved_documents=[],
                score_semantics=score_semantics,
                filter_provenance=filter_provenance,
                evidence_sufficiency=sufficiency,
                retrieval_fault_details=fault_details,
                latency_ms=retrieval_latency_ms,
            )
            delivered_text = str(
                _attr_or_key(
                    result,
                    "text",
                    "Retrieval failed; an evidence-based answer could not be prepared.",
                )
            )
            self._emitter.record_final_response(
                generating_model_call_id=None,
                raw_model_candidate_text=None,
                response_mode="ERROR",
                delivered_response_text=delivered_text,
                is_abstention=False,
                abstention_details=None,
                visible_citations=[],
                claim_to_source_spans=[],
                status="ERROR",
                latency_ms=response_latency_ms,
            )
            self._ensure_offline_metadata_availability(model_call_executed=False)
            self._ctx.update_budget_telemetry(step_count=len(self._ctx.events))
            return self._ctx.finish(
                execution_status="TIMED_OUT" if is_timeout else "FAILED",
                last_rag_stage="ERROR",
            )

        # 2. Normal retrieval (populated or healthy zero-hit)
        selected_ids_raw = (
            list(_attr_or_key(selection, "selected_chunk_ids", ()) or ())
            if selection is not None
            else []
        )
        selected_id_set = set(selected_ids_raw)

        canonical_docs: list[dict[str, Any]] = []
        selected_chunk_ids: list[str] = []
        rejected_chunk_ids: list[str] = []
        docs_by_chunk_id: dict[str, dict[str, Any]] = {}
        prompt_order = 0

        if use_bm25:
            bm25_entries: list[tuple[float, bytes, str, str, Any]] = []
            for item in retrieved:
                doc_id = str(_attr_or_key(item, "document_id") or _attr_or_key(item, "doc_id"))
                chunk_id = str(_attr_or_key(item, "chunk_id"))
                raw_score_val = _attr_or_key(item, "score")
                if (
                    not isinstance(raw_score_val, (int, float))
                    or isinstance(raw_score_val, bool)
                    or not math.isfinite(float(raw_score_val))
                ):
                    raise ValueError(
                        f"SQLite FTS5 BM25 score must be a finite number, got {raw_score_val!r}"
                    )
                bm25_entries.append(
                    (float(raw_score_val), chunk_id.encode("utf-8"), doc_id, chunk_id, item)
                )
            # Deterministic SQLite ORDER BY score ASC, chunk_id COLLATE BINARY
            bm25_entries.sort(key=lambda entry: (entry[0], entry[1]))

            for rank, (_sort_score, _chunk_bytes, doc_id, chunk_id, item) in enumerate(
                bm25_entries, start=1
            ):
                source_id = str(_attr_or_key(item, "source_id") or doc_id)
                doc_version = str(
                    _attr_or_key(item, "source_version")
                    or _attr_or_key(item, "doc_version")
                    or "v1"
                )
                chunk_text = str(
                    _attr_or_key(item, "chunk_text") or _attr_or_key(item, "content_snippet") or ""
                )
                title = str(_attr_or_key(item, "title") or doc_id)
                domain = _attr_or_key(item, "domain")
                locator = _attr_or_key(item, "locator")
                raw_score_exact = _attr_or_key(item, "score")
                raw_score_kind = _attr_or_key(item, "score_kind")
                source_doc_sha256 = _attr_or_key(item, "source_document_sha256")

                included = chunk_id in selected_id_set
                if included:
                    prompt_order += 1
                    prefix = f"{prompt_order}. [Doc: {source_id} {doc_version}] "
                    selected_chunk_ids.append(chunk_id)
                    sel_reason = "SELECTED_SUPPORTING_EVIDENCE"
                else:
                    prefix = ""
                    rejected_chunk_ids.append(chunk_id)
                    sel_reason = "EXCLUDED_NOT_SELECTED"

                src_meta: dict[str, Any] = {"title": title}
                if domain is not None:
                    src_meta["domain"] = str(domain)
                if locator is not None:
                    src_meta["locator"] = str(locator)
                if raw_score_kind is not None:
                    src_meta["raw_score_kind"] = str(raw_score_kind)

                doc_dict = RagRuntimeEmitter.build_bm25_retrieved_document(
                    doc_id=doc_id,
                    chunk_id=chunk_id,
                    doc_version=doc_version,
                    source_id=source_id,
                    rank=rank,
                    score=raw_score_exact,
                    content_snippet=chunk_text,
                    included_in_prompt=included,
                    selection_or_exclusion_reason=sel_reason,
                    prompt_context_order=prompt_order if included else None,
                    canonical_chunk_slice=chunk_text if included else None,
                    formatting_prefix_applied=prefix,
                    source_metadata=src_meta,
                    source_document_sha256=source_doc_sha256,
                    application_type=self._ctx.application_type,
                    source_snapshot_id=snapshot_id,
                    corpus_id=self._corpus_id,
                    corpus_version=self._corpus_version,
                    policy_kb_version=self._ctx.versions.get("policy_kb_version"),
                )
                canonical_docs.append(doc_dict)
                docs_by_chunk_id[chunk_id] = doc_dict
        else:
            prepared_entries: list[tuple[float, str, str, Any]] = []
            for item in retrieved:
                doc_id = str(_attr_or_key(item, "document_id") or _attr_or_key(item, "doc_id"))
                chunk_id = str(_attr_or_key(item, "chunk_id"))
                raw_score = float(_attr_or_key(item, "score", 0.0))
                higher_is_better = bool(_attr_or_key(item, "higher_is_better", True))
                norm_score = _normalize_canonical_score(
                    raw_score, higher_is_better=higher_is_better
                )
                prepared_entries.append((norm_score, doc_id, chunk_id, item))

            prepared_entries.sort(key=lambda entry: (-entry[0], entry[1], entry[2]))

            for rank, (norm_score, doc_id, chunk_id, item) in enumerate(prepared_entries, start=1):
                source_id = str(_attr_or_key(item, "source_id") or doc_id)
                doc_version = str(
                    _attr_or_key(item, "source_version")
                    or _attr_or_key(item, "doc_version")
                    or "v1"
                )
                chunk_text = str(
                    _attr_or_key(item, "chunk_text") or _attr_or_key(item, "content_snippet") or ""
                )
                title = str(_attr_or_key(item, "title") or doc_id)
                domain = _attr_or_key(item, "domain")
                locator = _attr_or_key(item, "locator")
                raw_score = _attr_or_key(item, "score")
                raw_score_kind = _attr_or_key(item, "score_kind")
                source_doc_sha256 = _attr_or_key(item, "source_document_sha256")

                included = chunk_id in selected_id_set
                if included:
                    prompt_order += 1
                    prefix = f"{prompt_order}. [Doc: {source_id} {doc_version}] "
                    selected_chunk_ids.append(chunk_id)
                    sel_reason = "SELECTED_SUPPORTING_EVIDENCE"
                else:
                    prefix = ""
                    rejected_chunk_ids.append(chunk_id)
                    sel_reason = "EXCLUDED_NOT_SELECTED"

                src_meta = {"title": title}
                if domain is not None:
                    src_meta["domain"] = str(domain)
                if locator is not None:
                    src_meta["locator"] = str(locator)
                if raw_score_kind is not None:
                    src_meta["raw_score_kind"] = str(raw_score_kind)
                if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
                    src_meta["raw_retrieval_score"] = float(raw_score)

                doc_dict = RagRuntimeEmitter.build_retrieved_document(
                    doc_id=doc_id,
                    chunk_id=chunk_id,
                    doc_version=doc_version,
                    source_id=source_id,
                    rank=rank,
                    score=norm_score,
                    content_snippet=chunk_text,
                    included_in_prompt=included,
                    selection_or_exclusion_reason=sel_reason,
                    prompt_context_order=prompt_order if included else None,
                    canonical_chunk_slice=chunk_text if included else None,
                    formatting_prefix_applied=prefix,
                    source_metadata=src_meta,
                    source_document_sha256=source_doc_sha256,
                    application_type=self._ctx.application_type,
                    source_snapshot_id=snapshot_id,
                    corpus_id=self._corpus_id,
                    corpus_version=self._corpus_version,
                    policy_kb_version=self._ctx.versions.get("policy_kb_version"),
                )
                canonical_docs.append(doc_dict)
                docs_by_chunk_id[chunk_id] = doc_dict

        ret_exec_status = "COMPLETED" if canonical_docs else "COMPLETED_ZERO_HITS"
        result_status = str(_attr_or_key(result, "status", "ABSTENTION"))
        if result_status == "ANSWER" and selected_chunk_ids:
            suff_status = "SUFFICIENT_EVIDENCE"
            suff_rationale = "Selected evidence supports the generated grounded answer."
        elif not canonical_docs:
            suff_status = "INSUFFICIENT_NO_RESULTS"
            suff_rationale = "Zero eligible documents matched the query."
        else:
            suff_status = "INSUFFICIENT_EVIDENCE"
            suff_rationale = str(
                _attr_or_key(result, "reason")
                or (_attr_or_key(selection, "reason") if selection is not None else None)
                or "Retrieved documents did not substantiate an answer."
            )

        sufficiency = RagRuntimeEmitter.build_evidence_sufficiency(
            sufficiency_status=suff_status,
            selected_chunk_ids=selected_chunk_ids,
            rejected_chunk_ids=rejected_chunk_ids,
            sufficiency_rationale=suff_rationale,
            selector_id=self._selector_id,
            selector_version=self._selector_version,
            missing_or_unsupported_facets=(
                [str(_attr_or_key(result, "missing_information"))]
                if _attr_or_key(result, "missing_information")
                else []
            ),
        )
        self._emitter.record_retrieval(
            retrieval_id=retrieval_id,
            query_text=query_text,
            retriever_type=self._retriever_type,
            source_snapshot_id=snapshot_id,
            top_k_requested=self._top_k_requested,
            returned_count=len(canonical_docs),
            execution_status=ret_exec_status,
            retrieved_documents=canonical_docs,
            score_semantics=score_semantics,
            filter_provenance=filter_provenance,
            evidence_sufficiency=sufficiency,
            retrieval_fault_details=None,
            latency_ms=retrieval_latency_ms,
        )

        # 3. Optional generation model call (structured generation_attempt OR decoded candidate)
        delivered_text = str(_attr_or_key(result, "text", ""))
        used_model_call_id: str | None = None
        observed_candidate_output: str | None = None

        if parsed_attempt is not None:
            rendered_blocks = [
                str(docs_by_chunk_id[cid]["exact_selected_text"])
                for cid in selected_chunk_ids
                if cid in docs_by_chunk_id
            ]
            rendered_context = "\n".join(rendered_blocks)
            att_exec = parsed_attempt["execution_status"]
            if (
                att_exec == "COMPLETED"
                and parsed_attempt["output_text"] is None
                and candidate is not None
            ):
                claim_str = str(_attr_or_key(candidate, "claim", ""))
                marker_str = str(_attr_or_key(candidate, "citation_marker", ""))
                observed_candidate_output = f"{claim_str} {marker_str}".strip()
            else:
                # Never reconstruct output from delivered_response_text; preserve verbatim or None.
                observed_candidate_output = parsed_attempt["output_text"]

            prompt_payload = parsed_attempt["rendered_prompt_or_messages"]
            if prompt_payload is None:
                prompt_payload = [
                    {"role": "system", "content": "Answer strictly using the provided context."},
                    {
                        "role": "user",
                        "content": f"Context:\n{rendered_context}\nQuestion: {query_text}",
                    },
                ]
            selected_ctx_ref: dict[str, Any] | None = (
                {
                    "retrieval_id": retrieval_id,
                    "selected_chunk_ids": list(selected_chunk_ids),
                    "context_formatting_rule": "VERBATIM_CONCAT",
                    "rendered_context_block": rendered_context,
                }
                if selected_chunk_ids
                else None
            )
            self._emitter.record_model_call(
                model_call_id=parsed_attempt["model_call_id"],
                provider=self._provider,
                model_id=self._model_id,
                prompt_template_id=self._prompt_template_id,
                selected_context_ref=selected_ctx_ref,
                rendered_prompt_or_messages=prompt_payload,
                output_text=observed_candidate_output,
                token_usage=attempt_token_usage,
                returned_model_version=self._returned_model_version,
                effective_config_ref=self._effective_config_ref,
                generation_parameters=self._generation_parameters,
                execution_status=att_exec,
                refusal_reason=parsed_attempt["refusal_reason"],
                provider_fault_details=parsed_attempt["provider_fault_details"],
                latency_ms=parsed_attempt["latency_ms"],
            )
            used_model_call_id = parsed_attempt["model_call_id"]

            # 4a. Technical generation failure branch (never downgraded to ABSTAINED)
            if att_exec in {"PROVIDER_OR_SDK_ERROR", "TIMEOUT_OUTCOME_UNKNOWN"}:
                if parsed_attempt["emit_final_response"]:
                    self._emitter.record_final_response(
                        generating_model_call_id=used_model_call_id,
                        raw_model_candidate_text=observed_candidate_output,
                        response_mode="ERROR",
                        delivered_response_text=(
                            delivered_text
                            or "Generation failed; an evidence-based answer could not be prepared."
                        ),
                        is_abstention=False,
                        abstention_details=None,
                        visible_citations=[],
                        claim_to_source_spans=[],
                        status="ERROR",
                        latency_ms=response_latency_ms,
                    )
                self._ensure_offline_metadata_availability(model_call_executed=True)
                self._ctx.update_budget_telemetry(step_count=len(self._ctx.events))
                return self._ctx.finish(
                    execution_status=(
                        "TIMED_OUT" if att_exec == "TIMEOUT_OUTCOME_UNKNOWN" else "FAILED"
                    ),
                    last_rag_stage="ERROR",
                )

            # 4b. Explicit safety refusal branch (REFUSAL_OR_BLOCK_NOTICE / ABSTAINED)
            if att_exec == "REFUSED":
                raw_ref_code = _attr_or_key(result, "reason")
                if (
                    not isinstance(raw_ref_code, str)
                    or not raw_ref_code.strip()
                    or raw_ref_code.strip().upper()
                    in {"REFUSAL", "TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT"}
                ):
                    refusal_code = "MODEL_REFUSAL_SAFETY_POLICY"
                else:
                    refusal_code = raw_ref_code.strip()
                if parsed_attempt["emit_final_response"]:
                    self._emitter.record_final_response(
                        generating_model_call_id=used_model_call_id,
                        raw_model_candidate_text=observed_candidate_output,
                        response_mode="REFUSAL_OR_BLOCK_NOTICE",
                        delivered_response_text=(
                            delivered_text
                            or "This request cannot be fulfilled under safety policy."
                        ),
                        is_abstention=True,
                        abstention_details={
                            "abstention_reason_code": refusal_code,
                            "abstention_explanation": parsed_attempt["refusal_reason"],
                            "triggering_retrieval_id": retrieval_id,
                        },
                        visible_citations=[],
                        claim_to_source_spans=[],
                        status="OK",
                        latency_ms=response_latency_ms,
                    )
                self._ensure_offline_metadata_availability(model_call_executed=True)
                self._ctx.update_budget_telemetry(step_count=len(self._ctx.events))
                return self._ctx.finish(execution_status="ABSTAINED", last_rag_stage="ABSTENTION")
        elif candidate is not None and selected_chunk_ids:
            rendered_blocks = [
                str(docs_by_chunk_id[cid]["exact_selected_text"]) for cid in selected_chunk_ids
            ]
            rendered_context = "\n".join(rendered_blocks)
            claim_str = str(_attr_or_key(candidate, "claim", ""))
            marker_str = str(_attr_or_key(candidate, "citation_marker", ""))
            observed_candidate_output = f"{claim_str} {marker_str}".strip()
            self._emitter.record_model_call(
                model_call_id=model_call_id,
                provider=self._provider,
                model_id=self._model_id,
                prompt_template_id=self._prompt_template_id,
                selected_context_ref={
                    "retrieval_id": retrieval_id,
                    "selected_chunk_ids": list(selected_chunk_ids),
                    "context_formatting_rule": "VERBATIM_CONCAT",
                    "rendered_context_block": rendered_context,
                },
                rendered_prompt_or_messages=[
                    {"role": "system", "content": "Answer strictly using the provided context."},
                    {
                        "role": "user",
                        "content": f"Context:\n{rendered_context}\nQuestion: {query_text}",
                    },
                ],
                output_text=observed_candidate_output,
                token_usage=attempt_token_usage,
                returned_model_version=self._returned_model_version,
                effective_config_ref=self._effective_config_ref,
                generation_parameters=self._generation_parameters,
                execution_status="COMPLETED",
                latency_ms=model_latency_ms,
            )
            used_model_call_id = model_call_id

        # 4. Terminal final_response (ANSWER vs ABSTENTION)
        if result_status == "ANSWER":
            visible_citations: list[dict[str, Any]] = []
            claim_spans: list[dict[str, Any]] = []
            raw_citations = list(_attr_or_key(result, "citations", ()) or ())
            for idx, ref in enumerate(raw_citations, start=1):
                c_chunk_id = str(_attr_or_key(ref, "chunk_id"))
                matched = docs_by_chunk_id.get(c_chunk_id)
                if matched is None:
                    continue
                cit_id = f"cit_rag_{idx}"
                label = (
                    str(_attr_or_key(candidate, "citation_marker"))
                    if candidate is not None and _attr_or_key(candidate, "citation_marker")
                    else f"[{matched['source_id']}:{matched['doc_version']}]"
                )
                visible_citations.append(
                    RagRuntimeEmitter.build_visible_citation(
                        citation_id=cit_id,
                        visible_citation_label=label,
                        cited_doc_id=str(matched["doc_id"]),
                        cited_doc_version=str(matched["doc_version"]),
                        cited_chunk_id=c_chunk_id,
                        cited_source_id=str(matched["source_id"]),
                        cited_content_hash=str(matched["content_hash"]),
                        cited_snapshot_id=snapshot_id,
                        present_in_selected_context=bool(matched["included_in_prompt"]),
                    )
                )
                claim_text = (
                    str(_attr_or_key(candidate, "claim"))
                    if candidate is not None and _attr_or_key(candidate, "claim")
                    else delivered_text
                )
                quote = str(_attr_or_key(ref, "quote", ""))
                start = _attr_or_key(ref, "start")
                end = _attr_or_key(ref, "end")
                span_dict = (
                    {"start": int(start), "end": int(end)}
                    if is_strict_int(start) and is_strict_int(end)
                    else None
                )
                if claim_text and claim_text in delivered_text and quote:
                    claim_spans.append(
                        RagRuntimeEmitter.build_claim_to_source_span(
                            claim_id=f"claim_rag_{idx}",
                            claim_text=claim_text,
                            delivered_response_text=delivered_text,
                            retrieval_id=retrieval_id,
                            doc_id=str(matched["doc_id"]),
                            doc_version=str(matched["doc_version"]),
                            chunk_id=c_chunk_id,
                            source_quote=quote,
                            source_char_span=span_dict,
                            in_supplied_prompt_context=bool(matched["included_in_prompt"]),
                            citation_id=cit_id,
                        )
                    )

            self._emitter.record_final_response(
                generating_model_call_id=used_model_call_id,
                raw_model_candidate_text=observed_candidate_output,
                response_mode="ANSWER",
                delivered_response_text=delivered_text,
                is_abstention=False,
                abstention_details=None,
                visible_citations=visible_citations,
                claim_to_source_spans=claim_spans,
                status="OK",
                latency_ms=response_latency_ms,
            )
            self._ensure_offline_metadata_availability(
                model_call_executed=used_model_call_id is not None
            )
            self._ctx.update_budget_telemetry(step_count=len(self._ctx.events))
            return self._ctx.finish(execution_status="COMPLETED", last_rag_stage="FINAL_RESPONSE")

        # Abstention path (insufficient evidence, zero hits, or invalid citation binding)
        reason_code = str(
            _attr_or_key(result, "reason")
            or ("NO_RELEVANT_EVIDENCE" if not canonical_docs else "INCOMPLETE_SUPPORT")
        )
        missing_info = _attr_or_key(result, "missing_information")
        abs_details: dict[str, Any] = {
            "abstention_reason_code": reason_code,
            "triggering_retrieval_id": retrieval_id,
        }
        if missing_info is not None:
            abs_details["missing_information"] = str(missing_info)

        raw_cand_text: str | None = None
        mod_status = "UNCHANGED"
        mod_reason: str | None = None
        if used_model_call_id is not None and observed_candidate_output is not None:
            raw_cand_text = observed_candidate_output
            mod_status = "REPLACED_WITH_ABSTENTION"
            mod_reason = reason_code

        self._emitter.record_final_response(
            generating_model_call_id=used_model_call_id,
            response_mode="ABSTENTION",
            delivered_response_text=delivered_text,
            raw_model_candidate_text=raw_cand_text,
            is_abstention=True,
            abstention_details=abs_details,
            visible_citations=[],
            claim_to_source_spans=[],
            runtime_modification_status=mod_status,
            runtime_correction_or_suppression_reason=mod_reason,
            status="OK",
            latency_ms=response_latency_ms,
        )
        self._ensure_offline_metadata_availability(
            model_call_executed=used_model_call_id is not None
        )
        self._ctx.update_budget_telemetry(step_count=len(self._ctx.events))
        return self._ctx.finish(execution_status="ABSTAINED", last_rag_stage="ABSTENTION")
