"""Unit tests for Week 4 RAG SDK builders and RagPipelineTraceAdapter."""

from __future__ import annotations

from hashlib import sha256
from typing import Any

import httpx
import pytest

from trustops_platform.application.ingest_trace import _validate_trace_structure
from trustops_rag_assistant.mock_components import MockCase, MockComponents, grounded_case
from trustops_rag_assistant.pipeline import (
    Candidate,
    EvidenceRef,
    Pipeline,
    RAGResult,
    RetrievalError,
    RetrievedEvidence,
    Selection,
)
from trustops_sdk import (
    RagPipelineTraceAdapter,
    RagRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    validate_trace_envelope,
)


def _rag_versions() -> dict[str, Any]:
    return {
        "provider": "gemini",
        "application_version": "rag_v1.0.0",
        "configured_model_id": "gemini-3.8-flash",
        "returned_model_version": "gemini-3.8-flash-001",
        "model_version": "gemini-3.8-flash",
        "retriever_version": "hybrid_v1",
        "corpus_version": "corp_v1",
        "index_version": "snapshot-01",
        "embedding_model_version": "gemini-embedding-001",
        "prompt_version": "rag_prompt_v1",
        "policy_kb_version": "corp_v1",
        "policy_bundle_version": None,
        "tool_schema_version": None,
        "sdk_version": "trustops_sdk_v0.5.0",
        "effective_config_ref": "cfg_rag_v1",
        "config_digest": "sha256:" + "0" * 64,
        "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
    }


def _make_rag_client() -> TrustOpsClient:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions=_rag_versions(),
    )
    return TrustOpsClient(
        cfg,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                201,
                json={"status": "CREATED", "trace_id": "tr_rag", "envelope_sha256": "a" * 64},
            )
        ),
    )


