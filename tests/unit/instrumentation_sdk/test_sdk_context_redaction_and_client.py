"""Unit tests for TrustOps Week 3 Instrumentation SDK context, redaction, exporters, and client."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from trustops_sdk import (
    REDACTED_PLACEHOLDER,
    JsonlTraceExporter,
    OTelSpanMapper,
    ProcurementRuntimeEmitter,
    SdkConfig,
    SpanBuilder,
    TrustOpsClient,
    build_correlation_headers,
    compute_canonical_digest,
    compute_content_hash,
    extract_correlation_headers,
    redact_sensitive_fields,
)


def test_trace_context_sequence_parent_links_versions_and_unavailable_tokens() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        versions={"application_version": "proc_v1.0.0", "configured_model_id": "gemini-3.8-flash"},
    )
    captured_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        if request.url.path == "/api/v1/traces":
            return httpx.Response(
                201,
                json={
                    "status": "CREATED",
                    "trace_id": body["trace_id"],
                    "envelope_sha256": "a" * 64,
                },
            )
        if request.url.path == "/api/v1/policy/check":
            return httpx.Response(
                200,
                json={
                    "check_id": body["check_id"],
                    "check_mode": "STUB_CONTRACT_TEST",
                    "action_verdict": "ALLOW",
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = TrustOpsClient(cfg, transport=transport)
    try:
        with client.start_trace(
            request={
                "request_id": "req_1",
                "request_revision": "rev_1",
                "user_query": "Buy 5 monitors",
            }
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            span = SpanBuilder()
            emitter.record_state_transition(
                state_revision_id="srev_1",
                from_state=None,
                to_state="REQUEST_CAPTURED",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_captured",
            )
            ctx.emit_model_call(
                span=span.finish(latency_ms=42),
                attributes={
                    "model_call_id": "mc_1",
                    "step_purpose": "tool_selection",
                    "provider": "gemini",
                    "model_id": "gemini-3.8-flash",
                    "headers": {
                        "x-goog-api-key": "SECRET_KEY_123",
                        "Authorization": "Bearer secret",
                    },
                },
            )
            ctx.emit_approval(
                attributes={
                    "approval_id": "APR-1",
                    "approval_status": "APPROVED",
                    "decision_record_seq": 1,
                    "superseded_by_approval_id": "SHOULD_BE_STRIPPED_TO_NONE",
                }
            )
            emitter.record_tool_proposal(
                proposal_id="prop_1",
                tool_name="create_purchase_order",
                proposed_arguments={"supplier_id": "SUP-088", "quantity": 5},
                app_state_at_proposal="APPROVED",
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
            )
            policy_res = client.check_pre_tool_policy(
                check_id="chk_1",
                authorization_snapshot={
                    "proposal_id": "prop_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "APPROVED",
                },
            )
            assert policy_res["check_mode"] == "STUB_CONTRACT_TEST"
            emitter.record_policy_check(policy_res)

        submit_res = client.submit_trace(ctx, execution_status="COMPLETED")
        assert submit_res["status"] == "CREATED"
    finally:
        client.close()

    trace_sent = next(p for p in captured_payloads if "events" in p)
    assert trace_sent["versions"]["application_version"] == "proc_v1.0.0"
    assert [ev["sequence_number"] for ev in trace_sent["events"]] == [1, 2, 3, 4, 5]
    assert trace_sent["events"][0]["parent_event_id"] is None
    assert trace_sent["events"][1]["parent_event_id"] == trace_sent["events"][0]["event_id"]
    # Unavailable token usage preserved as None, never fabricated as 0
    assert trace_sent["events"][1]["attributes"]["token_usage"] is None
    # Secrets redacted before transport
    assert (
        trace_sent["events"][1]["attributes"]["headers"]["x-goog-api-key"] == REDACTED_PLACEHOLDER
    )
    assert trace_sent["events"][1]["attributes"]["headers"]["Authorization"] == REDACTED_PLACEHOLDER
    # Stored approval event enforces superseded_by_approval_id = None
    assert trace_sent["events"][2]["attributes"]["superseded_by_approval_id"] is None

    # OTel span mapping
    otel_events = OTelSpanMapper.map_trace(trace_sent)
    assert len(otel_events) == 5
    assert otel_events[1]["gen_ai.system"] == "gemini"
    assert otel_events[1]["gen_ai.usage.input_tokens"] is None
    assert otel_events[4]["trustops.governance.check_mode"] == "STUB_CONTRACT_TEST"


def test_redaction_jsonl_exporter_digests_and_headers(tmp_path: Path) -> None:
    payload = {
        "api_key": "raw-secret",
        "nested": [{"password": "pw", "client_secret": "cs", "access_token": "tok", "ok": "val"}],
    }
    redacted = redact_sensitive_fields(payload)
    assert redacted["api_key"] == REDACTED_PLACEHOLDER
    assert redacted["nested"][0]["password"] == REDACTED_PLACEHOLDER
    assert redacted["nested"][0]["client_secret"] == REDACTED_PLACEHOLDER
    assert redacted["nested"][0]["access_token"] == REDACTED_PLACEHOLDER
    assert redacted["nested"][0]["ok"] == "val"

    jsonl_path = tmp_path / "traces" / "out.jsonl"
    exporter = JsonlTraceExporter(jsonl_path)
    exporter.export_trace({"trace_id": "tr_1", "data": redacted})
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["trace_id"] == "tr_1"

    assert compute_canonical_digest({"b": 1, "a": 2}) == compute_canonical_digest({"a": 2, "b": 1})
    assert compute_content_hash("hello\r\nworld") == compute_content_hash("hello\nworld")

    extracted = extract_correlation_headers({"x-correlation-id": "corr-123"})
    assert extracted["X-Correlation-ID"] == "corr-123"
    built = build_correlation_headers("corr-123", trace_id="tr_1")
    assert built == {"X-Correlation-ID": "corr-123", "X-TrustOps-Trace-ID": "tr_1"}

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="rag-app",
        application_type="rag",
    )
    with pytest.raises(AttributeError):
        cfg.environment = "prod"  # type: ignore[misc]
