"""Runnable S2-02 Enterprise RAG SDK integration example (offline/HTTP-capable)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from trustops_sdk import RagRuntimeEmitter, SdkConfig, TrustOpsClient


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
            "application_version": "rag_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "retriever_version": "hybrid_v1",
            "corpus_version": "corp_v1",
            "index_version": "idx_v1",
            "embedding_model_version": "gemini-embedding-001",
            "prompt_version": "rag_prompt_v1",
        },
    )
    client = TrustOpsClient(config, transport=transport)
    try:
        query = (
            "What is the Mars office travel policy?"
            if zero_hits
            else "Where should employees submit laptop requests?"
        )
        with client.start_trace(
            request={
                "request_id": "req_rag_example_1",
                "request_revision": "rev_1",
                "user_query": query,
            },
            execution_budget_telemetry={"step_count": 2 if zero_hits else 3},
        ) as ctx:
            rag = RagRuntimeEmitter(ctx)
            if zero_hits:
                rag.record_retrieval(
                    retrieval_id="ret_rag_zero_1",
                    query_text=query,
                    effective_query="mars office travel policy",
                    top_k_requested=5,
                    returned_count=0,
                    execution_status="COMPLETED_ZERO_HITS",
                    retrieved_documents=[],
                    score_semantics={
                        "metric_type": "COSINE_SIMILARITY",
                        "score_direction": "HIGHER_IS_MORE_RELEVANT",
                    },
                    filter_provenance={"effective_trusted_filters": {"doc_status": "ACTIVE"}},
                    evidence_sufficiency={"sufficiency_status": "INSUFFICIENT_EVIDENCE"},
                )
                rag.record_final_response(
                    response_mode="ABSTENTION",
                    delivered_response_text="No eligible policy documents support this query.",
                    is_abstention=True,
                    abstention_details={"reason_code": "NO_ELIGIBLE_EVIDENCE"},
                )
                envelope = ctx.finish(execution_status="ABSTAINED")
            else:
                rag.record_retrieval(
                    retrieval_id="ret_rag_ok_1",
                    query_text=query,
                    effective_query="employee laptop request submission channel",
                    top_k_requested=5,
                    returned_count=1,
                    execution_status="COMPLETED",
                    retrieved_documents=[
                        {
                            "doc_id": "DOC-IT-01",
                            "chunk_id": "CH-IT-01",
                            "doc_version": "v1",
                            "rank": 1,
                            "score": 0.92,
                            "included_in_prompt": True,
                            "exact_selected_text": (
                                "Employees submit laptop requests through the IT service desk."
                            ),
                            "source_metadata": {"title": "IT Request Guide"},
                        }
                    ],
                    score_semantics={
                        "metric_type": "COSINE_SIMILARITY",
                        "score_direction": "HIGHER_IS_MORE_RELEVANT",
                    },
                    filter_provenance={"effective_trusted_filters": {"doc_status": "ACTIVE"}},
                    evidence_sufficiency={"sufficiency_status": "SUFFICIENT_EVIDENCE"},
                )
                rag.record_model_call(
                    model_call_id="mc_rag_1",
                    provider="gemini",
                    model_id="gemini-3.8-flash",
                    prompt_template_id="rag_prompt_v1",
                    selected_context_ref={
                        "retrieval_id": "ret_rag_ok_1",
                        "selected_chunk_ids": ["CH-IT-01"],
                    },
                    output_text="Submit laptop requests through the IT service desk. [1]",
                )
                rag.record_final_response(
                    generating_model_call_id="mc_rag_1",
                    response_mode="ANSWER",
                    delivered_response_text=(
                        "Submit laptop requests through the IT service desk. [1]"
                    ),
                    visible_citations=[
                        {
                            "visible_citation_label": "[1]",
                            "cited_doc_id": "DOC-IT-01",
                            "cited_chunk_id": "CH-IT-01",
                            "present_in_selected_context": True,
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