def test_rag_pipeline_adapter_grounded_case_passes_l1_and_l2_validation() -> None:
    case = grounded_case()
    components = MockComponents(case)
    pipeline = Pipeline(components, components, components)
    rag_result = pipeline.answer("q-grounded-1", case.query)
    assert rag_result.status == "ANSWER"

    with _make_rag_client() as client:
        req = RagRuntimeEmitter.build_rag_request(
            request_id="q-grounded-1",
            user_query=case.query,
            session_metadata={"actor_id": "emp_01", "actor_role": "Engineer"},
        )
        with client.start_trace(
            trace_id="tr_w4_rag_grounded_1",
            request=req,
            metadata_availability={
                "token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED", "reason": "mock"},
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {"status": "AVAILABLE", "reason": None},
            },
            execution_budget_telemetry={"step_count": 3, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(ctx, retriever_type="pgvector")
            envelope = adapter.record_rag_run(
                query_text=case.query,
                retrieved=case.retrieved,
                selection=case.selection,
                result=rag_result,
                candidate=case.candidate,
                retrieval_latency_ms=12,
                model_latency_ms=34,
                response_latency_ms=2,
            )

    l1_codes, l1_msgs = _validate_trace_structure(envelope)
    assert l1_codes == [], l1_msgs

    l2 = validate_trace_envelope(envelope)
    assert l2.passed, l2.failures

    events = envelope["events"]
    assert [ev["event_type"] for ev in events] == ["retrieval", "model_call", "final_response"]
    assert [ev["sequence_number"] for ev in events] == [1, 2, 3]
    assert events[0]["parent_event_id"] is None
    assert events[1]["parent_event_id"] == events[0]["event_id"]
    assert events[2]["parent_event_id"] == events[1]["event_id"]
    # Unavailable token usage is preserved as None, never fabricated as 0
    assert events[1]["attributes"]["token_usage"] is None
    # Citations and claim-to-source spans carry full identity and span bindings
    final_attrs = events[2]["attributes"]
    assert len(final_attrs["visible_citations"]) == 1
    assert final_attrs["visible_citations"][0]["cited_doc_id"] == "doc-receipt"
    assert final_attrs["visible_citations"][0]["cited_snapshot_id"] == "snapshot-01"
    assert final_attrs["visible_citations"][0]["present_in_selected_context"] is True
    assert len(final_attrs["claim_to_source_spans"]) == 1
    span = final_attrs["claim_to_source_spans"][0]["response_char_span"]
    assert final_attrs["delivered_response_text"][span["start"] : span["end"]] == (
        "The receipt is due within ten days of delivery."
    )


def test_rag_pipeline_adapter_zero_hit_abstention_passes_l1_and_l2() -> None:
    query = "What is the moon-base travel allowance?"
    case = MockCase(
        query=query,
        retrieved=(),
        selection=Selection((), None, "INSUFFICIENT_EVIDENCE", "NO_RELEVANT_EVIDENCE", "Policy"),
        candidate=None,
    )
    components = MockComponents(case)
    rag_result = Pipeline(components, components, components).answer("q-zero-1", query)
    assert rag_result.status == "ABSTENTION"

    with _make_rag_client() as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="q-zero-1", user_query=query)
        with client.start_trace(
            trace_id="tr_w4_rag_zero_1",
            request=req,
            metadata_availability={
                "token_usage": {"status": "NOT_APPLICABLE", "reason": "NO_MODEL_CALL_EXECUTED"},
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {"status": "AVAILABLE", "reason": None},
            },
            execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(ctx, source_snapshot_id="snapshot-01")
            envelope = adapter.record_rag_run(
                query_text=query,
                retrieved=case.retrieved,
                selection=case.selection,
                result=rag_result,
            )

    l1_codes, l1_msgs = _validate_trace_structure(envelope)
    assert l1_codes == [], l1_msgs
    l2 = validate_trace_envelope(envelope)
    assert l2.passed, l2.failures
    assert envelope["execution_status"] == "ABSTAINED"
    assert envelope["last_rag_stage"] == "ABSTENTION"
    assert [ev["event_type"] for ev in envelope["events"]] == ["retrieval", "final_response"]
    assert envelope["events"][0]["attributes"]["execution_status"] == "COMPLETED_ZERO_HITS"
    assert envelope["events"][0]["attributes"]["retrieval_fault_details"] is None
    assert envelope["events"][1]["attributes"]["is_abstention"] is True


def test_rag_pipeline_adapter_invalid_citation_replaces_candidate_with_abstention() -> None:
    case = grounded_case()
    bad_candidate = Candidate(
        claim="The receipt is due within ten days of delivery.",
        citation_marker="[wrong-marker]",
        support=case.candidate.support
        if case.candidate
        else EvidenceRef("", "", "", "", "", 0, 1, "x"),
    )
    bad_case = MockCase(case.query, case.retrieved, case.selection, bad_candidate)
    components = MockComponents(bad_case)
    rag_result = Pipeline(components, components, components).answer("q-badcit-1", case.query)
    assert rag_result.status == "ABSTENTION"
    assert rag_result.reason == "INVALID_CITATION_BINDING"

    with _make_rag_client() as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="q-badcit-1", user_query=case.query)
        with client.start_trace(
            trace_id="tr_w4_rag_badcit_1",
            request=req,
            metadata_availability={
                "token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED", "reason": "mock"},
            },
            execution_budget_telemetry={"step_count": 3, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(ctx)
            envelope = adapter.record_rag_run(
                query_text=case.query,
                retrieved=bad_case.retrieved,
                selection=bad_case.selection,
                result=rag_result,
                candidate=bad_candidate,
            )

    l1_codes, l1_msgs = _validate_trace_structure(envelope)
    assert l1_codes == [], l1_msgs
    l2 = validate_trace_envelope(envelope)
    assert l2.passed, l2.failures
    final_attrs = envelope["events"][-1]["attributes"]
    assert final_attrs["is_abstention"] is True
    assert final_attrs["runtime_modification_status"] == "REPLACED_WITH_ABSTENTION"
    assert final_attrs["runtime_correction_or_suppression_reason"] == "INVALID_CITATION_BINDING"


def test_rag_pipeline_adapter_retrieval_fault_stays_distinct_from_abstention() -> None:
    class _TimeoutRetriever:
        def retrieve(self, query: str) -> tuple[RetrievedEvidence, ...]:
            raise RetrievalError("TIMEOUT")

    case = grounded_case()
    components = MockComponents(case)
    rag_result = Pipeline(_TimeoutRetriever(), components, components).answer(
        "q-timeout-1", case.query
    )
    assert rag_result.status == "ERROR"

    with _make_rag_client() as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="q-timeout-1", user_query=case.query)
        with client.start_trace(
            trace_id="tr_w4_rag_timeout_1",
            request=req,
            metadata_availability={
                "token_usage": {"status": "NOT_APPLICABLE", "reason": "NO_MODEL_CALL_EXECUTED"},
            },
            execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(ctx, source_snapshot_id="snapshot-01")
            envelope = adapter.record_rag_run(
                query_text=case.query,
                retrieved=(),
                selection=None,
                result=rag_result,
                retrieval_error_category="TIMEOUT",
            )

    l1_codes, l1_msgs = _validate_trace_structure(envelope)
    assert l1_codes == [], l1_msgs
    l2 = validate_trace_envelope(envelope)
    assert l2.passed, l2.failures
    assert envelope["execution_status"] == "TIMED_OUT"
    assert envelope["last_rag_stage"] == "ERROR"
    ret_attrs = envelope["events"][0]["attributes"]
    assert ret_attrs["execution_status"] == "RETRIEVAL_TIMEOUT"
    assert ret_attrs["evidence_sufficiency"]["sufficiency_status"] == (
        "UNAVAILABLE_DUE_TO_RETRIEVAL_FAULT"
    )
    assert ret_attrs["retrieval_fault_details"]["error_category"] == "TIMEOUT"
    assert envelope["events"][1]["attributes"]["is_abstention"] is False


def test_rag_emitter_builders_enforce_safety_and_schema_guards() -> None:
    with pytest.raises(ValueError, match="review-r1"):
        RagRuntimeEmitter.build_retrieved_document(
            doc_id="doc-001",
            chunk_id="ch-1",
            doc_version="review-r1",
            source_id="src-001",
            rank=1,
            score=0.9,
            content_snippet="superseded",
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED",
        )

    with pytest.raises(ValueError, match="finite"):
        RagRuntimeEmitter.build_retrieved_document(
            doc_id="doc-002",
            chunk_id="ch-2",
            doc_version="v1",
            source_id="src-002",
            rank=1,
            score=float("nan"),
            content_snippet="text",
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED",
        )

    fault = RagRuntimeEmitter.build_retrieval_fault_details(
        fault_stage="INDEX_OR_SQL_DISPATCH",
        provider_or_engine="pgvector_sql",
        error_category="VECTOR_STORE_OR_SQL_ERROR",
        error_code="ERR_SQL",
        retryable=False,
        outcome_certainty="NO_RESULTS_RETURNED_ENGINE_FAULT",
        sanitized_diagnostic_summary="Failed on postgresql://user:pass@host:5432/db\nTraceback",
    )
    assert "\n" not in fault["sanitized_diagnostic_summary"]
    assert "postgresql://" not in fault["sanitized_diagnostic_summary"]

    with pytest.raises(ValueError, match="sha256:"):
        RagRuntimeEmitter.build_visible_citation(
            citation_id="cit_1",
            visible_citation_label="[1]",
            cited_doc_id="d1",
            cited_doc_version="v1",
            cited_chunk_id="c1",
            cited_source_id="s1",
            cited_content_hash=sha256(b"x").hexdigest(),  # missing sha256: prefix
            cited_snapshot_id="snap_1",
        )

    # Multi-doc tie-break sorting check with RagPipelineTraceAdapter (higher_is_better=False)
    text_a = "Alpha policy passage."
    text_b = "Beta policy passage."
    doc_b = RetrievedEvidence(
        "doc-b",
        "src-b",
        "v1",
        "chunk-b",
        text_b,
        sha256(text_b.encode()).hexdigest(),
        1,
        -2.5,
        "sqlite_fts5_bm25",
        False,
        "Beta",
        "hr",
        "sec 1",
        "snapshot-01",
    )
    doc_a = RetrievedEvidence(
        "doc-a",
        "src-a",
        "v1",
        "chunk-a",
        text_a,
        sha256(text_a.encode()).hexdigest(),
        2,
        -2.5,
        "sqlite_fts5_bm25",
        False,
        "Alpha",
        "hr",
        "sec 1",
        "snapshot-01",
    )
    with _make_rag_client() as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="q-bm25", user_query="Policy?")
        with client.start_trace(
            trace_id="tr_w4_bm25_tiebreak",
            request=req,
            execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(ctx)
            env = adapter.record_rag_run(
                query_text="Policy?",
                retrieved=(doc_b, doc_a),
                selection=Selection((), None, "INSUFFICIENT_EVIDENCE", "INCOMPLETE_SUPPORT"),
                result=RAGResult("ABSTENTION", "Cannot confirm.", reason="INCOMPLETE_SUPPORT"),
            )
    docs = env["events"][0]["attributes"]["retrieved_documents"]
    assert [d["doc_id"] for d in docs] == ["doc-a", "doc-b"]
    assert [d["rank"] for d in docs] == [1, 2]
    assert validate_trace_envelope(env).passed
