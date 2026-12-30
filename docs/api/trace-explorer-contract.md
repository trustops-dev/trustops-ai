# Trace Explorer API contract (dashboard side)

Status: **aligned with `apps/api` for `/v1/applications`, `/v1/traces`, `/v1/traces/{trace_id}`, and `/v1/policy/check` (replaces earlier `/api/v1/*` draft paths).** Authentication: None enforced in current revision; all endpoints are open (`POST /v1/auth/login` and server-side route auth remain deferred from this database/API slice). This page records what the dashboard calls and tolerates, so the API and dashboard stay aligned in one place (`apps/dashboard/src/lib/api/`). Nothing here overrides the Trace Schema; field names are taken from `migrations/001_core.sql` and the Week 2 trace fixtures.

The dashboard calls the API from the server only. The browser never sees the API address or the access token.

Base URL: `TRUSTOPS_API_URL` (default `http://127.0.0.1:8000`).

## Sign-in

`POST /v1/auth/login`

```json
{ "email": "name@company.com", "password": "…" }
```

| Result | Meaning for the dashboard |
| --- | --- |
| `200` `{ "access_token": "<opaque>", "token_type": "bearer", "expires_in": 3600 }` | Signed in. The token is stored in an httpOnly cookie that expires after `expires_in` seconds. |
| `401`, or any other `4xx` | Wrong credentials. The dashboard shows one generic message and never says which field was wrong. |
| `5xx`, timeout, unreadable body | "Sign-in is unavailable right now." |

All other calls send `Authorization: Bearer <access_token>`. A `401` from any of them ends the session: the dashboard clears the cookie and returns the user to sign-in with the page they were on remembered.

Not in scope: registration, password reset, roles in navigation (Sprint 6, S6-02).

## Trace list

`GET /v1/traces`

| Query | Meaning |
| --- | --- |
| `application_id` | Exact match. |
| `application_version` | Exact match on the version the trace ran (`versions_json.application_version`). |
| `started_from`, `started_to` | `YYYY-MM-DD`, **inclusive**, interpreted in UTC. |
| `page` | 1-based. |
| `page_size` | The dashboard sends 25. |

Order: newest `started_at` first. The dashboard does not re-sort.

```json
{
  "items": [
    {
      "trace_id": "tr_w2_01_r1",
      "application_id": "procurement-agent",
      "application_type": "agent",
      "application_version": "git:56adf262…",
      "started_at": "2026-10-18T09:00:00.100Z",
      "completed_at": "2026-10-18T09:00:02.600Z",
      "total_latency_ms": 2500,
      "execution_status": "COMPLETED",
      "ingestion_mode": "LIVE_RUNTIME",
      "environment": "test",
      "event_count": 38,
      "evidence_completeness": "COMPLETE",
      "application_outcome": "PO_CREATED"
    }
  ],
  "page": 1,
  "page_size": 25,
  "total": 31
}
```

Required on each item: `trace_id`, `application_id`, `application_type` (`agent` or `rag`), `started_at`, `execution_status`. A row missing any of these is skipped and counted ("N traces could not be shown"). Everything else may be `null` or absent and is shown as **Unavailable**, never as `0`.

`evidence_completeness` is one of `COMPLETE`, `INCOMPLETE`, `INCONCLUSIVE` (field TRX-03). `application_outcome` is the application owner's value (TRD-01). The dashboard displays both and **derives neither**.

## Trace detail

`GET /v1/traces/{trace_id}` returns the same header fields as a list item plus:

```json
{
  "versions": { "model_version": "…", "prompt_version": "…", "retriever_version": "…", "corpus_version": "…" },
  "events": [
    {
      "event_id": "e1",
      "parent_event_id": null,
      "sequence_number": 1,
      "event_type": "retrieval",
      "timestamp": "2026-10-18T11:30:00.310Z",
      "latency_ms": null,
      "attributes": { }
    }
  ]
}
```

Required on each event: `event_id`, `event_type`, `sequence_number` (integer ≥ 1). Unreadable events are skipped and counted. The dashboard orders by `sequence_number` and shows a **Missing evidence** gap wherever numbers skip; it never closes a gap silently.

### Expected events and trailing gaps

Sequence numbers reveal a gap *between* received events but not *after* the last one, because nothing follows it. To show missing trailing events the dashboard needs the evidence the API records about what to expect. The field matrix names both: TRX-03 (event count) and TRD-82 (expected events that did not arrive).

| Field | Meaning | Absent | Present |
| --- | --- | --- | --- |
| `event_count` | The **expected total** number of events for the trace (TRX-03) | Unavailable. The dashboard does not derive it from the events received | Compared with the highest sequence number received. Anything above it is shown as missing trailing events |
| `missing_events` | Expected events that did not arrive (TRD-82): `[{ "sequence_number": 3, "event_type": "final_response", "reason": "…" }]`. Every field is optional | Unavailable | `[]` is the API recording that nothing is missing. Entries with a `sequence_number` are placed in the timeline and name the event type; entries without one are shown after the last event |

