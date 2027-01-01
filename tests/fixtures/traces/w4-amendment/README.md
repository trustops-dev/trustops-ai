# Week 4 Targeted SDK & Validator Amendment Fixtures (`v1.18.4-draft` / Validator `1.15.0`)

Paired positive and negative contract fixtures supporting Mohab's Week 4
targeted SDK and validator amendment (Nour's disposition dated 31 December 2026
and Mohab's decisions 1A, 2A, 3A).

| Fixture | Scope | What it verifies |
| --- | --- | --- |
| `rag-bm25-tie-ordering-pair.json` | E06 Option A | Paired positive & negative SQLite FTS5 BM25 traces proving exact equivalence with `ORDER BY score, chunk_id COLLATE BINARY` (exact native finite negative BM25 scores outside `[-1.0, 1.0]`, ascending score order, and binary ASCII tie-breaking where `"doc-003@review-r1:0:90#B"` precedes `"doc-003@review-r1:0:90#a"`). |
| `rag-rc07-max-tokens-and-failures-pair.json` | RC-07 + Decision 1A | Paired positive & negative controlled `MAX_TOKENS` truncation traces verifying `OUTPUT_TRUNCATED_MAX_TOKENS` + `PARTIAL_OUTPUT_TRUNCATED`, preserved partial `output_text` / `raw_model_candidate_text`, `request_transport_evidence: null`, `ERROR` outcome, and rejection of fabricated transport evidence or `PARTIAL_STREAM_DISCARDED`. |
| `rag-offline-execution-and-policy-pair.json` | Offline + Decision 2A + OD-06/OD-16 | Paired positive & negative offline deterministic mock RAG traces verifying `offline_deterministic_mock`, `DECLARED_ONLY_NOT_ENFORCED_BY_MOCK`, explicit unavailable metadata, `NOT_APPLICABLE_RAG_WORKFLOW`, and rejection of RAG `policy_check` events. |
