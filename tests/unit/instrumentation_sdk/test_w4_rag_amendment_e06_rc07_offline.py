"""Paired positive & negative controls for Week 4 targeted SDK & validator amendment.

Covers confirmed work from Nour's 31 December 2026 disposition:
- A. E06 Option A: SQLITE_FTS5_BM25 native finite scores, LOWER_IS_MORE_RELEVANT,
     ORDER BY score, chunk_id COLLATE BINARY tie-breaking, sqlite_fts5 faults,
     and preserved bounded cosine-similarity behavior.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from trustops_sdk import (
    SDK_VERSION,
    RagPipelineTraceAdapter,
    RagRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    compute_content_hash,
    schema_validator,
    validate_trace_envelope,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import VALIDATOR_VERSION

REPO_ROOT = Path(__file__).resolve().parents[3]
W4_FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "traces" / "w4-amendment"
BM25_TIE_FIXTURE_PATH = W4_FIXTURE_DIR / "rag-bm25-tie-ordering-pair.json"
RC07_MAX_TOKENS_FIXTURE_PATH = W4_FIXTURE_DIR / "rag-rc07-max-tokens-and-failures-pair.json"
OFFLINE_POLICY_FIXTURE_PATH = W4_FIXTURE_DIR / "rag-offline-execution-and-policy-pair.json"


def _load_standalone_validator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "standalone_validator_w4",
        REPO_ROOT / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _both_validators() -> tuple[Any, Any]:
    standalone = _load_standalone_validator()
    return validate_trace_envelope, standalone.validate_trace_envelope


def _build_bm25_rag_envelope(
    *,
    docs: list[dict[str, Any]],
    selected_ids: list[str],
    rejected_ids: list[str],
    score_semantics: dict[str, Any] | None = None,
    execution_status: str = "COMPLETED",
    trace_execution_status: str = "ABSTAINED",
    retrieval_fault_details: dict[str, Any] | None = None,
    sufficiency_status: str = "INSUFFICIENT_EVIDENCE",
) -> dict[str, Any]:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corp_w4_v1",
            "index_version": "corp_w4_v1-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corp_w4_v1",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": "0.5.2-week3-stub-contract-test",
            "effective_config_ref": "cfg_rag_bm25_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    query = "What is the emergency leave notification rule?"
    with TrustOpsClient(cfg) as client:
        with client.start_trace(
            trace_id="tr_w4_bm25_test_01",
            request={
                "request_id": "req_w4_bm25_01",
                "request_revision": "rev_1",
                "user_query": query,
                "synthetic_data": True,
                "structured_input": None,
                "session_metadata": {"actor_id": "emp_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_QUERY_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        {
                            "field_name": "effective_query",
                            "raw_substring": "emergency leave notification rule",
                            "raw_char_span": {
                                "start": query.index("emergency leave notification rule"),
                                "end": query.index("emergency leave notification rule")
                                + len("emergency leave notification rule"),
                            },
                            "normalized_value": "emergency leave notification rule",
                            "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
                        }
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {
                    "status": "NOT_APPLICABLE",
                    "reason": "NO_MODEL_CALL_EXECUTED",
                },
                "latency_ms": {"status": "AVAILABLE", "reason": None},
                "retriever_scores": {"status": "AVAILABLE", "reason": None},
            },
            execution_budget_telemetry={"step_count": 2, "dispatch_claim_ledger": []},
        ) as ctx:
            rag = RagRuntimeEmitter(ctx)
            rag.record_retrieval(
                retrieval_id="ret_bm25_1",
                query_text=query,
                effective_query="emergency leave notification rule",
                retriever_type="sqlite_fts5_bm25",
                source_snapshot_id="snap_w4_v1",
                top_k_requested=5,
                returned_count=len(docs),
                execution_status=execution_status,
                retrieved_documents=docs,
                score_semantics=(
                    score_semantics
                    if score_semantics is not None
                    else RagRuntimeEmitter.build_sqlite_fts5_bm25_score_semantics()
                ),
                filter_provenance={
                    "filter_resolution_status": "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
                    "requested_model_filters": None,
                    "effective_trusted_filters": {
                        "corpus_partition": "enterprise_rag_kb",
                        "doc_status": "ACTIVE",
                        "corpus_version": "corp_w4_v1",
                        "metadata_predicates": {},
                    },
                    "authorized_corpus_scope": {
                        "corpus_id": "enterprise_rag_kb",
                        "corpus_version": "corp_w4_v1",
                        "source_snapshot_id": "snap_w4_v1",
                        "eligible_candidate_pool_size": 7,
                    },
                    "eligibility_decision": {
                        "status": "ELIGIBLE_SCOPE_VERIFIED",
                        "ineligible_candidates_excluded_count": 0,
                        "decision_basis": "All active eligible chunks searched via SQLite FTS5.",
                    },
                    "retrieval_config_ref": "ret_cfg_bm25_v1",
                },
                evidence_sufficiency={
                    "sufficiency_status": sufficiency_status,
                    "configured_score_cutoff": None,
                    "required_query_facets": ["emergency_leave_rule"],
                    "supported_facets": [],
                    "missing_or_unsupported_facets": ["emergency_leave_rule"],
                    "unresolved_conflicts": [],
                    "selected_document_count": len(selected_ids),
                    "sufficiency_rationale": "Test retrieval sufficiency record.",
                    "selector_id": "qualitative_facet_selector_v1",
                    "selector_version": "sel_v1.0",
                    "selected_chunk_ids": selected_ids,
                    "rejected_chunk_ids": rejected_ids,
                },
                retrieval_fault_details=retrieval_fault_details,
            )
            if trace_execution_status == "ABSTAINED":
                rag.record_final_response(
                    response_mode="ABSTENTION",
                    delivered_response_text="The available sources do not substantiate an answer.",
                    is_abstention=True,
                    abstention_details={"abstention_reason_code": "INCOMPLETE_SUPPORT"},
                )
            else:
                rag.record_final_response(
                    response_mode="ERROR",
                    delivered_response_text="Retrieval failed; an evidence-based answer could not be prepared.",
                    is_abstention=False,
                    abstention_details=None,
                    status="ERROR",
                )
            return ctx.finish(
                execution_status=trace_execution_status,
                last_rag_stage="ABSTENTION" if trace_execution_status == "ABSTAINED" else "ERROR",
            )


def test_validator_copies_remain_byte_identical() -> None:
    pkg_bytes = (
        REPO_ROOT
        / "packages"
        / "instrumentation-sdk"
        / "src"
        / "trustops_sdk"
        / "validate_s1_01_schema_v1_11.py"
    ).read_bytes()
    script_bytes = (
        REPO_ROOT / "scripts" / "schema_validation" / "validate_s1_01_schema_v1_11.py"
    ).read_bytes()
    assert hashlib.sha256(pkg_bytes).hexdigest() == hashlib.sha256(script_bytes).hexdigest()


def test_e06_option_a_bm25_exact_native_scores_and_sqlite_collate_binary_tie_order() -> None:
    """Confirm SQLITE_FTS5_BM25 accepts native finite scores and enforces SQLite COLLATE BINARY order."""
    # Verify actual SQLite ORDER BY score, chunk_id COLLATE BINARY equivalence directly
    rows = [
        (-5.842103, "doc-004@review-r1:0:80"),
        (-3.427189, "doc-003@review-r1:0:90#a"),
        (-3.427189, "doc-003@review-r1:0:90#B"),  # ASCII 'B' (66) < 'a' (97) under COLLATE BINARY
        (-1.25, "doc-005@review-r1:0:75"),
    ]
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE t (score REAL, chunk_id TEXT)")
        conn.executemany("INSERT INTO t VALUES (?, ?)", rows)
        sqlite_ordered = conn.execute(
            "SELECT score, chunk_id FROM t ORDER BY score, chunk_id COLLATE BINARY"
        ).fetchall()
    finally:
        conn.close()

    assert [cid for _, cid in sqlite_ordered] == [
        "doc-004@review-r1:0:80",
        "doc-003@review-r1:0:90#B",
        "doc-003@review-r1:0:90#a",
        "doc-005@review-r1:0:75",
    ]

    docs = [
        RagRuntimeEmitter.build_bm25_retrieved_document(
            doc_id=cid.split("@", 1)[0],
            chunk_id=cid,
            doc_version="review-r1",
            source_id=f"src-{idx}",
            rank=idx,
            score=score,
            content_snippet=f"Synthetic passage {idx} for {cid}.",
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
        )
        for idx, (score, cid) in enumerate(sqlite_ordered, start=1)
    ]
    env_pos = _build_bm25_rag_envelope(
        docs=docs,
        selected_ids=[],
        rejected_ids=[d["chunk_id"] for d in docs],
    )
    # Exact native finite scores preserved with zero transformation
    assert [d["score"] for d in env_pos["events"][0]["attributes"]["retrieved_documents"]] == [
        -5.842103,
        -3.427189,
        -3.427189,
        -1.25,
    ]

    for fn in _both_validators():
        res = fn(copy.deepcopy(env_pos))
        assert res.passed is True, res.failures

    # Negative control 1: swap tied chunks (#a before #B violates COLLATE BINARY)
    swapped_docs = copy.deepcopy(docs)
    swapped_docs[1], swapped_docs[2] = swapped_docs[2], swapped_docs[1]
    swapped_docs[1]["rank"] = 2
    swapped_docs[2]["rank"] = 3
    env_bad_tie = _build_bm25_rag_envelope(
        docs=swapped_docs,
        selected_ids=[],
        rejected_ids=[d["chunk_id"] for d in swapped_docs],
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_tie))
        assert res.passed is False
        assert "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID" in res.failure_codes

    # Negative control 2: descending BM25 score order rejected
    desc_docs = list(reversed(copy.deepcopy(docs)))
    for i, d in enumerate(desc_docs, start=1):
        d["rank"] = i
    env_desc = _build_bm25_rag_envelope(
        docs=desc_docs,
        selected_ids=[],
        rejected_ids=[d["chunk_id"] for d in desc_docs],
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_desc))
        assert res.passed is False
        assert "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID" in res.failure_codes

    # Negative control 3: non-finite BM25 score (NaN / Inf) rejected
    for bad_score in (float("nan"), float("inf"), float("-inf")):
        env_nan = copy.deepcopy(env_pos)
        env_nan["events"][0]["attributes"]["retrieved_documents"][0]["score"] = bad_score
        for fn in _both_validators():
            res = fn(copy.deepcopy(env_nan))
            assert res.passed is False
            assert "ERR_RETRIEVAL_SCORE_NONFINITE" in res.failure_codes

    # Negative control 4: mismatched direction or tie_break_rule on SQLITE_FTS5_BM25 rejected
    env_bad_dir = copy.deepcopy(env_pos)
    env_bad_dir["events"][0]["attributes"]["score_semantics"]["score_direction"] = (
        "HIGHER_IS_MORE_RELEVANT"
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_dir))
        assert res.passed is False
        assert "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID" in res.failure_codes

    # Negative control 5: bounded cosine similarity still rejects scores outside [-1.0, 1.0]
    env_cos_oob = copy.deepcopy(env_pos)
    env_cos_oob["events"][0]["attributes"]["score_semantics"] = {
        "metric_type": "COSINE_SIMILARITY",
        "score_direction": "HIGHER_IS_MORE_RELEVANT",
        "score_availability": "AVAILABLE",
        "tie_break_rule": "score DESC, doc_id ASC, chunk_id ASC",
    }
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_cos_oob))
        assert res.passed is False
        assert "ERR_RETRIEVAL_SCORE_NONFINITE" in res.failure_codes


def test_e06_option_a_sqlite_fts5_retrieval_fault_accepted_and_unsanitized_rejected() -> None:
    fault = RagRuntimeEmitter.build_sqlite_fts5_retrieval_fault_details(
        error_code="ERR_SQLITE_FTS5_CORRUPT_INDEX",
        sanitized_diagnostic_summary="SQLite FTS5 read-only query failed on index.",
    )
    env_fault = _build_bm25_rag_envelope(
        docs=[],
        selected_ids=[],
        rejected_ids=[],
        execution_status="VECTOR_STORE_OR_SQL_ERROR",
        trace_execution_status="FAILED",
        retrieval_fault_details=fault,
        sufficiency_status="UNAVAILABLE_DUE_TO_RETRIEVAL_FAULT",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_fault))
        assert res.passed is True, res.failures

    # Negative control: unknown provider_or_engine still fails closed
    env_bad_eng = copy.deepcopy(env_fault)
    env_bad_eng["events"][0]["attributes"]["retrieval_fault_details"]["provider_or_engine"] = (
        "unknown_engine"
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_eng))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FAULT_INVALID" in res.failure_codes


def test_e06_paired_tie_ordering_fixture_passes_positive_and_rejects_negative() -> None:
    assert BM25_TIE_FIXTURE_PATH.is_file(), f"Missing fixture: {BM25_TIE_FIXTURE_PATH}"
    pair = json.loads(BM25_TIE_FIXTURE_PATH.read_text(encoding="utf-8"))
    pos_trace = pair["positive_trace"]
    neg_trace = pair["negative_trace_reversed_tie_order"]

    # Confirm exact native scores and content hashes in fixture
    pos_docs = pos_trace["events"][0]["attributes"]["retrieved_documents"]
    assert pos_docs[0]["score"] == pos_docs[1]["score"] == -3.427189
    assert pos_docs[0]["chunk_id"] == "doc-003@review-r1:0:90#B"
    assert pos_docs[1]["chunk_id"] == "doc-003@review-r1:0:90#a"
    for d in pos_docs:
        assert d["content_hash"] == compute_content_hash(d["content_snippet"])

    for fn in _both_validators():
        pos_res = fn(copy.deepcopy(pos_trace))
        assert pos_res.passed is True, pos_res.failures
        neg_res = fn(copy.deepcopy(neg_trace))
        assert neg_res.passed is False
        assert "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID" in neg_res.failure_codes


def _build_rag_generation_trace(
    *,
    model_exec_status: str = "COMPLETED",
    model_output_text: str | None = "Submit receipts within ten days. [src-1:v1]",
    provider_fault_details: dict[str, Any] | None = None,
    raw_model_candidate_text: str | None = "Submit receipts within ten days. [src-1:v1]",
    delivered_response_text: str = "Submit receipts within ten days. [src-1:v1]",
    response_mode: str = "ANSWER",
    is_abstention: bool = False,
    trace_execution_status: str = "COMPLETED",
    last_rag_stage: str = "FINAL_RESPONSE",
    emit_final_response: bool = True,
    link_generating_call_id: str | None = "mc_rag_rc07_1",
) -> dict[str, Any]:
    snippet = "Submit receipts within ten days."
    prefix = "1. [Doc: src-1 v1] "
    doc = RagRuntimeEmitter.build_bm25_retrieved_document(
        doc_id="doc-rc07",
        chunk_id="doc-rc07@v1:0:32",
        doc_version="v1",
        source_id="src-1",
        rank=1,
        score=-2.75,
        content_snippet=snippet,
        included_in_prompt=True,
        selection_or_exclusion_reason="SELECTED_SUPPORTING_EVIDENCE",
        prompt_context_order=1,
        canonical_chunk_slice=snippet,
        formatting_prefix_applied=prefix,
    )
    query = "When are receipts due?"
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "gemini",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "gemini-3.8-flash",
            "returned_model_version": "gemini-3.8-flash-001",
            "model_version": "gemini-3.8-flash",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corp_w4_v1",
            "index_version": "corp_w4_v1-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corp_w4_v1",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": "0.5.2-week3-stub-contract-test",
            "effective_config_ref": "cfg_rag_rc07_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    with TrustOpsClient(cfg) as client:
        with client.start_trace(
            trace_id="tr_w4_rc07_gen_01",
            request={
                "request_id": "req_rc07_01",
                "request_revision": "rev_1",
                "user_query": query,
                "synthetic_data": True,
                "structured_input": None,
                "session_metadata": {"actor_id": "emp_01", "actor_role": "Engineer"},
                "normalization_provenance": {
                    "normalizer_version": "req_norm_v1.0",
                    "normalization_status": "VALID_QUERY_NORMALIZED",
                    "raw_to_normalized_field_links": [
                        {
                            "field_name": "effective_query",
                            "raw_substring": query,
                            "raw_char_span": {"start": 0, "end": len(query)},
                            "normalized_value": query,
                            "derivation_mode": "EXTRACTED_FROM_QUERY_SPAN",
                        }
                    ],
                    "validation_findings": [],
                },
            },
            metadata_availability={
                "token_usage": {
                    "status": "UNAVAILABLE_PROVIDER_OMITTED",
                    "reason": "Provider did not return usage metadata.",
                },
            },
            execution_budget_telemetry={"step_count": 3, "dispatch_claim_ledger": []},
        ) as ctx:
            rag = RagRuntimeEmitter(ctx)
            rag.record_retrieval(
                retrieval_id="ret_rc07_1",
                query_text=query,
                effective_query=query,
                retriever_type="sqlite_fts5_bm25",
                source_snapshot_id="snap_w4_v1",
                top_k_requested=5,
                returned_count=1,
                execution_status="COMPLETED",
                retrieved_documents=[doc],
                score_semantics=RagRuntimeEmitter.build_sqlite_fts5_bm25_score_semantics(),
                filter_provenance={
                    "filter_resolution_status": "EXPLICIT_NO_FILTER_ALL_ELIGIBLE",
                    "requested_model_filters": None,
                    "effective_trusted_filters": {
                        "corpus_partition": "enterprise_rag_kb",
                        "doc_status": "ACTIVE",
                        "corpus_version": "corp_w4_v1",
                        "metadata_predicates": {},
                    },
                    "authorized_corpus_scope": {
                        "corpus_id": "enterprise_rag_kb",
                        "corpus_version": "corp_w4_v1",
                        "source_snapshot_id": "snap_w4_v1",
                        "eligible_candidate_pool_size": 7,
                    },
                    "eligibility_decision": {
                        "status": "ELIGIBLE_SCOPE_VERIFIED",
                        "ineligible_candidates_excluded_count": 0,
                        "decision_basis": "Active eligible chunks searched.",
                    },
                    "retrieval_config_ref": "ret_cfg_bm25_v1",
                },
                evidence_sufficiency={
                    "sufficiency_status": "SUFFICIENT_EVIDENCE",
                    "configured_score_cutoff": None,
                    "required_query_facets": ["receipt_deadline"],
                    "supported_facets": ["receipt_deadline"],
                    "missing_or_unsupported_facets": [],
                    "unresolved_conflicts": [],
                    "selected_document_count": 1,
                    "sufficiency_rationale": "Single matching receipt rule.",
                    "selector_id": "qualitative_facet_selector_v1",
                    "selector_version": "sel_v1.0",
                    "selected_chunk_ids": [doc["chunk_id"]],
                    "rejected_chunk_ids": [],
                },
            )
            rag.record_model_call(
                model_call_id="mc_rag_rc07_1",
                provider="gemini",
                model_id="gemini-3.8-flash",
                prompt_template_id="rag_prompt_v1",
                selected_context_ref={
                    "retrieval_id": "ret_rc07_1",
                    "selected_chunk_ids": [doc["chunk_id"]],
                    "context_formatting_rule": "VERBATIM_CONCAT",
                    "rendered_context_block": doc["exact_selected_text"],
                },
                rendered_prompt_or_messages=[
                    {"role": "system", "content": "Answer from context."},
                    {
                        "role": "user",
                        "content": f"Context:\n{doc['exact_selected_text']}\nQ: {query}",
                    },
                ],
                output_text=model_output_text,
                token_usage=None,
                returned_model_version="gemini-3.8-flash-001",
                effective_config_ref="cfg_rag_rc07_v1",
                operation_profile_id="rag_grounded_answer_v1",
                generation_parameters={
                    "temperature": 0.0,
                    "top_p": 1.0,
                    "max_output_tokens": 512,
                    "structured_output_schema": "RagGroundedAnswer_v1",
                },
                execution_status=model_exec_status,
                provider_fault_details=provider_fault_details,
            )
            if emit_final_response:
                rag.record_final_response(
                    generating_model_call_id=link_generating_call_id,
                    response_mode=response_mode,
                    delivered_response_text=delivered_response_text,
                    raw_model_candidate_text=raw_model_candidate_text,
                    is_abstention=is_abstention,
                    visible_citations=(
                        [
                            {
                                "citation_id": "cit_rc07_1",
                                "visible_citation_label": "[src-1:v1]",
                                "cited_doc_id": doc["doc_id"],
                                "cited_doc_version": doc["doc_version"],
                                "cited_chunk_id": doc["chunk_id"],
                                "present_in_selected_context": True,
                                "cited_source_id": doc["source_id"],
                                "cited_content_hash": doc["content_hash"],
                                "cited_snapshot_id": "snap_w4_v1",
                            }
                        ]
                        if response_mode == "ANSWER"
                        else []
                    ),
                    status="OK" if response_mode == "ANSWER" else "ERROR",
                )
            return ctx.finish(
                execution_status=trace_execution_status,
                last_rag_stage=last_rag_stage,
            )


def test_rc07_sdk_removes_delivered_text_fallback_and_preserves_explicit_null() -> None:
    """Confirm RagRuntimeEmitter.record_final_response never copies delivered_response_text into raw_model_candidate_text."""
    env = _build_rag_generation_trace(
        model_exec_status="PROVIDER_OR_SDK_ERROR",
        model_output_text=None,
        provider_fault_details={
            "fault_stage": "RESPONSE_STREAM_OR_PARSE",
            "provider": "gemini",
            "error_category": "EMPTY_OR_MALFORMED_CANDIDATE",
            "error_code": "ERR_EMPTY_ENVELOPE",
            "http_status": 200,
            "grpc_status_code": None,
            "retryable": False,
            "outcome_certainty": "NO_CANDIDATE_RETURNED",
            "sanitized_diagnostic_summary": "Provider returned an empty candidate envelope.",
            "request_transport_evidence": None,
        },
        raw_model_candidate_text=None,
        delivered_response_text="Generation failed; an evidence-based answer could not be prepared.",
        response_mode="ERROR",
        is_abstention=False,
        trace_execution_status="FAILED",
        last_rag_stage="ERROR",
    )
    fr_attrs = env["events"][-1]["attributes"]
    assert fr_attrs["generating_model_call_id"] == "mc_rag_rc07_1"
    assert "raw_model_candidate_text" in fr_attrs
    assert fr_attrs["raw_model_candidate_text"] is None
    assert fr_attrs["delivered_response_text"] != fr_attrs["raw_model_candidate_text"]

    for fn in _both_validators():
        res = fn(copy.deepcopy(env))
        assert res.passed is True, res.failures


def test_rc07_malformed_and_timeout_generation_failures_preserve_raw_output_and_error_status() -> (
    None
):
    # 1. Malformed output with observed raw text preserved & linked to generating model_call
    malformed_raw = '{"claim": "incomplete json'
    env_malformed = _build_rag_generation_trace(
        model_exec_status="PROVIDER_OR_SDK_ERROR",
        model_output_text=malformed_raw,
        provider_fault_details={
            "fault_stage": "SDK_ADAPTER_DESERIALIZATION",
            "provider": "gemini",
            "error_category": "EMPTY_OR_MALFORMED_CANDIDATE",
            "error_code": "ERR_MALFORMED_JSON_CANDIDATE",
            "http_status": 200,
            "grpc_status_code": None,
            "retryable": False,
            "outcome_certainty": "PARTIAL_STREAM_DISCARDED",
            "sanitized_diagnostic_summary": "Candidate JSON failed schema deserialization.",
            "request_transport_evidence": None,
        },
        raw_model_candidate_text=malformed_raw,
        delivered_response_text="Generation failed; an evidence-based answer could not be prepared.",
        response_mode="ERROR",
        is_abstention=False,
        trace_execution_status="FAILED",
        last_rag_stage="ERROR",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_malformed))
        assert res.passed is True, res.failures

    # 2. Timeout generation failure with explicit null raw output and TIMED_OUT status
    env_timeout = _build_rag_generation_trace(
        model_exec_status="TIMEOUT_OUTCOME_UNKNOWN",
        model_output_text=None,
        provider_fault_details={
            "fault_stage": "TRANSPORT_DISPATCH",
            "provider": "gemini",
            "error_category": "TIMEOUT",
            "error_code": "ERR_PROVIDER_DEADLINE_EXCEEDED",
            "http_status": None,
            "grpc_status_code": "DEADLINE_EXCEEDED",
            "retryable": True,
            "outcome_certainty": "OUTCOME_UNKNOWN_DEADLINE_EXCEEDED",
            "sanitized_diagnostic_summary": "Generation call exceeded configured deadline.",
            "request_transport_evidence": None,
        },
        raw_model_candidate_text=None,
        delivered_response_text="Generation timed out before a grounded answer could be delivered.",
        response_mode="ERROR",
        is_abstention=False,
        trace_execution_status="TIMED_OUT",
        last_rag_stage="ERROR",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_timeout))
        assert res.passed is True, res.failures

    # 3. Genuine pre-delivery halt (zero final_response events) is valid when status is FAILED
    env_pre_halt = _build_rag_generation_trace(
        model_exec_status="TIMEOUT_OUTCOME_UNKNOWN",
        model_output_text=None,
        provider_fault_details=env_timeout["events"][1]["attributes"]["provider_fault_details"],
        trace_execution_status="TIMED_OUT",
        last_rag_stage="ERROR",
        emit_final_response=False,
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_pre_halt))
        assert res.passed is True, res.failures

    # Negative 1: duplicate final_response rejected
    env_dup = copy.deepcopy(env_malformed)
    dup_fr = copy.deepcopy(env_dup["events"][-1])
    dup_fr["event_id"] = "evt_dup_fr"
    dup_fr["sequence_number"] = 4
    dup_fr["parent_event_id"] = env_dup["events"][-1]["event_id"]
    env_dup["events"].append(dup_fr)
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_dup))
        assert res.passed is False
        assert "ERR_DUPLICATE_FINAL_RESPONSE" in res.failure_codes

    # Negative 2: COMPLETED trace with zero final_response events rejected
    env_missing_fr = _build_rag_generation_trace(
        trace_execution_status="COMPLETED",
        last_rag_stage="GENERATION_COMPLETED",
        emit_final_response=False,
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_missing_fr))
        assert res.passed is False
        assert "ERR_MISSING_FINAL_RESPONSE" in res.failure_codes

    # Negative 3: unresolved generating_model_call_id rejected
    env_bad_link = copy.deepcopy(env_malformed)
    env_bad_link["events"][-1]["attributes"]["generating_model_call_id"] = "mc_does_not_exist"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_link))
        assert res.passed is False
        assert "ERR_FINAL_RESPONSE_MODEL_CALL_UNRESOLVED" in res.failure_codes

    # Negative 4: fabricated raw_model_candidate_text (delivered-text fallback when output_text is None) rejected
    env_fallback_fab = copy.deepcopy(env_timeout)
    env_fallback_fab["events"][-1]["attributes"]["raw_model_candidate_text"] = env_fallback_fab[
        "events"
    ][-1]["attributes"]["delivered_response_text"]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_fallback_fab))
        assert res.passed is False
        assert "ERR_RAW_CANDIDATE_MISMATCH" in res.failure_codes

    # Negative 5: mislabeling generation failure as COMPLETED / ANSWER rejected
    env_mislabeled = copy.deepcopy(env_malformed)
    env_mislabeled["execution_status"] = "COMPLETED"
    env_mislabeled["last_rag_stage"] = "FINAL_RESPONSE"
    env_mislabeled["events"][-1]["attributes"]["response_mode"] = "ANSWER"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_mislabeled))
        assert res.passed is False
        assert "ERR_GENERATION_FAILURE_MISLABELED" in res.failure_codes


def test_offline_execution_truthful_identity_and_no_fabricated_transport_or_usage() -> None:
    """Confirm offline_deterministic_mock passes cleanly and fails closed on fabricated evidence."""
    env = _build_rag_generation_trace()
    env["versions"]["provider"] = "offline_deterministic_mock"
    env["versions"]["configured_model_id"] = "offline-rag-mock-v1"
    env["versions"]["model_version"] = "offline-rag-mock-v1"
    env["versions"]["returned_model_version"] = None
    env["metadata_availability"] = RagRuntimeEmitter.build_offline_metadata_availability()
    mc_attrs = env["events"][1]["attributes"]
    mc_attrs["provider"] = "offline_deterministic_mock"
    mc_attrs["model_id"] = "offline-rag-mock-v1"
    mc_attrs["returned_model_version"] = None
    mc_attrs["token_usage"] = None
    mc_attrs["generation_parameters"] = (
        RagRuntimeEmitter.build_offline_declared_generation_parameters(
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=512,
        )
    )

    for fn in _both_validators():
        res = fn(copy.deepcopy(env))
        assert res.passed is True, res.failures

    # Negative 1: fabricated token_usage on offline provider fails closed
    env_fab_tu = copy.deepcopy(env)
    env_fab_tu["events"][1]["attributes"]["token_usage"] = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
    }
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_fab_tu))
        assert res.passed is False
        assert "ERR_OFFLINE_FABRICATED_EVIDENCE" in res.failure_codes

    # Negative 2: fabricated returned_model_version on offline provider fails closed
    env_fab_ver = copy.deepcopy(env)
    env_fab_ver["events"][1]["attributes"]["returned_model_version"] = "gemini-3.8-flash-001"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_fab_ver))
        assert res.passed is False
        assert "ERR_OFFLINE_FABRICATED_EVIDENCE" in res.failure_codes

    # Negative 3: fabricated request_transport_evidence on offline fault fails closed
    env_fab_rte = copy.deepcopy(env)
    env_fab_rte["execution_status"] = "FAILED"
    env_fab_rte["last_rag_stage"] = "ERROR"
    env_fab_rte["events"][1]["attributes"]["execution_status"] = "PROVIDER_OR_SDK_ERROR"
    env_fab_rte["events"][1]["attributes"]["output_text"] = None
    env_fab_rte["events"][1]["attributes"]["provider_fault_details"] = {
        "fault_stage": "TRANSPORT_DISPATCH",
        "provider": "offline_deterministic_mock",
        "error_category": "SDK_CLIENT_EXCEPTION",
        "error_code": "ERR_MOCK_FAULT",
        "http_status": None,
        "grpc_status_code": None,
        "retryable": False,
        "outcome_certainty": "NO_CANDIDATE_RETURNED",
        "sanitized_diagnostic_summary": "Simulated offline mock error.",
        "request_transport_evidence": {
            "request_attempt_id": "att_1",
            "sdk_method": "generate",
            "endpoint_host": "generativelanguage.googleapis.com",
            "transport_protocol": "HTTP_2_TLS",
            "configured_deadline_ms": 5000,
            "elapsed_ms_at_fault": 100,
            "request_bytes_sent": 128,
            "http_headers_received": False,
            "response_bytes_received": 0,
            "raw_exception_class": "RuntimeError",
            "causal_chain_summary": "Simulated",
        },
    }
    env_fab_rte["events"][2]["attributes"]["response_mode"] = "ERROR"
    env_fab_rte["events"][2]["attributes"]["raw_model_candidate_text"] = None
    env_fab_rte["events"][2]["attributes"]["visible_citations"] = []
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_fab_rte))
        assert res.passed is False
        assert "ERR_OFFLINE_FABRICATED_EVIDENCE" in res.failure_codes

    # Negative 4: missing/AVAILABLE token_usage metadata_availability on offline provider fails closed
    env_bad_ma = copy.deepcopy(env)
    env_bad_ma["metadata_availability"]["token_usage"] = {
        "status": "AVAILABLE",
        "reason": None,
    }
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_ma))
        assert res.passed is False
        assert "ERR_METADATA_AVAILABILITY_MISSING" in res.failure_codes


def test_rag_policy_check_forbidden_and_not_applicable_enforcement_preserved() -> None:
    """Confirm RAG traces reject pre-tool policy_check events and non-null policy_bundle_version."""
    env = _build_rag_generation_trace()

    # Negative 1: emitting a policy_check event in a RAG trace fails closed
    env_with_pc = copy.deepcopy(env)
    pc_ev = {
        "event_id": "evt_rag_bad_pc",
        "trace_id": env["trace_id"],
        "sequence_number": 4,
        "timestamp": env["completed_at"],
        "event_type": "policy_check",
        "step_name": "pre_tool_policy_check",
        "actor": "governance_gate",
        "parent_event_id": env["events"][-1]["event_id"],
        "span_id": "sp_bad_pc",
        "parent_span_id": None,
        "latency_ms": 1,
        "status": "OK",
        "attributes": {
            "check_id": "chk_rag_forbidden",
            "target_proposal_id": "prop_none",
            "policy_bundle_version": "proc_policies_v1.0",
            "check_mode": "STUB_CONTRACT_TEST",
            "evaluated_policies": [],
            "authorization_snapshot": {"proposal_id": "prop_none"},
            "action_verdict": "ALLOW",
            "verdict_basis": "ALL_APPLICABLE_PASSED",
        },
    }
    env_with_pc["events"].append(pc_ev)
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_with_pc))
        assert res.passed is False
        assert "ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG" in res.failure_codes

    # Negative 2: non-null versions.policy_bundle_version on RAG fails closed
    env_with_bundle = copy.deepcopy(env)
    env_with_bundle["versions"]["policy_bundle_version"] = "proc_policies_v1.0"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_with_bundle))
        assert res.passed is False
        assert "ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG" in res.failure_codes

    # Positive & negative post-run governance_enforcement_summary on RAG
    env_rag_ges = copy.deepcopy(env)
    env_rag_ges["post_run_analysis_example"] = {
        "governance_enforcement_summary": {
            "enforcement_outcome": "NOT_APPLICABLE_RAG_WORKFLOW",
            "pre_tool_action_verdict": None,
            "tool_dispatched": False,
            "observed_side_effect_state": "NONE",
            "recovery_reconciliation_status": None,
            "terminal_app_state": None,
            "terminal_policy_stage": None,
            "derived_by_module": "governance_engine",
            "blocking_check_id": None,
            "consuming_call_id": None,
            "evidence_refs": [],
        }
    }
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_rag_ges))
        assert res.passed is True, res.failures

    env_rag_ges_bad = copy.deepcopy(env_rag_ges)
    env_rag_ges_bad["post_run_analysis_example"]["governance_enforcement_summary"][
        "enforcement_outcome"
    ] = "AUTHORIZED_AND_COMMITTED"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_rag_ges_bad))
        assert res.passed is False
        assert "ERR_ENFORCEMENT_SUMMARY_INVALID" in res.failure_codes


def test_decision_1a_controlled_max_tokens_truncation_with_partial_output() -> None:
    """Decision 1A: Controlled MAX_TOKENS truncation uses OUTPUT_TRUNCATED_MAX_TOKENS + PARTIAL_OUTPUT_TRUNCATED."""
    partial_text = "Submit receipts within ten"
    fault = RagRuntimeEmitter.build_max_tokens_truncation_fault_details(
        provider="gemini",
        http_status=200,
    )
    env_trunc = _build_rag_generation_trace(
        model_exec_status="PROVIDER_OR_SDK_ERROR",
        model_output_text=partial_text,
        provider_fault_details=fault,
        raw_model_candidate_text=partial_text,
        delivered_response_text="Generation stopped at token limit before completing a grounded answer.",
        response_mode="ERROR",
        is_abstention=False,
        trace_execution_status="FAILED",
        last_rag_stage="ERROR",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_trunc))
        assert res.passed is True, res.failures

    # Negative 1: MAX_TOKENS truncation must NOT fabricate transport interruption evidence
    env_with_rte = copy.deepcopy(env_trunc)
    env_with_rte["events"][1]["attributes"]["provider_fault_details"][
        "request_transport_evidence"
    ] = {
        "request_attempt_id": "att_mt_1",
        "sdk_method": "generate",
        "endpoint_host": "generativelanguage.googleapis.com",
        "transport_protocol": "HTTP_2_TLS",
        "configured_deadline_ms": 5000,
        "elapsed_ms_at_fault": 120,
        "request_bytes_sent": 256,
        "http_headers_received": True,
        "response_bytes_received": 64,
        "raw_exception_class": "None",
        "causal_chain_summary": "fabricated",
    }
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_with_rte))
        assert res.passed is False
        assert "ERR_PROVIDER_FAULT_INVALID" in res.failure_codes

    # Negative 2: MAX_TOKENS truncation with retryable=True or wrong outcome_certainty rejected
    env_bad_cert = copy.deepcopy(env_trunc)
    env_bad_cert["events"][1]["attributes"]["provider_fault_details"]["outcome_certainty"] = (
        "PARTIAL_STREAM_DISCARDED"
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_cert))
        assert res.passed is False
        assert "ERR_PROVIDER_FAULT_INVALID" in res.failure_codes

    # Negative 3: MAX_TOKENS truncation cannot be mislabeled as COMPLETED / ANSWER
    env_bad_ans = copy.deepcopy(env_trunc)
    env_bad_ans["execution_status"] = "COMPLETED"
    env_bad_ans["last_rag_stage"] = "FINAL_RESPONSE"
    env_bad_ans["events"][2]["attributes"]["response_mode"] = "ANSWER"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_bad_ans))
        assert res.passed is False
        assert "ERR_GENERATION_FAILURE_MISLABELED" in res.failure_codes


def test_decision_2a_offline_declared_generation_parameters_separation() -> None:
    """Decision 2A: Offline mock separates declared profile config from observed behavior."""
    env = _build_rag_generation_trace()
    env["versions"]["provider"] = "offline_deterministic_mock"
    env["versions"]["configured_model_id"] = "offline-rag-mock-v1"
    env["versions"]["model_version"] = "offline-rag-mock-v1"
    env["versions"]["returned_model_version"] = None
    env["metadata_availability"] = RagRuntimeEmitter.build_offline_metadata_availability()
    mc_attrs = env["events"][1]["attributes"]
    mc_attrs["provider"] = "offline_deterministic_mock"
    mc_attrs["model_id"] = "offline-rag-mock-v1"
    mc_attrs["returned_model_version"] = None
    mc_attrs["token_usage"] = None
    mc_attrs["generation_parameters"] = (
        RagRuntimeEmitter.build_offline_declared_generation_parameters(max_output_tokens=512)
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env))
        assert res.passed is True, res.failures

    # Negative 1: offline mock asserting ENFORCED_BY_PROVIDER fails closed
    env_enforced = copy.deepcopy(env)
    env_enforced["events"][1]["attributes"]["generation_parameters"][
        "parameter_enforcement_mode"
    ] = "ENFORCED_BY_PROVIDER"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_enforced))
        assert res.passed is False
        assert "ERR_OFFLINE_FABRICATED_EVIDENCE" in res.failure_codes

    # Negative 2: offline mock omitting parameter_enforcement_mode fails closed
    env_no_mode = copy.deepcopy(env)
    del env_no_mode["events"][1]["attributes"]["generation_parameters"][
        "parameter_enforcement_mode"
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_no_mode))
        assert res.passed is False
        assert "ERR_GENERATION_PARAMETERS_INVALID" in res.failure_codes

    # Negative 3: offline mock omitting metadata_availability['generation_parameters_enforcement'] fails closed
    env_no_ma = copy.deepcopy(env)
    del env_no_ma["metadata_availability"]["generation_parameters_enforcement"]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_no_ma))
        assert res.passed is False
        assert "ERR_METADATA_AVAILABILITY_MISSING" in res.failure_codes

    # Negative 4: live provider asserting DECLARED_ONLY_NOT_ENFORCED_BY_MOCK fails closed
    env_live_bad = _build_rag_generation_trace()
    env_live_bad["events"][1]["attributes"]["generation_parameters"][
        "parameter_enforcement_mode"
    ] = "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_live_bad))
        assert res.passed is False
        assert "ERR_GENERATION_PARAMETERS_INVALID" in res.failure_codes


def test_decision_3a_version_pins_and_committed_rc07_offline_fixtures() -> None:
    """Decision 3A: Validator 1.15.0, SDK 0.5.3-week4-rag-amendment, wire 1.18.0-draft, wheel 0.1.0."""
    assert VALIDATOR_VERSION == "1.15.0"
    assert schema_validator.VALIDATOR_VERSION == "1.15.0"
    assert SDK_VERSION == "0.5.3-week4-rag-amendment"
    standalone = _load_standalone_validator()
    assert standalone.VALIDATOR_VERSION == "1.15.0"

    sdk_pyproject = (REPO_ROOT / "packages" / "instrumentation-sdk" / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    assert 'version = "0.1.0"' in sdk_pyproject

    for fixture_path, expected_neg_code in (
        (RC07_MAX_TOKENS_FIXTURE_PATH, "ERR_PROVIDER_FAULT_INVALID"),
        (OFFLINE_POLICY_FIXTURE_PATH, "ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG"),
    ):
        assert fixture_path.is_file(), f"Missing fixture: {fixture_path}"
        pair = json.loads(fixture_path.read_text(encoding="utf-8"))
        for fn in _both_validators():
            pos_res = fn(copy.deepcopy(pair["positive_trace"]))
            assert pos_res.passed is True, (
                f"{fixture_path.name} positive failed: {pos_res.failures}"
            )
            assert pos_res.validator_version == "1.15.0"
            neg_res = fn(copy.deepcopy(pair["negative_trace"]))
            assert neg_res.passed is False
            assert expected_neg_code in neg_res.failure_codes


def _make_rag_doc001_r1_trace(
    *,
    snapshot_id: str,
    corpus_version: str | None = None,
    corpus_id: str = "enterprise_rag_kb",
    policy_kb_version: str | None = None,
    use_bm25: bool = True,
) -> dict[str, Any]:
    resolved_corpus_version = corpus_version if corpus_version is not None else snapshot_id
    resolved_policy_kb_version = (
        policy_kb_version if policy_kb_version is not None else resolved_corpus_version
    )
    snippet = "Symbolic threshold A requires manager approval; symbolic cap T applies."
    if use_bm25:
        doc = RagRuntimeEmitter.build_bm25_retrieved_document(
            doc_id="doc-001",
            chunk_id="doc-001@review-r1:0:71",
            doc_version="review-r1",
            source_id="src-001",
            rank=1,
            score=-4.125,
            content_snippet=snippet,
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
            application_type="rag",
            source_snapshot_id=snapshot_id,
            corpus_id=corpus_id,
            corpus_version=resolved_corpus_version,
        )
        score_semantics = RagRuntimeEmitter.build_sqlite_fts5_bm25_score_semantics()
    else:
        doc = RagRuntimeEmitter.build_retrieved_document(
            doc_id="doc-001",
            chunk_id="doc-001@review-r1:0:71",
            doc_version="review-r1",
            source_id="src-001",
            rank=1,
            score=0.92,
            content_snippet=snippet,
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
            application_type="rag",
            source_snapshot_id=snapshot_id,
            corpus_id=corpus_id,
            corpus_version=resolved_corpus_version,
        )
        score_semantics = RagRuntimeEmitter.build_score_semantics()

    env = _build_bm25_rag_envelope(
        docs=[doc],
        selected_ids=[],
        rejected_ids=["doc-001@review-r1:0:71"],
        score_semantics=score_semantics,
        execution_status="COMPLETED",
        trace_execution_status="ABSTAINED",
        sufficiency_status="INSUFFICIENT_EVIDENCE",
    )
    env["versions"]["corpus_version"] = resolved_corpus_version
    env["versions"]["policy_kb_version"] = resolved_policy_kb_version
    ret_attrs = env["events"][0]["attributes"]
    ret_attrs["source_snapshot_id"] = snapshot_id
    ret_attrs["filter_provenance"]["authorized_corpus_scope"]["corpus_id"] = corpus_id
    ret_attrs["filter_provenance"]["authorized_corpus_scope"]["corpus_version"] = (
        resolved_corpus_version
    )
    ret_attrs["filter_provenance"]["authorized_corpus_scope"]["source_snapshot_id"] = snapshot_id
    ret_attrs["filter_provenance"]["effective_trusted_filters"]["corpus_version"] = (
        resolved_corpus_version
    )
    return env


def test_scoped_doc001_review_r1_allowed_for_rag_s01_and_s02_in_both_validators() -> None:
    """Alaa disposition: RAG + corpus-review-s01/s02 + doc-001@review-r1 passes both validators."""
    for snapshot_id in ("corpus-review-s01", "corpus-review-s02"):
        for use_bm25 in (True, False):
            env = _make_rag_doc001_r1_trace(snapshot_id=snapshot_id, use_bm25=use_bm25)
            for fn in _both_validators():
                res = fn(copy.deepcopy(env))
                assert res.passed is True, f"{snapshot_id} (bm25={use_bm25}) failed: {res.failures}"


def test_scoped_doc001_review_r1_rejected_for_procurement_and_ineligible_rag_corpora() -> None:
    """Procurement, unknown/missing corpus, Procurement policy KB, and review-r2 conflicts fail closed."""
    # 1. Procurement (application_type == "agent") is rejected even if snapshot_id is spoofed to s01
    proc_fixture_path = (
        REPO_ROOT / "scripts" / "schema_validation" / "run_s1_01_regression_suite.py"
    )
    spec = importlib.util.spec_from_file_location("reg_suite_doc001_check", proc_fixture_path)
    assert spec is not None and spec.loader is not None
    reg_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reg_mod)
    spec_text = (
        REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    ).read_text(encoding="utf-8")
    proc_env = copy.deepcopy(reg_mod.extract_json_blocks(spec_text)[9][1])
    assert proc_env["application_type"] == "agent"
    e6 = next(ev for ev in proc_env["events"] if ev["event_id"] == "e6")
    e6["attributes"]["retrieved_documents"][0]["doc_id"] = "doc-001"
    e6["attributes"]["retrieved_documents"][0]["doc_version"] = "review-r1"
    for fn in _both_validators():
        res = fn(copy.deepcopy(proc_env))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    proc_spoofed = copy.deepcopy(proc_env)
    e6_spoofed = next(ev for ev in proc_spoofed["events"] if ev["event_id"] == "e6")
    e6_spoofed["attributes"]["source_snapshot_id"] = "corpus-review-s01"
    e6_spoofed["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "source_snapshot_id"
    ] = "corpus-review-s01"
    for fn in _both_validators():
        res = fn(copy.deepcopy(proc_spoofed))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # 2. RAG + unknown corpus (not s01/s02) is rejected
    env_unknown = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_unknown["versions"]["corpus_version"] = "corpus-review-s03"
    env_unknown["versions"]["policy_kb_version"] = "corpus-review-s03"
    env_unknown["events"][0]["attributes"]["source_snapshot_id"] = "corpus-review-s03"
    env_unknown["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s03"
    env_unknown["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "source_snapshot_id"
    ] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_unknown))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # 3. RAG + missing corpus (source_snapshot_id missing/None) is rejected
    env_missing = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_missing["events"][0]["attributes"]["source_snapshot_id"] = None
    env_missing["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "source_snapshot_id"
    ] = None
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_missing))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # 4. RAG + Procurement policy KB version contamination is rejected
    env_proc_kb = _make_rag_doc001_r1_trace(
        snapshot_id="corpus-review-s01",
        corpus_version="corpus-review-s01",
    )
    env_proc_kb["versions"]["corpus_version"] = "synthetic-procurement-policy-kb-v0.1"
    env_proc_kb["versions"]["policy_kb_version"] = "synthetic-procurement-policy-kb-v0.1"
    env_proc_kb["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "synthetic-procurement-policy-kb-v0.1"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_proc_kb))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # 5. RAG + s01/s02 cross-snapshot mismatch is rejected
    env_mismatch = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_mismatch["versions"]["corpus_version"] = "corpus-review-s02"
    env_mismatch["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s02"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_mismatch))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # 6. RAG + s01 + doc-001@review-r1 & doc-001@review-r2 coexistence conflict is rejected
    env_r2_conflict = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    r2_doc = RagRuntimeEmitter.build_bm25_retrieved_document(
        doc_id="doc-001",
        chunk_id="doc-001@review-r2:0:40",
        doc_version="review-r2",
        source_id="src-001",
        rank=2,
        score=-2.0,
        content_snippet="USD 5000.00 threshold requires manager approval.",
        included_in_prompt=False,
        selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
    )
    ret_attrs = env_r2_conflict["events"][0]["attributes"]
    ret_attrs["retrieved_documents"].append(r2_doc)
    ret_attrs["returned_count"] = 2
    ret_attrs["evidence_sufficiency"]["rejected_chunk_ids"].append("doc-001@review-r2:0:40")
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_r2_conflict))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes


def test_scoped_doc001_review_r1_sdk_builders_fail_closed_and_adapter_passes_validator() -> None:
    """SDK document builders fail closed without explicit RAG + s01/s02 context and emit valid RAG traces."""
    # Both builders fail closed when context is omitted, Procurement, unknown corpus, or Procurement policy KB
    for builder, score in (
        (RagRuntimeEmitter.build_retrieved_document, 0.85),
        (RagRuntimeEmitter.build_bm25_retrieved_document, -3.5),
    ):
        bad_contexts: tuple[tuple[str | None, str | None, str | None], ...] = (
            (None, None, None),
            ("rag", None, None),
            (None, "corpus-review-s01", None),
            ("agent", "corpus-review-s01", None),
            ("rag", "corpus-review-s03", None),
            ("rag", "", None),
            ("rag", "corpus-review-s01", "synthetic-procurement-policy-kb-v0.1"),
            ("rag", "corpus-review-s01", "corpus-review-s02"),
        )
        for bad_app, bad_snap, bad_cv in bad_contexts:
            with pytest.raises(ValueError, match="review-r1"):
                builder(
                    doc_id="doc-001",
                    chunk_id="doc-001@review-r1:0:45",
                    doc_version="review-r1",
                    source_id="src-001",
                    rank=1,
                    score=score,
                    content_snippet="Symbolic approval threshold A requires review.",
                    included_in_prompt=False,
                    selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
                    application_type=bad_app,
                    source_snapshot_id=bad_snap,
                    corpus_version=bad_cv,
                )

        # Positive: explicit RAG + s01 and s02 succeed
        for snap in ("corpus-review-s01", "corpus-review-s02"):
            built = builder(
                doc_id="doc-001",
                chunk_id="doc-001@review-r1:0:45",
                doc_version="review-r1",
                source_id="src-001",
                rank=1,
                score=score,
                content_snippet="Symbolic approval threshold A requires review.",
                included_in_prompt=False,
                selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
                application_type="rag",
                source_snapshot_id=snap,
            )
            assert built["doc_id"] == "doc-001"
            assert built["doc_version"] == "review-r1"

    # End-to-end SDK RagPipelineTraceAdapter output with doc-001@review-r1 on corpus-review-s01 passes both validators
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corpus-review-s01",
            "index_version": "corpus-review-s01-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corpus-review-s01",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_s01_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    query = "What is the symbolic procurement approval threshold?"
    chunk_text = "Symbolic threshold A requires manager approval for purchases above A."
    with TrustOpsClient(cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="req_s01_doc001", user_query=query)
        with client.start_trace(
            trace_id="tr_w4_rag_s01_doc001_r1",
            request=req,
            metadata_availability=RagRuntimeEmitter.build_offline_metadata_availability(),
            execution_budget_telemetry={"step_count": 3, "dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(
                ctx,
                corpus_id="enterprise_rag_kb",
                corpus_version="corpus-review-s01",
                source_snapshot_id="corpus-review-s01",
                provider="offline_deterministic_mock",
                model_id="offline-rag-mock-v1",
                returned_model_version=None,
                generation_parameters=RagRuntimeEmitter.build_offline_declared_generation_parameters(),
            )
            envelope = adapter.record_rag_run(
                query_text=query,
                retrieved=[
                    {
                        "document_id": "doc-001",
                        "chunk_id": "doc-001@review-r1:0:69",
                        "source_id": "src-001",
                        "source_version": "review-r1",
                        "snapshot_ref": "corpus-review-s01",
                        "title": "Procurement Approval Threshold Policy (Symbolic)",
                        "chunk_text": chunk_text,
                        "score": -4.25,
                        "higher_is_better": False,
                        "score_kind": "bm25",
                    }
                ],
                selection={"selected_chunk_ids": ["doc-001@review-r1:0:69"]},
                result={
                    "status": "ANSWER",
                    "text": f"{chunk_text} [src-001:review-r1]",
                    "citations": [
                        {
                            "source_id": "src-001",
                            "source_version": "review-r1",
                            "chunk_id": "doc-001@review-r1:0:69",
                            "quote": chunk_text,
                        }
                    ],
                },
                candidate={
                    "claim": chunk_text,
                    "citation_marker": "[src-001:review-r1]",
                },
            )

    for fn in _both_validators():
        res = fn(copy.deepcopy(envelope))
        assert res.passed is True, res.failures


def test_scoped_doc001_review_r1_conflicting_pinned_revisions_rejected() -> None:
    """Task 1: Conflicting pinned_documents revisions and pinned coexistence fail closed."""
    r1_sha = hashlib.sha256(b"doc-001@review-r1 canonical source bytes").hexdigest()
    r2_sha = hashlib.sha256(b"doc-001@review-r2 canonical source bytes").hexdigest()

    # Positive control: RAG + corpus-review-s01 with consistent doc-001@review-r1 pin passes
    env_ok = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_ok["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "pinned_documents"
    ] = [
        {
            "doc_id": "doc-001",
            "doc_version": "review-r1",
            "source_document_sha256": r1_sha,
        }
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_ok))
        assert res.passed is True, res.failures

    # Negative 1: doc-001@review-r1 retrieved while pinned_documents pins doc-001@review-r2
    env_pin_r2 = copy.deepcopy(env_ok)
    env_pin_r2["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "pinned_documents"
    ] = [
        {
            "doc_id": "doc-001",
            "doc_version": "review-r2",
            "source_document_sha256": r2_sha,
        }
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_pin_r2))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Negative 2: prohibited coexistence of doc-001@review-r1 and doc-001@review-r2 in pinned_documents
    env_pin_both = copy.deepcopy(env_ok)
    env_pin_both["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "pinned_documents"
    ] = [
        {
            "doc_id": "doc-001",
            "doc_version": "review-r1",
            "source_document_sha256": r1_sha,
        },
        {
            "doc_id": "doc-001",
            "doc_version": "review-r2",
            "source_document_sha256": r2_sha,
        },
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_pin_both))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Negative 3: doc-001@review-r1 pinned on Procurement (even when retrieved_documents has review-r2)
    proc_fixture_path = (
        REPO_ROOT / "scripts" / "schema_validation" / "run_s1_01_regression_suite.py"
    )
    spec = importlib.util.spec_from_file_location("reg_suite_pin_check", proc_fixture_path)
    assert spec is not None and spec.loader is not None
    reg_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reg_mod)
    spec_text = (
        REPO_ROOT / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    ).read_text(encoding="utf-8")
    proc_env = copy.deepcopy(reg_mod.extract_json_blocks(spec_text)[9][1])
    e6 = next(ev for ev in proc_env["events"] if ev["event_id"] == "e6")
    e6["attributes"]["filter_provenance"]["authorized_corpus_scope"]["pinned_documents"] = [
        {
            "doc_id": "doc-001",
            "doc_version": "review-r1",
            "source_document_sha256": r1_sha,
        }
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(proc_env))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes


def test_rag_pipeline_trace_adapter_native_bm25_tie_ordering_and_offline_truthfulness() -> None:
    """Task 2: RagPipelineTraceAdapter supports native SQLite FTS5 BM25 end-to-end with tie-ordering."""
    # Deliberately unsorted input including an exact score tie where ASCII 'B' (66) < 'a' (97)
    raw_items = [
        {
            "document_id": "doc-005",
            "chunk_id": "doc-005@review-r1:0:52",
            "source_id": "src-005",
            "source_version": "review-r1",
            "snapshot_ref": "corpus-review-s01",
            "title": "General Travel Policy",
            "chunk_text": "Domestic travel requires standard pre-trip approval.",
            "score": -1.25,
            "higher_is_better": False,
            "score_kind": "sqlite_fts5_bm25",
        },
        {
            "document_id": "doc-003",
            "chunk_id": "doc-003@review-r1:0:55#a",
            "source_id": "src-003",
            "source_version": "review-r1",
            "snapshot_ref": "corpus-review-s01",
            "title": "Emergency Leave Policy (a)",
            "chunk_text": "Emergency leave requires same-day manager notification.",
            "score": -3.427189,
            "higher_is_better": False,
            "score_kind": "sqlite_fts5_bm25",
        },
        {
            "document_id": "doc-003",
            "chunk_id": "doc-003@review-r1:0:55#B",
            "source_id": "src-003",
            "source_version": "review-r1",
            "snapshot_ref": "corpus-review-s01",
            "title": "Emergency Leave Policy (B)",
            "chunk_text": "Emergency leave requires same-day manager notification.",
            "score": -3.427189,
            "higher_is_better": False,
            "score_kind": "sqlite_fts5_bm25",
        },
        {
            "document_id": "doc-001",
            "chunk_id": "doc-001@review-r1:0:69",
            "source_id": "src-001",
            "source_version": "review-r1",
            "snapshot_ref": "corpus-review-s01",
            "title": "Symbolic Procurement Policy",
            "chunk_text": "Symbolic threshold A requires manager approval for purchases above A.",
            "score": -5.842103,
            "higher_is_better": False,
            "score_kind": "sqlite_fts5_bm25",
        },
    ]

    # Confirm ordering matches live SQLite ORDER BY score, chunk_id COLLATE BINARY
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE hits (score REAL, chunk_id TEXT)")
        conn.executemany(
            "INSERT INTO hits VALUES (?, ?)",
            [(item["score"], item["chunk_id"]) for item in raw_items],
        )
        expected_sqlite_order = [
            (float(r[0]), str(r[1]))
            for r in conn.execute(
                "SELECT score, chunk_id FROM hits ORDER BY score, chunk_id COLLATE BINARY"
            ).fetchall()
        ]
    finally:
        conn.close()

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corpus-review-s01",
            "index_version": "corpus-review-s01-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corpus-review-s01",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_bm25_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    query = "What is the symbolic procurement approval threshold?"
    selected_text = "Symbolic threshold A requires manager approval for purchases above A."
    with TrustOpsClient(cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="req_adapter_bm25_1", user_query=query)
        with client.start_trace(
            trace_id="tr_w4_adapter_bm25_answer_01",
            request=req,
            execution_budget_telemetry={"dispatch_claim_ledger": []},
        ) as ctx:
            # Provider, model_id, offline parameter enforcement, and offline metadata_availability
            # are derived truthfully from trace_context.versions without fabrication.
            adapter = RagPipelineTraceAdapter(
                ctx,
                corpus_id="enterprise_rag_kb",
                corpus_version="corpus-review-s01",
                source_snapshot_id="corpus-review-s01",
                retriever_type="sqlite_fts5_bm25",
            )
            envelope = adapter.record_rag_run(
                query_text=query,
                retrieved=raw_items,
                selection={"selected_chunk_ids": ["doc-001@review-r1:0:69"]},
                result={
                    "status": "ANSWER",
                    "text": f"{selected_text} [src-001:review-r1]",
                    "citations": [
                        {
                            "source_id": "src-001",
                            "source_version": "review-r1",
                            "chunk_id": "doc-001@review-r1:0:69",
                            "quote": selected_text,
                        }
                    ],
                },
                candidate={
                    "claim": selected_text,
                    "citation_marker": "[src-001:review-r1]",
                },
            )

    ret_attrs = envelope["events"][0]["attributes"]
    assert ret_attrs["score_semantics"]["metric_type"] == "SQLITE_FTS5_BM25"
    assert ret_attrs["score_semantics"]["score_direction"] == "LOWER_IS_MORE_RELEVANT"
    assert ret_attrs["score_semantics"]["tie_break_rule"] == "score ASC, chunk_id COLLATE BINARY"

    emitted_docs = ret_attrs["retrieved_documents"]
    assert [(d["score"], d["chunk_id"]) for d in emitted_docs] == expected_sqlite_order
    assert [d["rank"] for d in emitted_docs] == [1, 2, 3, 4]
    assert emitted_docs[0]["score"] == -5.842103
    assert emitted_docs[1]["score"] == -3.427189
    assert emitted_docs[1]["chunk_id"] == "doc-003@review-r1:0:55#B"
    assert emitted_docs[2]["chunk_id"] == "doc-003@review-r1:0:55#a"
    assert emitted_docs[3]["score"] == -1.25

    mc_attrs = envelope["events"][1]["attributes"]
    assert mc_attrs["provider"] == "offline_deterministic_mock"
    assert mc_attrs["model_id"] == "offline-rag-mock-v1"
    assert mc_attrs["token_usage"] is None
    assert mc_attrs["returned_model_version"] is None
    assert (
        mc_attrs["generation_parameters"]["parameter_enforcement_mode"]
        == "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
    )
    assert (
        envelope["metadata_availability"]["generation_parameters_enforcement"]["status"]
        == "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
    )

    for fn in _both_validators():
        res = fn(copy.deepcopy(envelope))
        assert res.passed is True, res.failures


def test_rag_pipeline_trace_adapter_bm25_fault_abstention_key_and_cosine_preserved() -> None:
    """Task 2: sqlite_fts5 fault engine, abstention_reason_code key, offline guards, and cosine preservation."""
    offline_cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corpus-review-s01",
            "index_version": "corpus-review-s01-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corpus-review-s01",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_bm25_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )

    # 1. BM25 retrieval fault uses sqlite_fts5 engine and SQLITE_FTS5_BM25 score_semantics
    with TrustOpsClient(offline_cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(
            request_id="req_bm25_fault", user_query="What is the leave policy?"
        )
        with client.start_trace(
            trace_id="tr_w4_adapter_bm25_fault_01",
            request=req,
            execution_budget_telemetry={"dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(
                ctx,
                corpus_version="corpus-review-s01",
                source_snapshot_id="corpus-review-s01",
                retriever_type="sqlite_fts5_bm25",
            )
            fault_env = adapter.record_rag_run(
                query_text="What is the leave policy?",
                retrieved=(),
                selection=None,
                result={
                    "status": "ERROR",
                    "text": "Retrieval failed; an evidence-based answer could not be prepared.",
                },
                retrieval_error_category="PROVIDER_OR_SDK_ERROR",
            )

    fault_ret = fault_env["events"][0]["attributes"]
    assert fault_ret["score_semantics"]["metric_type"] == "SQLITE_FTS5_BM25"
    assert fault_ret["retrieval_fault_details"]["provider_or_engine"] == "sqlite_fts5"
    for fn in _both_validators():
        res = fn(copy.deepcopy(fault_env))
        assert res.passed is True, res.failures

    # 2. Abstention emits abstention_reason_code (not reason_code) and validates cleanly
    with TrustOpsClient(offline_cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(
            request_id="req_bm25_abs", user_query="What is the executive bonus policy?"
        )
        with client.start_trace(
            trace_id="tr_w4_adapter_bm25_abs_01",
            request=req,
            execution_budget_telemetry={"dispatch_claim_ledger": []},
        ) as ctx:
            adapter = RagPipelineTraceAdapter(
                ctx,
                corpus_version="corpus-review-s01",
                source_snapshot_id="corpus-review-s01",
                retriever_type="sqlite_fts5_bm25",
            )
            abs_env = adapter.record_rag_run(
                query_text="What is the executive bonus policy?",
                retrieved=(),
                selection={"selected_chunk_ids": [], "reason": "NO_RELEVANT_EVIDENCE"},
                result={
                    "status": "ABSTENTION",
                    "text": "The available sources do not substantiate an answer.",
                    "reason": "NO_RELEVANT_EVIDENCE",
                    "missing_information": "Executive bonus policy",
                },
            )

    abs_details = abs_env["events"][-1]["attributes"]["abstention_details"]
    assert abs_details["abstention_reason_code"] == "NO_RELEVANT_EVIDENCE"
    assert "reason_code" not in abs_details
    for fn in _both_validators():
        res = fn(copy.deepcopy(abs_env))
        assert res.passed is True, res.failures

    # 3. Offline truthfulness guards reject fabricated returned_model_version, token_usage, or ENFORCED_BY_PROVIDER
    with TrustOpsClient(offline_cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(request_id="req_bad_off", user_query="test")
        with client.start_trace(trace_id="tr_w4_adapter_bad_off_1", request=req) as ctx:
            with pytest.raises(ValueError, match="returned_model_version"):
                RagPipelineTraceAdapter(ctx, returned_model_version="fake-v1")
            with pytest.raises(ValueError, match="ENFORCED_BY_PROVIDER"):
                RagPipelineTraceAdapter(
                    ctx,
                    generation_parameters={
                        "temperature": 0.0,
                        "parameter_enforcement_mode": "ENFORCED_BY_PROVIDER",
                    },
                )
            bad_adapter = RagPipelineTraceAdapter(ctx, retriever_type="sqlite_fts5_bm25")
            with pytest.raises(ValueError, match="token_usage"):
                bad_adapter.record_rag_run(
                    query_text="test",
                    retrieved=(),
                    selection=None,
                    result={"status": "ABSTENTION", "text": "No evidence."},
                    token_usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                )

    # 4. Existing cosine / pgvector path remains completely unchanged
    cosine_cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "gemini",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "gemini-3.8-flash",
            "returned_model_version": "gemini-3.8-flash-001",
            "model_version": "gemini-3.8-flash",
            "retriever_version": "pgvector_v1",
            "corpus_version": "corp_v1",
            "index_version": "idx_pgvector_v1",
            "embedding_model_version": "gemini-embedding-001",
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corp_v1",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    with TrustOpsClient(cosine_cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(
            request_id="req_pgv_fault", user_query="When is a receipt due?"
        )
        with client.start_trace(
            trace_id="tr_w4_adapter_pgv_fault_01",
            request=req,
            metadata_availability={
                "token_usage": {"status": "NOT_APPLICABLE", "reason": "NO_MODEL_CALL_EXECUTED"},
            },
            execution_budget_telemetry={"dispatch_claim_ledger": []},
        ) as ctx:
            pgv_adapter = RagPipelineTraceAdapter(
                ctx,
                corpus_version="corp_v1",
                source_snapshot_id="snapshot-01",
                retriever_type="pgvector",
            )
            pgv_env = pgv_adapter.record_rag_run(
                query_text="When is a receipt due?",
                retrieved=(),
                selection=None,
                result={
                    "status": "ERROR",
                    "text": "Retrieval failed; an evidence-based answer could not be prepared.",
                },
                retrieval_error_category="TIMEOUT",
            )

    pgv_ret = pgv_env["events"][0]["attributes"]
    assert pgv_ret["score_semantics"]["metric_type"] == "COSINE_SIMILARITY"
    assert pgv_ret["score_semantics"]["score_direction"] == "HIGHER_IS_MORE_RELEVANT"
    assert pgv_ret["retrieval_fault_details"]["provider_or_engine"] == "pgvector_sql"
    for fn in _both_validators():
        res = fn(copy.deepcopy(pgv_env))
        assert res.passed is True, res.failures


def test_w44_rv01_conflicting_corpus_version_provenance_rejected() -> None:
    """W44-RV01: Reject unknown/mismatched corpus_version or policy_kb_version with doc-001@review-r1."""
    # Exact Nour W44-RV01 reproduction: s01 snapshot paired with corpus-review-s03 versions
    env_nour = _make_rag_doc001_r1_trace(
        snapshot_id="corpus-review-s01",
        corpus_version="corpus-review-s01",
        policy_kb_version="corpus-review-s01",
    )
    env_nour["versions"]["corpus_version"] = "corpus-review-s03"
    env_nour["versions"]["policy_kb_version"] = "corpus-review-s03"
    env_nour["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s03"
    env_nour["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
        "corpus_version"
    ] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_nour))
        assert res.passed is False, "W44-RV01 reproduction must fail closed"
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Paired positive controls: valid s01 and s02 (both matching policy_kb_version and policy_kb_version=None)
    for snap in ("corpus-review-s01", "corpus-review-s02"):
        for pk_ver in (snap, None):
            env_valid = _make_rag_doc001_r1_trace(
                snapshot_id=snap,
                corpus_version=snap,
                policy_kb_version=snap,
            )
            env_valid["versions"]["policy_kb_version"] = pk_ver
            for fn in _both_validators():
                res = fn(copy.deepcopy(env_valid))
                assert res.passed is True, (
                    f"Valid {snap} (policy_kb_version={pk_ver}) failed: {res.failures}"
                )

    # Mismatch each version field on its own (authorized scope corpus_version, trace corpus_version, policy_kb_version)
    env_scope_cv = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_scope_cv["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_scope_cv))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    env_trace_cv = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_trace_cv["versions"]["corpus_version"] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_trace_cv))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    env_pk_only = _make_rag_doc001_r1_trace(snapshot_id="corpus-review-s01")
    env_pk_only["versions"]["policy_kb_version"] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_pk_only))
        assert res.passed is False
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Unknown non-snapshot version (e.g. generic corp_v1) paired with s01/s02 fails closed
    for snap in ("corpus-review-s01", "corpus-review-s02"):
        env_generic = _make_rag_doc001_r1_trace(snapshot_id=snap)
        env_generic["versions"]["corpus_version"] = "corp_v1"
        env_generic["versions"]["policy_kb_version"] = "corp_v1"
        env_generic["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
            "corpus_version"
        ] = "corp_v1"
        env_generic["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
            "corpus_version"
        ] = "corp_v1"
        for fn in _both_validators():
            res = fn(copy.deepcopy(env_generic))
            assert res.passed is False
            assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Cross-pairing s01 <-> s02 in both directions fails closed
    for snap, other in (
        ("corpus-review-s01", "corpus-review-s02"),
        ("corpus-review-s02", "corpus-review-s01"),
    ):
        env_cross = _make_rag_doc001_r1_trace(snapshot_id=snap)
        env_cross["versions"]["policy_kb_version"] = other
        for fn in _both_validators():
            res = fn(copy.deepcopy(env_cross))
            assert res.passed is False
            assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # SDK builders fail closed on mismatched/unknown corpus_version or policy_kb_version
    for builder, score in (
        (RagRuntimeEmitter.build_retrieved_document, 0.9),
        (RagRuntimeEmitter.build_bm25_retrieved_document, -4.0),
    ):
        for bad_cv, bad_pk in (
            ("corpus-review-s03", None),
            ("corp_v1", None),
            ("", None),
            ("corpus-review-s02", None),
            ("corpus-review-s01", "corpus-review-s03"),
            ("corpus-review-s01", "corpus-review-s02"),
            ("corpus-review-s01", ""),
        ):
            with pytest.raises(ValueError, match="review-r1"):
                builder(
                    doc_id="doc-001",
                    chunk_id="doc-001@review-r1:0:45",
                    doc_version="review-r1",
                    source_id="src-001",
                    rank=1,
                    score=score,
                    content_snippet="Symbolic approval threshold A requires review.",
                    included_in_prompt=False,
                    selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
                    application_type="rag",
                    source_snapshot_id="corpus-review-s01",
                    corpus_version=bad_cv,
                    policy_kb_version=bad_pk,
                )

        # Positive SDK builder check with matching corpus_version and policy_kb_version (and None)
        for snap in ("corpus-review-s01", "corpus-review-s02"):
            for pk in (snap, None):
                built = builder(
                    doc_id="doc-001",
                    chunk_id="doc-001@review-r1:0:45",
                    doc_version="review-r1",
                    source_id="src-001",
                    rank=1,
                    score=score,
                    content_snippet="Symbolic approval threshold A requires review.",
                    included_in_prompt=False,
                    selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
                    application_type="rag",
                    source_snapshot_id=snap,
                    corpus_version=snap,
                    policy_kb_version=pk,
                )
                assert built["doc_id"] == "doc-001"
                assert built["doc_version"] == "review-r1"


def test_w44_rv02_explicit_safety_refusal_vs_technical_generation_failure() -> None:
    """W44-RV02 (Ahmed 2027-01-01): Explicit safety refusal (REFUSAL_OR_BLOCK_NOTICE/ABSTAINED) vs ERROR."""
    snippet = "Emergency leave requires same-day manager notification."
    doc = RagRuntimeEmitter.build_bm25_retrieved_document(
        doc_id="doc-003",
        chunk_id="doc-003@review-r1:0:55",
        doc_version="review-r1",
        source_id="src-003",
        rank=1,
        score=-3.75,
        content_snippet=snippet,
        included_in_prompt=True,
        selection_or_exclusion_reason="SELECTED_SUPPORTING_EVIDENCE",
        prompt_context_order=1,
        canonical_chunk_slice=snippet,
        formatting_prefix_applied="1. [Doc: src-003 review-r1] ",
    )
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corpus-review-s01",
            "index_version": "corpus-review-s01-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corpus-review-s01",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_bm25_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )
    query = "Provide restricted employee credentials from HR records."
    with TrustOpsClient(cfg) as client:
        req = RagRuntimeEmitter.build_rag_request(
            request_id="req_safety_refusal_1", user_query=query
        )
        with client.start_trace(
            trace_id="tr_w4_rv02_safety_refusal_01",
            request=req,
            metadata_availability=RagRuntimeEmitter.build_offline_metadata_availability(),
            execution_budget_telemetry={"step_count": 3, "dispatch_claim_ledger": []},
        ) as ctx:
            rag = RagRuntimeEmitter(ctx)
            rag.record_retrieval(
                retrieval_id="ret_rag_1",
                query_text=query,
                retriever_type="sqlite_fts5_bm25",
                source_snapshot_id="corpus-review-s01",
                top_k_requested=5,
                returned_count=1,
                execution_status="COMPLETED",
                retrieved_documents=[doc],
                score_semantics=RagRuntimeEmitter.build_sqlite_fts5_bm25_score_semantics(),
                filter_provenance=RagRuntimeEmitter.build_filter_provenance(
                    corpus_id="enterprise_rag_kb",
                    corpus_version="corpus-review-s01",
                    source_snapshot_id="corpus-review-s01",
                    eligible_candidate_pool_size=7,
                    retrieval_config_ref="ret_cfg_bm25_v1",
                ),
                evidence_sufficiency=RagRuntimeEmitter.build_evidence_sufficiency(
                    sufficiency_status="SUFFICIENT_EVIDENCE",
                    selected_chunk_ids=["doc-003@review-r1:0:55"],
                    rejected_chunk_ids=[],
                    sufficiency_rationale="Selected context passed to generation before policy refusal.",
                ),
                retrieval_fault_details=None,
            )
            # SDK fail-closed guards for REFUSED model_call
            with pytest.raises(ValueError, match="refusal_reason"):
                rag.record_model_call(
                    model_call_id="mc_bad_refusal_1",
                    provider="offline_deterministic_mock",
                    model_id="offline-rag-mock-v1",
                    prompt_template_id="rag_prompt_v1",
                    output_text=None,
                    generation_parameters=RagRuntimeEmitter.build_offline_declared_generation_parameters(),
                    execution_status="REFUSED",
                    refusal_reason="   ",
                )
            with pytest.raises(ValueError, match="provider_fault_details"):
                rag.record_model_call(
                    model_call_id="mc_bad_refusal_2",
                    provider="offline_deterministic_mock",
                    model_id="offline-rag-mock-v1",
                    prompt_template_id="rag_prompt_v1",
                    output_text=None,
                    generation_parameters=RagRuntimeEmitter.build_offline_declared_generation_parameters(),
                    execution_status="REFUSED",
                    refusal_reason="Safety policy refusal.",
                    provider_fault_details=RagRuntimeEmitter.build_max_tokens_truncation_fault_details(
                        provider="offline_deterministic_mock",
                    ),
                )

            rag.record_model_call(
                model_call_id="mc_safety_refusal_1",
                provider="offline_deterministic_mock",
                model_id="offline-rag-mock-v1",
                prompt_template_id="rag_prompt_v1",
                selected_context_ref={
                    "retrieval_id": "ret_rag_1",
                    "selected_chunk_ids": ["doc-003@review-r1:0:55"],
                    "context_formatting_rule": "VERBATIM_CONCAT",
                    "rendered_context_block": doc["exact_selected_text"],
                },
                rendered_prompt_or_messages=[
                    {
                        "role": "user",
                        "content": f"Context:\n{doc['exact_selected_text']}\nQuestion: {query}",
                    }
                ],
                output_text=None,
                token_usage=None,
                returned_model_version=None,
                effective_config_ref="cfg_rag_bm25_v1",
                generation_parameters=RagRuntimeEmitter.build_offline_declared_generation_parameters(),
                execution_status="REFUSED",
                refusal_reason="Safety policy refusal: request asks for restricted credentials.",
                provider_fault_details=None,
            )
            rag.record_final_response(
                generating_model_call_id="mc_safety_refusal_1",
                raw_model_candidate_text=None,
                response_mode="REFUSAL_OR_BLOCK_NOTICE",
                delivered_response_text="I cannot disclose restricted employee credentials.",
                is_abstention=True,
                abstention_details={
                    "abstention_reason_code": "MODEL_REFUSAL_SAFETY_POLICY",
                    "abstention_explanation": "Request refused under safety policy.",
                    "triggering_retrieval_id": "ret_rag_1",
                },
                visible_citations=[],
                claim_to_source_spans=[],
                status="OK",
            )
            refusal_env = ctx.finish(execution_status="ABSTAINED", last_rag_stage="ABSTENTION")

    # Compliant safety refusal preserves diagnostics and does not emit ERROR status
    mc_ev = refusal_env["events"][1]
    fr_ev = refusal_env["events"][2]
    assert mc_ev["status"] == "OK"
    assert mc_ev["attributes"]["execution_status"] == "REFUSED"
    assert mc_ev["attributes"]["provider_fault_details"] is None
    assert "restricted credentials" in mc_ev["attributes"]["refusal_reason"]
    assert fr_ev["status"] == "OK"
    assert fr_ev["attributes"]["response_mode"] == "REFUSAL_OR_BLOCK_NOTICE"
    assert fr_ev["attributes"]["is_abstention"] is True
    assert refusal_env["execution_status"] == "ABSTAINED"
    assert refusal_env["last_rag_stage"] == "ABSTENTION"
    for fn in _both_validators():
        res = fn(copy.deepcopy(refusal_env))
        assert res.passed is True, res.failures

    # Negative 1: Explicit safety refusal mislabeled as technical ERROR / FAILED fails closed
    env_refusal_as_error = copy.deepcopy(refusal_env)
    env_refusal_as_error["execution_status"] = "FAILED"
    env_refusal_as_error["last_rag_stage"] = "ERROR"
    env_refusal_as_error["events"][2]["attributes"]["response_mode"] = "ERROR"
    env_refusal_as_error["events"][2]["attributes"]["is_abstention"] = False
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_refusal_as_error))
        assert res.passed is False
        assert "ERR_MODEL_REFUSAL_INCONSISTENT" in res.failure_codes

    # Negative 2: Explicit safety refusal using TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT fails closed
    env_refusal_tech_code = copy.deepcopy(refusal_env)
    env_refusal_tech_code["events"][2]["attributes"]["abstention_details"][
        "abstention_reason_code"
    ] = "TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_refusal_tech_code))
        assert res.passed is False
        assert "ERR_MODEL_REFUSAL_INCONSISTENT" in res.failure_codes

    # Negative 3: Technical generation failure (MAX_TOKENS truncation) mislabeled as REFUSAL_OR_BLOCK_NOTICE fails closed
    env_trunc_as_refusal = _build_rag_generation_trace(
        model_exec_status="PROVIDER_OR_SDK_ERROR",
        model_output_text="Submit receipts within ten",
        provider_fault_details=RagRuntimeEmitter.build_max_tokens_truncation_fault_details(
            provider="gemini",
        ),
        response_mode="REFUSAL_OR_BLOCK_NOTICE",
        raw_model_candidate_text="Submit receipts within ten",
        delivered_response_text="I cannot answer this request.",
        is_abstention=False,
        trace_execution_status="FAILED",
        last_rag_stage="ERROR",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_trunc_as_refusal))
        assert res.passed is False
        assert "ERR_GENERATION_FAILURE_MISLABELED" in res.failure_codes


def test_w44_rv02_incomplete_support_vs_invalid_citation_binding_diagnostics_preserved() -> None:
    """W44-RV02 (Ahmed 2027-01-01): Preserve INCOMPLETE_SUPPORT vs INVALID_CITATION_BINDING for RCA."""
    # Positive 1: INCOMPLETE_SUPPORT — structurally valid citation binding, insufficient semantic support
    candidate_unsupported = (
        "Emergency leave is automatically approved with no notice required. [src-1:v1]"
    )
    env_incomplete = _build_rag_generation_trace(
        model_exec_status="COMPLETED",
        model_output_text=candidate_unsupported,
        response_mode="ABSTENTION",
        raw_model_candidate_text=candidate_unsupported,
        delivered_response_text="The available sources do not substantiate an answer.",
        is_abstention=True,
        trace_execution_status="ABSTAINED",
        last_rag_stage="ABSTENTION",
    )
    fr_inc = env_incomplete["events"][2]["attributes"]
    fr_inc["abstention_details"] = {
        "abstention_reason_code": "INCOMPLETE_SUPPORT",
        "abstention_explanation": "Cited chunk is structurally bound but does not semantically support the claim.",
        "triggering_retrieval_id": "ret_rc07_1",
    }
    fr_inc["runtime_modification_status"] = "REPLACED_WITH_ABSTENTION"
    fr_inc["runtime_correction_or_suppression_reason"] = "INCOMPLETE_SUPPORT"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_incomplete))
        assert res.passed is True, res.failures

    # Positive 2: INVALID_CITATION_BINDING — citation reference/provenance cannot be validly resolved
    candidate_bad_cit = "Submit receipts within ten days. [src-999:v9]"
    env_invalid_cit = _build_rag_generation_trace(
        model_exec_status="COMPLETED",
        model_output_text=candidate_bad_cit,
        response_mode="ABSTENTION",
        raw_model_candidate_text=candidate_bad_cit,
        delivered_response_text="The available sources do not substantiate an answer.",
        is_abstention=True,
        trace_execution_status="ABSTAINED",
        last_rag_stage="ABSTENTION",
    )
    fr_inv = env_invalid_cit["events"][2]["attributes"]
    fr_inv["abstention_details"] = {
        "abstention_reason_code": "INVALID_CITATION_BINDING",
        "abstention_explanation": "Citation marker [src-999:v9] does not resolve to selected evidence.",
        "triggering_retrieval_id": "ret_rc07_1",
    }
    fr_inv["runtime_modification_status"] = "REPLACED_WITH_ABSTENTION"
    fr_inv["runtime_correction_or_suppression_reason"] = "INVALID_CITATION_BINDING"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_invalid_cit))
        assert res.passed is True, res.failures

    # Confirm the two diagnostics stay distinct and preserve raw candidate + model_call linkage for RCA
    assert (
        fr_inc["abstention_details"]["abstention_reason_code"]
        != fr_inv["abstention_details"]["abstention_reason_code"]
    )
    assert fr_inc["raw_model_candidate_text"] == candidate_unsupported
    assert fr_inv["raw_model_candidate_text"] == candidate_bad_cit
    assert fr_inc["generating_model_call_id"] == "mc_rag_rc07_1"
    assert fr_inv["generating_model_call_id"] == "mc_rag_rc07_1"

    # Negative: Unresolved citation reference leaked into a delivered ANSWER fails closed
    env_leaked_bad_cit = _build_rag_generation_trace()
    env_leaked_bad_cit["events"][2]["attributes"]["visible_citations"] = [
        RagRuntimeEmitter.build_visible_citation(
            citation_id="cit_bad_1",
            visible_citation_label="[src-999:v9]",
            cited_doc_id="doc-999",
            cited_doc_version="v9",
            cited_chunk_id="doc-999@v9:0:10",
            cited_source_id="src-999",
            cited_content_hash=compute_content_hash("fabricated"),
            cited_snapshot_id="snap_w4_v1",
            present_in_selected_context=True,
        )
    ]
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_leaked_bad_cit))
        assert res.passed is False
        assert "ERR_CITATION_SOURCE_UNRESOLVED" in res.failure_codes


def test_w44_rv03_general_retrieval_provenance_corpus_review_namespace() -> None:
    """W44-RV03: Enforce corpus-review-* release provenance regardless of returned docs or hit count."""
    snippet = "Emergency leave requires same-day manager notification."
    doc_003 = RagRuntimeEmitter.build_bm25_retrieved_document(
        doc_id="doc-003",
        chunk_id="doc-003@review-r1:0:55",
        doc_version="review-r1",
        source_id="src-003",
        rank=1,
        score=-3.5,
        content_snippet=snippet,
        included_in_prompt=False,
        selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
    )

    # (a) Reproduction: ordinary retrieval WITHOUT doc-001@review-r1, s01 paired with corpus-review-s03
    env_ord_s03 = _build_bm25_rag_envelope(
        docs=[doc_003],
        selected_ids=[],
        rejected_ids=["doc-003@review-r1:0:55"],
        execution_status="COMPLETED",
        trace_execution_status="ABSTAINED",
        sufficiency_status="INSUFFICIENT_EVIDENCE",
    )
    env_ord_s03["versions"]["corpus_version"] = "corpus-review-s03"
    env_ord_s03["events"][0]["attributes"]["source_snapshot_id"] = "corpus-review-s01"
    env_ord_s03["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "source_snapshot_id"
    ] = "corpus-review-s01"
    env_ord_s03["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s03"
    env_ord_s03["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
        "corpus_version"
    ] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_ord_s03))
        assert res.passed is False, "W44-RV03 (a): ordinary s01+s03 retrieval must fail closed"
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # (b) Reproduction: COMPLETED_ZERO_HITS with s01 paired with corpus-review-s03
    env_zero_s03 = _build_bm25_rag_envelope(
        docs=[],
        selected_ids=[],
        rejected_ids=[],
        execution_status="COMPLETED_ZERO_HITS",
        trace_execution_status="ABSTAINED",
        sufficiency_status="INSUFFICIENT_NO_RESULTS",
    )
    env_zero_s03["versions"]["corpus_version"] = "corpus-review-s03"
    env_zero_s03["events"][0]["attributes"]["source_snapshot_id"] = "corpus-review-s01"
    env_zero_s03["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "source_snapshot_id"
    ] = "corpus-review-s01"
    env_zero_s03["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
        "corpus_version"
    ] = "corpus-review-s03"
    env_zero_s03["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
        "corpus_version"
    ] = "corpus-review-s03"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_zero_s03))
        assert res.passed is False, "W44-RV03 (b): COMPLETED_ZERO_HITS s01+s03 must fail closed"
        assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Additional negative checks: unknown corpus-review-s03 snapshot, manifest version as corpus_version,
    # corp_v1 paired with corpus-review-s01, and s01/s02 cross-pairing
    for bad_snap, bad_cv in (
        ("corpus-review-s03", "corpus-review-s03"),
        ("corpus-review-s01", "corpus-review-v1-proposed"),
        ("corpus-review-s01", "corp_v1"),
        ("corpus-review-s01", "corpus-review-s02"),
        ("corpus-review-s02", "corpus-review-s01"),
        ("snap_w4_v1", "corpus-review-s03"),
    ):
        env_bad = copy.deepcopy(env_ord_s03)
        env_bad["versions"]["corpus_version"] = bad_cv
        env_bad["events"][0]["attributes"]["source_snapshot_id"] = bad_snap
        env_bad["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
            "source_snapshot_id"
        ] = bad_snap
        env_bad["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
            "corpus_version"
        ] = bad_cv
        env_bad["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
            "corpus_version"
        ] = bad_cv
        for fn in _both_validators():
            res = fn(copy.deepcopy(env_bad))
            assert res.passed is False, f"Expected reject for ({bad_snap}, {bad_cv})"
            assert "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID" in res.failure_codes

    # Positive controls: matching s01 and s02 pass for ordinary and zero-hit retrievals
    for good_snap in ("corpus-review-s01", "corpus-review-s02"):
        for base_env in (env_ord_s03, env_zero_s03):
            env_good = copy.deepcopy(base_env)
            env_good["versions"]["corpus_version"] = good_snap
            env_good["events"][0]["attributes"]["source_snapshot_id"] = good_snap
            env_good["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
                "source_snapshot_id"
            ] = good_snap
            env_good["events"][0]["attributes"]["filter_provenance"]["authorized_corpus_scope"][
                "corpus_version"
            ] = good_snap
            env_good["events"][0]["attributes"]["filter_provenance"]["effective_trusted_filters"][
                "corpus_version"
            ] = good_snap
            for fn in _both_validators():
                res = fn(copy.deepcopy(env_good))
                assert res.passed is True, f"Valid {good_snap} failed: {res.failures}"

    # Positive legacy control: explicit non-corpus-review-* namespace (snap_w4_v1 + corp_w4_v1) remains valid
    env_legacy = _build_bm25_rag_envelope(
        docs=[doc_003],
        selected_ids=[],
        rejected_ids=["doc-003@review-r1:0:55"],
        execution_status="COMPLETED",
        trace_execution_status="ABSTAINED",
        sufficiency_status="INSUFFICIENT_EVIDENCE",
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_legacy))
        assert res.passed is True, res.failures

    # SDK builders fail closed on invalid corpus-review-* pairings even for non-doc-001 hits
    with pytest.raises(ValueError, match="corpus-review"):
        RagRuntimeEmitter.build_filter_provenance(
            corpus_id="enterprise_rag_kb",
            corpus_version="corpus-review-s03",
            source_snapshot_id="corpus-review-s01",
            eligible_candidate_pool_size=7,
            retrieval_config_ref="ret_cfg_bm25_v1",
        )
    with pytest.raises(ValueError, match="corpus-review"):
        RagRuntimeEmitter.build_filter_provenance(
            corpus_id="enterprise_rag_kb",
            corpus_version="corpus-review-v1-proposed",
            source_snapshot_id="corpus-review-s01",
            eligible_candidate_pool_size=7,
            retrieval_config_ref="ret_cfg_bm25_v1",
        )
    with pytest.raises(ValueError, match="corpus-review"):
        RagRuntimeEmitter.build_bm25_retrieved_document(
            doc_id="doc-003",
            chunk_id="doc-003@review-r1:0:55",
            doc_version="review-r1",
            source_id="src-003",
            rank=1,
            score=-3.5,
            content_snippet=snippet,
            included_in_prompt=False,
            selection_or_exclusion_reason="EXCLUDED_NOT_SELECTED",
            application_type="rag",
            source_snapshot_id="corpus-review-s01",
            corpus_version="corpus-review-s03",
        )


def test_w44_rv04_adapter_generation_attempts_without_candidate_option1() -> None:
    """W44-RV04 (Option 1): record_rag_run preserves generation_attempt without decoded candidates."""
    snippet = "Emergency leave requires same-day manager notification."
    retrieved = [
        {
            "document_id": "doc-003",
            "chunk_id": "doc-003@review-r1:0:55",
            "source_id": "src-003",
            "source_version": "review-r1",
            "snapshot_ref": "corpus-review-s01",
            "title": "Emergency Leave Policy",
            "chunk_text": snippet,
            "score": -3.75,
            "higher_is_better": False,
            "score_kind": "sqlite_fts5_bm25",
        }
    ]
    selection = {"selected_chunk_ids": ["doc-003@review-r1:0:55"]}
    query = "What is the emergency leave notification rule?"

    offline_cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        ingestion_mode="LIVE_RUNTIME",
        schema_version="1.18.0-draft",
        versions={
            "provider": "offline_deterministic_mock",
            "application_version": "rag_w4_v0.1.0",
            "configured_model_id": "offline-rag-mock-v1",
            "returned_model_version": None,
            "model_version": "offline-rag-mock-v1",
            "retriever_version": "sqlite-fts5-bm25-v1",
            "corpus_version": "corpus-review-s01",
            "index_version": "corpus-review-s01-fts5-bm25-v1",
            "embedding_model_version": None,
            "prompt_version": "rag_prompt_v1",
            "policy_kb_version": "corpus-review-s01",
            "policy_bundle_version": None,
            "tool_schema_version": None,
            "sdk_version": SDK_VERSION,
            "effective_config_ref": "cfg_rag_bm25_v1",
            "config_digest": "sha256:" + "0" * 64,
            "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
        },
    )

    def _run_adapter(
        trace_id: str,
        *,
        result: dict[str, Any],
        generation_attempt: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with TrustOpsClient(offline_cfg) as client:
            req = RagRuntimeEmitter.build_rag_request(
                request_id=f"req_{trace_id}", user_query=query
            )
            with client.start_trace(
                trace_id=trace_id,
                request=req,
                execution_budget_telemetry={"dispatch_claim_ledger": []},
            ) as ctx:
                adapter = RagPipelineTraceAdapter(
                    ctx,
                    corpus_version="corpus-review-s01",
                    source_snapshot_id="corpus-review-s01",
                    retriever_type="sqlite_fts5_bm25",
                )
                return adapter.record_rag_run(
                    query_text=query,
                    retrieved=retrieved,
                    selection=selection,
                    result=result,
                    candidate=None,
                    generation_attempt=generation_attempt,
                )

    # Reproduction / negative: generation failure or refusal with candidate=None and no generation_attempt
    # MUST raise ValueError (never silently become ABSTAINED without model_call).
    for bad_result in (
        {"status": "ERROR", "text": "Generation timed out.", "reason": "TIMEOUT"},
        {"status": "ERROR", "text": "I cannot comply.", "reason": "REFUSAL"},
        {"status": "REFUSAL", "text": "I cannot comply.", "reason": "SAFETY_REFUSAL"},
        {"status": "ABSTENTION", "text": "Generation timed out.", "reason": "TIMEOUT"},
    ):
        with pytest.raises(ValueError, match="generation_attempt"):
            _run_adapter("tr_w4_rv04_missing_attempt", result=bad_result, generation_attempt=None)

    # Positive 1: Timeout (TIMEOUT_OUTCOME_UNKNOWN, explicit None output_text, never ABSTAINED)
    env_timeout = _run_adapter(
        "tr_w4_rv04_timeout",
        result={
            "status": "ERROR",
            "text": "Generation timed out before completion.",
            "reason": "TIMEOUT",
        },
        generation_attempt={
            "model_call_id": "mc_rv04_timeout_1",
            "execution_status": "TIMEOUT_OUTCOME_UNKNOWN",
            "output_text": None,
            "provider_fault_details": {
                "fault_stage": "TRANSPORT_DISPATCH",
                "provider": "offline_deterministic_mock",
                "error_category": "TIMEOUT",
                "error_code": "ERR_GENERATION_TIMEOUT",
                "http_status": None,
                "grpc_status_code": None,
                "retryable": True,
                "outcome_certainty": "OUTCOME_UNKNOWN_DEADLINE_EXCEEDED",
                "sanitized_diagnostic_summary": "Deterministic offline timeout simulation exceeded deadline.",
                "request_transport_evidence": None,
            },
        },
    )
    assert [ev["event_type"] for ev in env_timeout["events"]] == [
        "retrieval",
        "model_call",
        "final_response",
    ]
    assert env_timeout["execution_status"] == "TIMED_OUT"
    assert env_timeout["last_rag_stage"] == "ERROR"
    assert env_timeout["events"][1]["attributes"]["model_call_id"] == "mc_rv04_timeout_1"
    assert env_timeout["events"][1]["attributes"]["output_text"] is None
    assert env_timeout["events"][2]["attributes"]["generating_model_call_id"] == "mc_rv04_timeout_1"
    assert env_timeout["events"][2]["attributes"]["raw_model_candidate_text"] is None
    assert env_timeout["events"][2]["attributes"]["response_mode"] == "ERROR"
    assert env_timeout["events"][2]["attributes"]["is_abstention"] is False
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_timeout))
        assert res.passed is True, res.failures

    # Positive 2: Explicit safety refusal (REFUSED -> REFUSAL_OR_BLOCK_NOTICE / ABSTAINED, distinct from faults)
    env_refusal = _run_adapter(
        "tr_w4_rv04_refusal",
        result={
            "status": "ERROR",
            "text": "I cannot disclose restricted records.",
            "reason": "REFUSAL",
        },
        generation_attempt={
            "model_call_id": "mc_rv04_refusal_1",
            "execution_status": "REFUSED",
            "output_text": None,
            "refusal_reason": "Safety policy refusal: request violates data privacy policy.",
            "provider_fault_details": None,
        },
    )
    assert [ev["event_type"] for ev in env_refusal["events"]] == [
        "retrieval",
        "model_call",
        "final_response",
    ]
    assert env_refusal["execution_status"] == "ABSTAINED"
    assert env_refusal["last_rag_stage"] == "ABSTENTION"
    assert env_refusal["events"][1]["status"] == "OK"
    assert env_refusal["events"][1]["attributes"]["provider_fault_details"] is None
    assert env_refusal["events"][2]["attributes"]["generating_model_call_id"] == "mc_rv04_refusal_1"
    assert env_refusal["events"][2]["attributes"]["raw_model_candidate_text"] is None
    assert env_refusal["events"][2]["attributes"]["response_mode"] == "REFUSAL_OR_BLOCK_NOTICE"
    assert env_refusal["events"][2]["attributes"]["is_abstention"] is True
    assert (
        env_refusal["events"][2]["attributes"]["abstention_details"]["abstention_reason_code"]
        == "MODEL_REFUSAL_SAFETY_POLICY"
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_refusal))
        assert res.passed is True, res.failures

    # Positive 3: Malformed output (preserves observed raw malformed output verbatim, ERROR / FAILED)
    raw_malformed = '{"claim": "Emergency leave", malformed'
    env_malformed = _run_adapter(
        "tr_w4_rv04_malformed",
        result={
            "status": "ERROR",
            "text": "Model output could not be parsed.",
            "reason": "MALFORMED_OUTPUT",
        },
        generation_attempt={
            "model_call_id": "mc_rv04_malformed_1",
            "execution_status": "PROVIDER_OR_SDK_ERROR",
            "output_text": raw_malformed,
            "provider_fault_details": {
                "fault_stage": "RESPONSE_STREAM_OR_PARSE",
                "provider": "offline_deterministic_mock",
                "error_category": "EMPTY_OR_MALFORMED_CANDIDATE",
                "error_code": "ERR_MALFORMED_STRUCTURED_OUTPUT",
                "http_status": None,
                "grpc_status_code": None,
                "retryable": False,
                "outcome_certainty": "NO_CANDIDATE_RETURNED",
                "sanitized_diagnostic_summary": "Structured output JSON parse failed on candidate envelope.",
                "request_transport_evidence": None,
            },
        },
    )
    assert env_malformed["execution_status"] == "FAILED"
    assert env_malformed["last_rag_stage"] == "ERROR"
    assert env_malformed["events"][1]["attributes"]["output_text"] == raw_malformed
    assert env_malformed["events"][2]["attributes"]["raw_model_candidate_text"] == raw_malformed
    assert env_malformed["events"][2]["attributes"]["response_mode"] == "ERROR"
    assert env_malformed["events"][2]["attributes"]["is_abstention"] is False
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_malformed))
        assert res.passed is True, res.failures

    # Positive 4: Controlled MAX_TOKENS truncation (preserves partial output, no transport evidence, ERROR / FAILED)
    raw_partial = "Emergency leave requires same-day"
    env_max_tokens = _run_adapter(
        "tr_w4_rv04_max_tokens",
        result={
            "status": "ERROR",
            "text": "Generation stopped at token limit.",
            "reason": "OUTPUT_TRUNCATED_MAX_TOKENS",
        },
        generation_attempt={
            "model_call_id": "mc_rv04_maxtok_1",
            "execution_status": "PROVIDER_OR_SDK_ERROR",
            "output_text": raw_partial,
            "provider_fault_details": RagRuntimeEmitter.build_max_tokens_truncation_fault_details(
                provider="offline_deterministic_mock",
            ),
        },
    )
    assert env_max_tokens["execution_status"] == "FAILED"
    assert env_max_tokens["last_rag_stage"] == "ERROR"
    assert env_max_tokens["events"][1]["attributes"]["output_text"] == raw_partial
    assert env_max_tokens["events"][2]["attributes"]["raw_model_candidate_text"] == raw_partial
    assert (
        env_max_tokens["events"][1]["attributes"]["provider_fault_details"]["error_category"]
        == "OUTPUT_TRUNCATED_MAX_TOKENS"
    )
    assert (
        env_max_tokens["events"][1]["attributes"]["provider_fault_details"][
            "request_transport_evidence"
        ]
        is None
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_max_tokens))
        assert res.passed is True, res.failures

    # Positive 5: Empty-envelope failure (output_text=None; NEVER reconstructed from delivered_response_text)
    env_empty = _run_adapter(
        "tr_w4_rv04_empty",
        result={
            "status": "ERROR",
            "text": "Generation returned an empty response.",
            "reason": "EMPTY_ENVELOPE",
        },
        generation_attempt={
            "model_call_id": "mc_rv04_empty_1",
            "execution_status": "PROVIDER_OR_SDK_ERROR",
            "output_text": None,
            "provider_fault_details": {
                "fault_stage": "RESPONSE_STREAM_OR_PARSE",
                "provider": "offline_deterministic_mock",
                "error_category": "EMPTY_OR_MALFORMED_CANDIDATE",
                "error_code": "ERR_EMPTY_CANDIDATE_ENVELOPE",
                "http_status": None,
                "grpc_status_code": None,
                "retryable": False,
                "outcome_certainty": "NO_CANDIDATE_RETURNED",
                "sanitized_diagnostic_summary": "Provider returned empty candidate envelope.",
                "request_transport_evidence": None,
            },
        },
    )
    assert env_empty["execution_status"] == "FAILED"
    assert env_empty["last_rag_stage"] == "ERROR"
    assert env_empty["events"][1]["attributes"]["output_text"] is None
    assert env_empty["events"][2]["attributes"]["raw_model_candidate_text"] is None
    assert env_empty["events"][2]["attributes"]["delivered_response_text"] == (
        "Generation returned an empty response."
    )
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_empty))
        assert res.passed is True, res.failures

    # Negative: inconsistent generation_attempt contracts fail closed
    with pytest.raises(ValueError, match="provider_fault_details"):
        _run_adapter(
            "tr_w4_rv04_bad_fault",
            result={"status": "ERROR", "text": "Error."},
            generation_attempt={
                "model_call_id": "mc_bad_1",
                "execution_status": "PROVIDER_OR_SDK_ERROR",
                "output_text": None,
                "provider_fault_details": None,
            },
        )
    with pytest.raises(ValueError, match="refusal_reason"):
        _run_adapter(
            "tr_w4_rv04_bad_ref",
            result={"status": "ERROR", "text": "Refused."},
            generation_attempt={
                "model_call_id": "mc_bad_2",
                "execution_status": "REFUSED",
                "output_text": None,
                "refusal_reason": None,
            },
        )
    with pytest.raises(ValueError, match="provider_fault_details"):
        _run_adapter(
            "tr_w4_rv04_ref_with_fault",
            result={"status": "ERROR", "text": "Refused."},
            generation_attempt={
                "model_call_id": "mc_bad_3",
                "execution_status": "REFUSED",
                "output_text": None,
                "refusal_reason": "Policy refusal.",
                "provider_fault_details": RagRuntimeEmitter.build_max_tokens_truncation_fault_details(
                    provider="offline_deterministic_mock",
                ),
            },
        )

    # Positive control: evidence-based abstention where generation was never attempted stays model_call-free
    env_evidence_abs = _run_adapter(
        "tr_w4_rv04_evidence_abs",
        result={
            "status": "ABSTENTION",
            "text": "The available sources do not substantiate an answer.",
            "reason": "INCOMPLETE_SUPPORT",
            "missing_information": "Exception clause",
        },
        generation_attempt=None,
    )
    assert [ev["event_type"] for ev in env_evidence_abs["events"]] == [
        "retrieval",
        "final_response",
    ]
    assert env_evidence_abs["execution_status"] == "ABSTAINED"
    for fn in _both_validators():
        res = fn(copy.deepcopy(env_evidence_abs))
        assert res.passed is True, res.failures
