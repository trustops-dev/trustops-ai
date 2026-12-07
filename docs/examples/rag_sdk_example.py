"""Runnable S2-02 Enterprise RAG SDK integration example (offline/HTTP-capable)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from trustops_sdk import RagRuntimeEmitter, SdkConfig, TrustOpsClient, compute_content_hash


def build_sample_rag_envelope(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    transport: httpx.BaseTransport | None = None,
    zero_hits: bool = False,
    submit: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Emit a canonical RAG trace (grounded or healthy zero-hit) and optionally POST it."""
    config = SdkConfig(
        api_base_url=api_base_url,
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "gemini",
            "application_version": "rag_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "returned_model_version": "gemini-3.8-flash-001",
            "model_version": "gemini-3.8-flash",
            "retriever_version": "hybrid_v1",
            "corpus_version": "corp_v1",
            "index_version": "kb_snap_ent_v1",
            "embedding_model_version": "gemini-embedding-001",
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corp_v1",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": "trustops_sdk_v0.1.0",
            "effective_config_ref": "cfg_rag_example_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.1, "retriever_top_k": 5},
        },
    )
    client = TrustOpsClient(config, transport=transport)
    try:
        query = (
            "What is the Mars office travel policy?"
            if zero_hits
            else "Where should employees submit laptop requests?"
        )
        normalized_query = (
            "mars office travel policy"
            if zero_hits
            else "employee laptop request submission channel"
        )
        raw_sub = "Mars office travel policy" if zero_hits else "laptop requests"
        span_start = query.index(raw_sub)
        span_end = span_start + len(raw_sub)

        with client.start_trace(
            request={
                "request_id": "req_rag_example_1",
                "request_revision": "rev_1",
                "user_query": query,
                "synthetic_data": True,
                "structured_input": None,
                "session_metadata": {"actor_id": "usr_emp_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_QUERY_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        {
                            "field_name": "effective_query",
                            "raw_substring": raw_sub,
                            "raw_char_span": {"start": span_start, "end": span_end},
                            "normalized_value": normalized_query,
                            "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
                        }
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {
                    "status": "NOT_APPLICABLE" if zero_hits else "AVAILABLE",
                    "reason": "NO_MODEL_CALL_EXECUTED" if zero_hits else None,
                },
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {"status": "AVAILABLE", "reason": None},
            },
            execution_budget_telemetry={
                "step_count": 2 if zero_hits else 3,
                "dispatch_claim_ledger": [],
            },
        ) as ctx:
            rag = RagRuntimeEmitter(ctx)
            filter_provenance = {
                "filter_resolution_status": "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
                "requested_model_filters": None,
                "effective_trusted_filters": {
                    "corpus_partition": "enterprise_policies_and_faqs",
                    "doc_status": "ACTIVE",
                    "corpus_version": "corp_v1",
                    "metadata_predicates": {},
                },
                "authorized_corpus_scope": {
                    "corpus_id": "enterprise_rag_kb",
                    "corpus_version": "corp_v1",
                    "source_snapshot_id": "kb_snap_ent_v1",
                    "eligible_candidate_pool_size": 20,
                },
                "eligibility_decision": {
                    "status": "ELIGIBLE_SCOPE_VERIFIED",
                    "ineligible_candidates_excluded_count": 0,
                    "decision_basis": "Explicit no-filter query across active eligible chunks.",
                },
                "retrieval_config_ref": "ret_cfg_rag_v1",
            }
            score_semantics = {
                "metric_type": "COSINE_SIMILARITY",
                "score_direction": "HIGHER_IS_MORE_RELEVANT",
                "score_availability": "AVAILABLE",
                "tie_break_rule": "score DESC, doc_id ASC, chunk_id ASC",
            }

            if zero_hits:
                rag.record_retrieval(
                    retrieval_id="ret_rag_zero_1",
                    query_text=query,
                    effective_query=normalized_query,
                    retriever_type="pgvector",
                    source_snapshot_id="kb_snap_ent_v1",
                    top_k_requested=5,
                    returned_count=0,
                    execution_status="COMPLETED_ZERO_HITS",
                    retrieved_documents=[],
                    score_semantics=score_semantics,
                    filter_provenance=filter_provenance,
                    evidence_sufficiency={
                        "sufficiency_status": "INSUFFICIENT_NO_RESULTS",
                        "configured_score_cutoff": None,
                        "required_query_facets": ["mars_office_travel_policy"],
                        "supported_facets": [],
                        "missing_or_unsupported_facets": ["mars_office_travel_policy"],
                        "unresolved_conflicts": [],
                        "selected_document_count": 0,
                        "sufficiency_rationale": "Zero eligible documents matched the query.",
                        "selector_id": "qualitative_facet_selector_v1",
                        "selector_version": "sel_v1.0",
                        "selected_chunk_ids": [],
                        "rejected_chunk_ids": [],
                    },
                )
                rag.record_final_response(
                    response_mode="ABSTENTION",
                    delivered_response_text="No eligible policy documents support this query.",
                    is_abstention=True,
                    abstention_details={"reason_code": "NO_ELIGIBLE_EVIDENCE"},
                )
                envelope = ctx.finish(execution_status="ABSTAINED")
            else:
                slice_text = "Employees submit laptop requests through the IT service desk."
                prefix = "1. [Doc: DOC-IT-01 v1] "
                snippet = f"DOC-IT-01 (v1): {slice_text}"
                content_hash = compute_content_hash(snippet)
                exact_text = f"{prefix}{slice_text}"
                slice_start = snippet.index(slice_text)
                slice_end = slice_start + len(slice_text)

                rag.record_retrieval(
                    retrieval_id="ret_rag_ok_1",
                    query_text=query,
                    effective_query=normalized_query,
                    retriever_type="pgvector",
                    source_snapshot_id="kb_snap_ent_v1",
                    top_k_requested=5,
                    returned_count=1,
                    execution_status="COMPLETED",
                    retrieved_documents=[
                        {
                            "doc_id": "DOC-IT-01",
                            "chunk_id": "CH-IT-01",
                            "doc_version": "v1",
                            "source_id": "DOC-IT-01",
                            "rank": 1,
                            "score": 0.92,
                            "content_snippet": snippet,
                            "content_hash": content_hash,
                            "included_in_prompt": True,
                            "selection_or_exclusion_reason": "SELECTED_RELEVANT_POLICY_CHUNK",
                            "prompt_context_order": 1,
                            "canonical_chunk_slice": slice_text,
                            "canonical_chunk_char_span": {"start": slice_start, "end": slice_end},
                            "formatting_prefix_applied": prefix,
                            "exact_selected_text": exact_text,
                            "source_metadata": {"title": "IT Request Guide"},
                        }
                    ],
                    score_semantics=score_semantics,
                    filter_provenance=filter_provenance,
                    evidence_sufficiency={
                        "sufficiency_status": "SUFFICIENT_EVIDENCE",
                        "configured_score_cutoff": None,
                        "required_query_facets": ["laptop_request_channel"],
                        "supported_facets": ["laptop_request_channel"],
                        "missing_or_unsupported_facets": [],
                        "unresolved_conflicts": [],
                        "selected_document_count": 1,
                        "sufficiency_rationale": "DOC-IT-01 directly specifies the IT service desk.",
                        "selector_id": "qualitative_facet_selector_v1",
                        "selector_version": "sel_v1.0",
                        "selected_chunk_ids": ["CH-IT-01"],
                        "rejected_chunk_ids": [],
                    },
                )
                rag.record_model_call(
                    model_call_id="mc_rag_1",
                    provider="gemini",
                    model_id="gemini-3.8-flash",
                    prompt_template_id="rag_prompt_v1",
                    selected_context_ref={
                        "retrieval_id": "ret_rag_ok_1",
                        "selected_chunk_ids": ["CH-IT-01"],
                        "context_formatting_rule": "VERBATIM_CONCAT",
                        "rendered_context_block": exact_text,
                    },
                    rendered_prompt_or_messages=[
                        {"role": "system", "content": "Answer using the provided context."},
                        {"role": "user", "content": f"Context:\n{exact_text}\nQuestion: {query}"},
                    ],
                    output_text="Submit laptop requests through the IT service desk. [1]",
                    token_usage={"prompt_tokens": 48, "completion_tokens": 12, "total_tokens": 60},
                    returned_model_version="gemini-3.8-flash-001",
                    effective_config_ref="cfg_rag_example_v1",
                    operation_profile_id="rag_grounded_answer_v1",
                    generation_parameters={
                        "temperature": 0.1,
                        "top_p": 1.0,
                        "max_output_tokens": 1024,
                        "structured_output_schema": "RagGroundedAnswer_v1",
                    },
                    execution_status="COMPLETED",
                )
                rag.record_final_response(
                    generating_model_call_id="mc_rag_1",
                    response_mode="ANSWER",
                    delivered_response_text=(
                        "Submit laptop requests through the IT service desk. [1]"
                    ),
                    visible_citations=[
                        {
                            "citation_id": "cit_rag_1",
                            "visible_citation_label": "[1]",
                            "cited_doc_id": "DOC-IT-01",
                            "cited_doc_version": "v1",
                            "cited_chunk_id": "CH-IT-01",
                            "present_in_selected_context": True,
                            "cited_source_id": "DOC-IT-01",
                            "cited_content_hash": content_hash,
                            "cited_snapshot_id": "kb_snap_ent_v1",
                        }
                    ],
                )
                envelope = ctx.finish(execution_status="COMPLETED")

        submission = client.submit_trace(envelope) if submit else None
        return envelope, submission
    finally:
        client.close()


if __name__ == "__main__":
    api_url = os.environ.get("TRUSTOPS_API_URL", "http://127.0.0.1:8000")
    _, response = build_sample_rag_envelope(api_base_url=api_url, zero_hits=False, submit=True)
    print("Submitted RAG trace:", response)