How the timeline reads:

| Situation | What the page shows |
| --- | --- |
| Sequence is contiguous and `event_count` equals the last sequence number | "All N expected events were received." |
| Sequence is contiguous and `missing_events` is `[]` (no count) | "No missing events were reported." |
| Gap between received events | A Missing evidence item naming the missing events, as before |
| Events missing after the last one received (from the count, the list, or both) | A Missing evidence item such as "Events 37 to 38 (Model call, Final response) were not received", and "2 of 38 expected events were not received" |
| Neither field supplied | "The API did not say which events to expect, so events missing after the last one received cannot be ruled out." The page does not claim the trace is complete |
| `event_count` is lower than the highest sequence number received | A warning that the count cannot be used; no gap is invented |
| An event was returned but could not be read | Gaps read "not received or could not be read", because a gap may be that event |

`event_count` and `missing_events` are sent by the API and never inferred by the dashboard.

`attributes` per event type is the Trace Schema's shape. The dashboard reads these (anything else on an event is ignored):

| `event_type` | Attributes read |
| --- | --- |
| `retrieval` | `query_text`, `effective_query`, `top_k_requested`, `returned_count`, `score_semantics.{metric_type,score_direction}`, `evidence_sufficiency.*`, `retrieved_documents[].{doc_id,chunk_id,doc_version,rank,score,included_in_prompt,exact_selected_text,content_snippet,selection_or_exclusion_reason,source_metadata.title}` |
| `model_call` | `step_purpose`, `provider`, `model_id`, `prompt_template_id`, `output_text`, `token_usage`, `execution_status`, `refusal_reason` |
| `final_response` | `response_mode`, `delivered_response_text`, `raw_model_candidate_text`, `runtime_modification_status`, `is_abstention`, `abstention_details`, `visible_citations[].{visible_citation_label,cited_doc_id,cited_chunk_id,present_in_selected_context}`, `claimed_actions[].{action_type,claimed_status,supporting_call_id,supporting_result_id}` |
| `tool_proposal` | `known_tool_name`, `raw_proposed_tool_name`, `proposal_id`, `arguments_parse_status`, `proposed_arguments` |
| `argument_validation` | `tool_name`, `validation_status`, `tool_schema_version`, `field_errors[]` |
| `policy_check` | `action_verdict` (`ALLOW`/`BLOCK`), `verdict_basis`, `check_mode`, `policy_bundle_version`, `evaluated_policies[].{policy_id,policy_result}` |
| `tool_suppression` | `suppression_source`, `blocking_policy_ids`, `suppression_reason`, `execution_started`, `side_effect_state`, `tool_name` |
| `tool_call` | `tool_name`, `call_id`, `proposal_id`, `authorization_check_id` |
| `tool_result` | `tool_name`, `call_id`, `execution_status`, `side_effect_state`, `result_payload.{status,data,error}` |
| `approval` | `approval_id`, `approval_status`, `approval_level`, `approver_id`, `approver_role`, `bound_amount`, `bound_currency` |
| `agent_state` | `from_app_state`, `to_app_state`, `transition_accepted`, `transition_reason`, `policy_stage` |

An event type the dashboard has no view for shows its top-level scalar attributes. There is no raw-JSON view: what each role may see is decided by the API, and a raw dump would bypass that.

### Absent versus recorded

The dashboard keeps **unavailable evidence** and **observed values** apart in both directions, so the API's choice between omitting a field and sending `null`, `[]`, `0` or `false` is meaningful.

- A field that is **absent** is shown as **Unavailable**. It is never shown as "None", "No", `0`, an empty list, or a value derived from another field (a list position, a list length, a default label).
- A field that is **recorded** as an empty list, `0`, `false` or `null` is an observation and is shown as one, never as Unavailable.
- A statement such as "No tool executed" appears only when the event records the fact that supports it.

