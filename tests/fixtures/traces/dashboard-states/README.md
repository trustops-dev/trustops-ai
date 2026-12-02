# Dashboard state fixtures

Synthetic traces used by the Trace Explorer browser tests and the stub API
(`tests/e2e/support/stub-api.mjs`). They are derived from the Week 2 canonical
fixtures in `../week2-v1/` and keep the same event shapes.

| File | What it exercises |
|---|---|
| `blocked-approval-bypass.json` | A proposed purchase order blocked by the pre-tool policy gate. No tool ran. |
| `failed-tool-call.json` | An allowed call that ran and returned an error. |
| `incomplete-rag-missing-event.json` | A RAG trace whose `model_call` event (sequence 2) never arrived. |

Together with the successful procurement trace (`01-procurement-success.json`) and the
grounded RAG trace (`03-rag-grounded.json`), they cover proposed, blocked, failed and
successful tool actions.

These are fixtures served by a stub. They are **not** traces produced by a live
application run, so they cannot stand in for the live request-to-dashboard check.
