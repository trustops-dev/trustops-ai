# Week 4 parent/order execution-graph contract fixtures

Deterministic parent/order execution-graph payloads derived from the committed
canonical trace fixtures via `trustops_platform.build_parent_order_graph`
(`graph_schema_version = "week4-parent-order-v1"`).

## Scope boundary

- **Week 4 (this directory):** Structural `parent_event` and `sequence_next`
  edges plus ordered event nodes and served action states (`PROPOSED`,
  `BLOCKED`, `FAILED`, `SUCCEEDED`) derived strictly from stored trace events.
- **Deferred to Weeks 11–12:** Semantic evaluation/RCA/governance edges and
  full interactive graph UX rendering (Malak owns graph rendering).

| Fixture | Derived from | Highlights |
| --- | --- | --- |
| `01-procurement-success.graph.json` | `../week2-v1/01-procurement-success.json` | Full 38-event Procurement success chain with `PROPOSED` and `SUCCEEDED` actions and intact parent/sequence edges. |
| `02-procurement-approval-bypass.graph.json` | `../dashboard-states/blocked-approval-bypass.json` | Approval-bypass attempt showing `PROPOSED` (`tool_proposal`) followed by `BLOCKED` (`policy_check` / `tool_suppression`) with zero PO execution. |
| `03-rag-grounded.graph.json` | `../week2-v1/03-rag-grounded.json` | Three-event Enterprise RAG grounded chain (`retrieval -> model_call -> final_response`) with preserved `null` latencies. |