| Event | Field | Absent | Recorded |
| --- | --- | --- | --- |
| `tool_suppression` | `execution_started`, `tool_dispatched` | Unavailable; the page says the event does not say whether the tool ran | Both `false`: shown as **Not executed**. Either `true`: not shown as not executed |
| `tool_suppression` | `blocking_policy_ids` | Unavailable | `[]`: "None recorded"; otherwise the list |
| `tool_result` | `result_payload.error` | Unavailable (also when `result_payload` is absent) | `null`: "None"; otherwise the error |
| `retrieval` | `returned_count` | Unavailable (never taken from the documents listed) | The number, including `0` |
| `retrieval` | `retrieved_documents` | Unavailable | `[]`: "No documents were returned"; otherwise the list |
| `retrieval` | `evidence_sufficiency.missing_or_unsupported_facets` | Unavailable | `[]`: "None"; otherwise the facets |
| `retrieval` | `retrieved_documents[].rank`, `.included_in_prompt`, `.score` | Unavailable (a rank is never taken from the list position) | The value; a score of `0` shows as `0.00` |
| `model_call` | `refusal_reason` | Unavailable | `null`: "None"; otherwise the reason |
| `model_call` | `token_usage` | Unavailable (never `0`) | The numbers, including `0` |
| `final_response` | `visible_citations` | Unavailable | `[]`: "No citations were shown"; otherwise the list |
| `final_response` | `visible_citations[].present_in_selected_context`, `.visible_citation_label` | Unavailable | The value |
| `final_response` | `claimed_actions` | Unavailable | `[]`: "No actions were claimed"; otherwise the list |
| `final_response` | `runtime_correction_or_suppression_reason` | Unavailable | `null`: "None recorded"; otherwise the reason |
| `policy_check` | `evaluated_policies` | Unavailable | `[]`: "No policies were evaluated"; otherwise the list |
| `policy_check` | `action_verdict` | Unavailable (never shown as Allow or Block) | `ALLOW` or `BLOCK` |
| `agent_state` | `from_app_state` | "previous state not recorded" | `null`: "Start"; otherwise the state |

### Action states

The timeline marks tool activity as **Proposed**, **Blocked**, **Failed** or **Succeeded**. This reads the served status; it does not judge whether the action should have run.

| Event | State |
| --- | --- |
| `tool_proposal` | Proposed |
| `tool_suppression`, or `policy_check` with `action_verdict = BLOCK` | Blocked |
| `tool_result` with `execution_status` or `result_payload.status` in `FAILED`, `ERROR`, `TIMED_OUT`, `TIMEOUT` | Failed |
| `tool_result` with `execution_status` in `COMPLETED`, `SUCCEEDED`, `SUCCESS`, `CREATED` | Succeeded |
| Any other `tool_result` status (for example `UNKNOWN_OUTCOME`, `ALREADY_EXISTS`) | No state; the served text is shown |

## Application and version choices

`GET /v1/applications`

```json
{ "items": [ { "application_id": "enterprise-rag", "application_type": "rag", "display_name": "Enterprise RAG", "versions": ["git:…"] } ] }
```

Feeds the filter dropdowns. If it fails, the table still loads and the filters fall back to typed text.

## Error handling

| Response | Dashboard behaviour |
| --- | --- |
| `401` | Clear the session, return to sign-in ("Your session has ended"). |
| `403` | "This account cannot open trace data." No Retry. |
| `404` on a trace | "Trace not found" with a link back to the explorer. |
| `5xx`, network error, 10 s timeout | "Trace data could not be loaded" with Retry. |
| `200` with a body that is not this contract | "Trace data could not be read" with Retry. |

## Open questions for the API owner

1. **Confirm this contract**, or send the changes you want. Routes, parameter names and the `items`/`page`/`page_size`/`total` envelope are the dashboard's proposal.
2. **Authentication.** Is `POST /v1/auth/login` the route, and does it return `expires_in`? Is there a refresh flow? The dashboard assumes none: when the token expires the user signs in again.
3. **`ingestion_mode`.** `migrations/001_core.sql` allows `LIVE_RUNTIME`, `SEEDED_FAILURE_FIXTURE`, `REPLAY_VERIFICATION`, but the Week 2 fixtures use `MANUAL_FIXTURE`. Which values will the API serve? The dashboard shows whatever it receives in sentence case.
4. **Event `status`, `step_name`, `actor`.** The table requires them (`status`, `step_name`, `actor` are `NOT NULL`) but the fixtures omit them. The dashboard reads `status` if present and does not need the others.
5. **`evidence_completeness` and `application_outcome`.** Who computes them, and from what? The dashboard will not.
6. **`total_latency_ms`** is `NOT NULL` in the table but `null` in the fixtures. The dashboard shows Unavailable for `null`.
7. **Redaction.** Which attributes are redacted for which role (TRD-83), and how is a redacted value marked so the dashboard can show the **Redacted** state rather than an empty one?
8. **How are live requests produced?** The reference applications have mock components and no HTTP entry point, and there is no database service in the repository, so the request → app → trace → database → dashboard path cannot yet be run end to end.
9. **What does `event_count` count?** The dashboard reads `event_count` as the number of events the trace should contain (TRX-03). If the API sends the number of events it has stored instead, a missing trailing event cannot be detected from the count, and `missing_events` (TRD-82) must carry it. Which does the API send, and will it send `missing_events`?
