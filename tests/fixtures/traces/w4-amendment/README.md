# Week 4 Targeted SDK & Validator Amendment Fixtures (E06 Option A, RC-07, Offline)

Paired positive and negative contract fixtures supporting Mohab's Week 4
targeted SDK and validator amendment (Nour's disposition dated 31 December 2026).

| Fixture | Scope | What it verifies |
| --- | --- | --- |
| `rag-bm25-tie-ordering-pair.json` | E06 Option A | Paired positive & negative SQLite FTS5 BM25 traces proving exact equivalence with `ORDER BY score, chunk_id COLLATE BINARY` (exact native finite negative BM25 scores outside `[-1.0, 1.0]`, ascending score order, and binary ASCII tie-breaking where `"doc-003@review-r1:0:120#B"` precedes `"doc-003@review-r1:0:120#a"`). |
