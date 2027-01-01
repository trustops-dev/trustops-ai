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

from trustops_sdk import (
    RagRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
    compute_content_hash,
    validate_trace_envelope,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
BM25_TIE_FIXTURE_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "traces" / "w4-amendment" / "rag-bm25-tie-ordering-pair.json"
)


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
                    abstention_details={"reason_code": "INCOMPLETE_SUPPORT"},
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
