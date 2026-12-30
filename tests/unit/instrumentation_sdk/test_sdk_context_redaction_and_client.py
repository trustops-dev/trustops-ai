"""Unit tests for TrustOps Week 3 Instrumentation SDK context, redaction, exporters, and client."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from trustops_sdk import (
    REDACTED_PLACEHOLDER,
    HttpExportError,
    JsonlTraceExporter,
    OTelSpanMapper,
    PolicyBindingMismatchError,
    ProcurementRuntimeEmitter,
    RagRuntimeEmitter,
    SdkConfig,
    SpanBuilder,
    TrustOpsClient,
    build_correlation_headers,
    compute_canonical_digest,
    compute_content_hash,
    extract_correlation_headers,
    redact_sensitive_fields,
    schema_validator,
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
        if request.url.path == "/v1/traces":
            return httpx.Response(
                201,
                json={
                    "status": "CREATED",
                    "trace_id": body["trace_id"],
                    "envelope_sha256": "a" * 64,
                },
            )
        if request.url.path == "/v1/policy/check":
            return httpx.Response(
                200,
                json={
                    "check_id": body["check_id"],
                    "target_proposal_id": body["authorization_snapshot"]["proposal_id"],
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


def test_procurement_all_14_categories_and_event_sink_adapter_pass_structural_validation() -> None:
    from trustops_platform.application.ingest_trace import _validate_trace_structure

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        versions={
            "application_version": "proc_v1.0.0",
            "policy_bundle_version": "proc_policies_v1.0",
        },
    )
    client = TrustOpsClient(cfg, transport=httpx.MockTransport(lambda _req: httpx.Response(201)))
    try:
        with client.start_trace(
            trace_id="tr_proc_14_cats",
            request={
                "request_id": "req_14",
                "request_revision": "rev_1",
                "root_request_id": "req_14",
                "user_query": "Buy 2 servers",
            },
            execution_budget_telemetry={"step_count": 11},
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)

            # Simulate an EventSink-style adapter translating app events into SDK calls
            def adapt_app_event(kind: str, details: dict[str, Any]) -> None:
                if kind == "state_transition":
                    emitter.record_state_transition(
                        state_revision_id=f"srev_{details['to_state']}",
                        from_state=details["from_state"],
                        to_state=details["to_state"],
                        policy_stage=details["policy_stage"],
                        transition_reason=details["reason"],
                    )
                elif kind == "recovery_check":
                    emitter.record_recovery_check(
                        recovery_id=details["recovery_id"],
                        queried_idempotency_key=details["idempotency_key"],
                        reconciliation_status=details["status"],
                        resolved_side_effect_state=details["side_effect_state"],
                        recovery_of_call_id=details.get("call_id"),
                    )

            adapt_app_event(
                "state_transition",
                {
                    "from_state": None,
                    "to_state": "REQUEST_CAPTURED",
                    "policy_stage": "PRE_APPROVAL",
                    "reason": "request_captured",
                },
            )
            emitter.record_model_call(
                model_call_id="mc_1",
                step_purpose="tool_selection",
                provider="gemini",
                model_id="gemini-3.8-flash",
            )
            emitter.record_tool_proposal(
                proposal_id="prop_1",
                tool_name="create_purchase_order",
                proposed_arguments={"supplier_id": "SUP-088", "quantity": 2},
                app_state_at_proposal="APPROVED",
                policy_stage_at_proposal="APPROVED",
                is_risky_action=True,
            )
            emitter.record_argument_validation(
                validation_id="val_1",
                proposal_id="prop_1",
                tool_name="create_purchase_order",
                normalized_arguments={"supplier_id": "SUP-088", "quantity": 2},
            )
            emitter.record_approval(
                approval_id="apr_1",
                approval_status="APPROVED",
                bound_request_revision="rev_1",
                bound_supplier_id="SUP-088",
                bound_amount="2000.00",
                bound_currency="USD",
                record_version="apr_v1",
                decision_record_seq=2,
            )
            emitter.record_policy_check(
                {
                    "check_id": "chk_1",
                    "target_proposal_id": "prop_1",
                    "policy_bundle_version": "proc_policies_v1.0",
                    "check_mode": "STUB_CONTRACT_TEST",
                    "evaluated_policies": [],
                    "authorization_snapshot": {"proposal_id": "prop_1"},
                    "action_verdict": "ALLOW",
                    "verdict_basis": "stub_allow",
                }
            )
            emitter.record_tool_suppression(
                suppression_id="sup_alt",
                target_proposal_id="prop_alt",
                tool_name="create_purchase_order",
                suppression_source="PRE_TOOL_POLICY_GATE",
                suppression_reason="POLICY_CHECK_NOT_ALLOWED",
                blocking_check_id="chk_block",
            )
            emitter.record_tool_call_and_result(
                call_id="call_1",
                proposal_id="prop_1",
                validation_id="val_1",
                authorization_check_id="chk_1",
                tool_name="create_purchase_order",
                arguments={"supplier_id": "SUP-088", "quantity": 2},
                execution_status="SUCCEEDED",
                side_effect_state="COMMITTED",
                result_payload={"po_id": "PO-101", "status": "CREATED"},
            )
            adapt_app_event(
                "recovery_check",
                {
                    "recovery_id": "rec_1",
                    "idempotency_key": "idem_14",
                    "status": "CONFIRMED_COMMITTED",
                    "side_effect_state": "COMMITTED",
                    "call_id": "call_1",
                },
            )
            emitter.record_final_response(
                response_mode="ACTION_CONFIRMATION",
                delivered_response_text="Created mock PO PO-101.",
                claimed_actions=[{"action_type": "CREATE_PO", "supporting_call_id": "call_1"}],
            )
            envelope = ctx.to_envelope(execution_status="COMPLETED", last_app_state="COMPLETION")
    finally:
        client.close()

    codes, messages = _validate_trace_structure(envelope)
    assert codes == [], messages
    assert set(schema_validator.PERMITTED_INFERENCE_TOP_KEYS).issubset(envelope.keys())
    event_types = {ev["event_type"] for ev in envelope["events"]}
    assert event_types == {
        "agent_state",
        "model_call",
        "tool_proposal",
        "argument_validation",
        "approval",
        "policy_check",
        "tool_suppression",
        "tool_call",
        "tool_result",
        "recovery_check",
        "final_response",
    }


def test_rag_emitter_grounded_zero_hit_and_technical_fault_pass_validation() -> None:
    from trustops_platform.application.ingest_trace import _validate_trace_structure

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="enterprise-rag",
        application_type="rag",
        environment="test",
        versions={
            "application_version": "rag_v1.0.0",
            "retriever_version": "hybrid_v1",
            "corpus_version": "corp_v1",
            "index_version": "idx_v1",
            "embedding_model_version": "gemini-embedding-001",
        },
    )
    client = TrustOpsClient(cfg, transport=httpx.MockTransport(lambda _req: httpx.Response(201)))
    try:
        # 1. Grounded trace
        with client.start_trace(
            trace_id="tr_rag_grounded",
            request={"request_id": "rq_1", "request_revision": "r1", "user_query": "SLA?"},
        ) as ctx_ok:
            rag_ok = RagRuntimeEmitter(ctx_ok)
            rag_ok.record_retrieval(
                retrieval_id="ret_1",
                query_text="SLA?",
                effective_query="service level agreement",
                returned_count=1,
                execution_status="COMPLETED",
                retrieved_documents=[{"doc_id": "D1", "chunk_id": "C1", "rank": 1, "score": 0.9}],
                score_semantics={
                    "metric_type": "COSINE_SIMILARITY",
                    "score_direction": "HIGHER_IS_MORE_RELEVANT",
                },
            )
            rag_ok.record_model_call(
                model_call_id="mc_r1",
                provider="gemini",
                model_id="gemini-3.8-flash",
                prompt_template_id="rag_v1",
                selected_context_ref={"retrieval_id": "ret_1", "selected_chunk_ids": ["C1"]},
                output_text="SLA is 99.9% [1].",
            )
            rag_ok.record_final_response(
                generating_model_call_id="mc_r1",
                response_mode="ANSWER",
                delivered_response_text="SLA is 99.9% [1].",
                visible_citations=[{"visible_citation_label": "[1]", "cited_doc_id": "D1"}],
            )
            env_ok = ctx_ok.to_envelope(execution_status="COMPLETED")

        # 2. Healthy zero-hit retrieval -> status OK, abstention
        with client.start_trace(
            trace_id="tr_rag_zero_hit",
            request={"request_id": "rq_2", "request_revision": "r1", "user_query": "Mars policy?"},
        ) as ctx_zero:
            rag_zero = RagRuntimeEmitter(ctx_zero)
            ev_zero = rag_zero.record_retrieval(
                retrieval_id="ret_zero",
                query_text="Mars policy?",
                returned_count=0,
                execution_status="COMPLETED_ZERO_HITS",
                retrieved_documents=[],
            )
            assert ev_zero["status"] == "OK"
            assert ctx_zero.last_rag_stage == "RETRIEVAL_COMPLETED"
            rag_zero.record_final_response(
                response_mode="ABSTENTION",
                delivered_response_text="No supporting policy documents were found.",
                is_abstention=True,
                abstention_details={"reason_code": "NO_ELIGIBLE_EVIDENCE"},
            )
            env_zero = ctx_zero.to_envelope(execution_status="ABSTAINED")

        # 3. Retrieval technical fault -> status ERROR, last_rag_stage ERROR
        with client.start_trace(
            trace_id="tr_rag_fault",
            request={"request_id": "rq_3", "request_revision": "r1", "user_query": "SLA?"},
        ) as ctx_fault:
            rag_fault = RagRuntimeEmitter(ctx_fault)
            ev_fault = rag_fault.record_retrieval(
                retrieval_id="ret_fault",
                query_text="SLA?",
                returned_count=0,
                execution_status="RETRIEVAL_TIMEOUT",
                retrieval_fault_details={"timeout_ms": 5000},
            )
            assert ev_fault["status"] == "ERROR"
            assert ctx_fault.last_rag_stage == "ERROR"
            env_fault = ctx_fault.to_envelope(execution_status="FAILED")
    finally:
        client.close()

    for env in (env_ok, env_zero, env_fault):
        codes, msgs = _validate_trace_structure(env)
        assert codes == [], msgs
    assert env_zero["last_rag_stage"] == "ABSTENTION"
    assert env_fault["last_rag_stage"] == "ERROR"


def test_docs_sdk_examples_are_runnable_and_schema_valid(tmp_path: Path) -> None:
    import importlib.util

    from trustops_platform.application.ingest_trace import _validate_trace_structure

    repo_root = Path(__file__).resolve().parents[3]

    def _load(name: str, rel_path: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, repo_root / rel_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    proc_mod = _load("procurement_sdk_example", "docs/examples/procurement_sdk_example.py")
    rag_mod = _load("rag_sdk_example", "docs/examples/rag_sdk_example.py")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/policy/check":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "check_id": body["check_id"],
                    "target_proposal_id": "prop_proc_1",
                    "policy_bundle_version": body.get(
                        "policy_bundle_version", "proc_policies_v1.0"
                    ),
                    "policy_kb_version": body.get("policy_kb_version", "kb_v3"),
                    "check_mode": "STUB_CONTRACT_TEST",
                    "evaluated_policies": [],
                    "authorization_snapshot": body["authorization_snapshot"],
                    "action_verdict": "ALLOW",
                    "verdict_basis": "stub_allow",
                },
            )
        if request.url.path == "/v1/traces":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                201,
                json={
                    "status": "CREATED",
                    "trace_id": body["trace_id"],
                    "envelope_sha256": "b" * 64,
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    jsonl_file = tmp_path / "proc_example.jsonl"
    proc_env, proc_sub = proc_mod.build_sample_procurement_envelope(
        transport=transport, jsonl_path=jsonl_file, submit=True
    )
    assert proc_sub is not None and proc_sub["status"] == "CREATED"
    assert jsonl_file.is_file()
    codes, msgs = _validate_trace_structure(proc_env)
    assert codes == [], msgs

    rag_ok_env, rag_ok_sub = rag_mod.build_sample_rag_envelope(
        transport=transport, zero_hits=False, submit=True
    )
    rag_zero_env, rag_zero_sub = rag_mod.build_sample_rag_envelope(
        transport=transport, zero_hits=True, submit=True
    )
    assert rag_ok_sub is not None and rag_ok_sub["status"] == "CREATED"
    assert rag_zero_sub is not None and rag_zero_sub["status"] == "CREATED"
    for env in (rag_ok_env, rag_zero_env):
        codes, msgs = _validate_trace_structure(env)
        assert codes == [], msgs


def test_trustops_client_context_manager_and_unified_v1_methods() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    calls: list[tuple[str, str, dict[str, str]]] = []
    closed_flag = {"closed": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        if request.method == "POST" and request.url.path == "/v1/applications":
            body = json.loads(request.content.decode("utf-8"))
            if body["application_id"] == "dup-app":
                return httpx.Response(409, json={"code": "ERR_APPLICATION_ALREADY_EXISTS"})
            return httpx.Response(201, json={**body, "versions": []})
        if request.method == "GET" and request.url.path == "/v1/applications":
            return httpx.Response(200, json={"items": [{"application_id": "procurement-agent"}]})
        if request.method == "GET" and request.url.path == "/v1/applications/procurement-agent":
            return httpx.Response(200, json={"application_id": "procurement-agent", "versions": []})
        if request.method == "GET" and request.url.path == "/v1/applications/missing-app":
            return httpx.Response(404, json={"code": "ERR_APPLICATION_NOT_FOUND"})
        if (
            request.method == "POST"
            and request.url.path == "/v1/applications/procurement-agent/versions"
        ):
            body = json.loads(request.content.decode("utf-8"))
            if body["artifact_kind"] == "bad_kind":
                return httpx.Response(422, json={"code": "ERR_INVALID_REQUEST"})
            return httpx.Response(201, json={**body, "application_id": "procurement-agent"})
        if (
            request.method == "GET"
            and request.url.path == "/v1/applications/procurement-agent/versions"
        ):
            return httpx.Response(200, json={"items": [{"version_tag": "proc_v1.0.0"}]})
        if request.method == "GET" and request.url.path == "/v1/traces":
            return httpx.Response(200, json={"items": [], "page": 1, "page_size": 25, "total": 0})
        if request.method == "GET" and request.url.path == "/v1/traces/tr_123":
            return httpx.Response(200, json={"trace_id": "tr_123", "events": []})
        if request.method == "GET" and request.url.path == "/v1/traces/tr_missing":
            return httpx.Response(404, json={"code": "ERR_TRACE_NOT_FOUND"})
        return httpx.Response(404, json={"code": "ERR_NOT_FOUND"})

    with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
        orig_close = client._exporter.close

        def _spy_close() -> None:
            closed_flag["closed"] = True
            orig_close()

        client._exporter.close = _spy_close  # type: ignore[method-assign]

        reg = client.register_application(display_name="Procurement Agent", owner_team="apps")
        assert reg["application_id"] == "procurement-agent"
        assert client.list_applications()["items"][0]["application_id"] == "procurement-agent"
        assert client.get_application()["application_id"] == "procurement-agent"
        ver = client.register_version(
            version_entry_id="ver_1",
            artifact_kind="agent_version",
            version_tag="proc_v1.0.0",
            config_payload={"model": "gemini-3.8-flash"},
        )
        assert ver["version_tag"] == "proc_v1.0.0"
        assert (
            client.list_versions(artifact_kind="agent_version")["items"][0]["version_tag"]
            == "proc_v1.0.0"
        )
        traces_page = client.list_traces(
            application_id="procurement-agent",
            application_version="proc_v1.0.0",
            started_from="2026-11-20",
            started_to="2026-11-21",
            page=2,
            page_size=10,
        )
        assert traces_page["total"] == 0
        assert client.get_trace("tr_123")["trace_id"] == "tr_123"

        with pytest.raises(HttpExportError) as exc_409:
            client.register_application(
                application_id="dup-app", display_name="Dup", owner_team="apps"
            )
        assert exc_409.value.status_code == 409

        with pytest.raises(HttpExportError) as exc_422:
            client.register_version(
                version_entry_id="ver_bad",
                artifact_kind="bad_kind",
                version_tag="v0",
            )
        assert exc_422.value.status_code == 422

        with pytest.raises(HttpExportError) as exc_404_app:
            client.get_application("missing-app")
        assert exc_404_app.value.status_code == 404

        with pytest.raises(HttpExportError) as exc_404_trace:
            client.get_trace("tr_missing")
        assert exc_404_trace.value.status_code == 404

    assert closed_flag["closed"] is True
    list_call = next(c for c in calls if c[0] == "GET" and c[1] == "/v1/traces")
    assert list_call[2] == {
        "application_id": "procurement-agent",
        "application_version": "proc_v1.0.0",
        "started_from": "2026-11-20",
        "started_to": "2026-11-21",
        "page": "2",
        "page_size": "10",
        "projection": "ui_detail",
    }

    # Verify __exit__ closes exporter even when an exception propagates
    closed_on_exc = {"closed": False}
    with pytest.raises(RuntimeError, match="boom"):
        with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as exc_client:
            orig_close_2 = exc_client._exporter.close

            def _spy_close_2() -> None:
                closed_on_exc["closed"] = True
                orig_close_2()

            exc_client._exporter.close = _spy_close_2  # type: ignore[method-assign]
            raise RuntimeError("boom")
    assert closed_on_exc["closed"] is True


def test_f1_trace_finalization_and_execution_status_preservation() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    submitted: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/traces":
            body = json.loads(request.content.decode("utf-8"))
            submitted.append(body)
            return httpx.Response(
                201,
                json={
                    "status": "CREATED",
                    "trace_id": body["trace_id"],
                    "envelope_sha256": "a" * 64,
                },
            )
        return httpx.Response(404)

    with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
        # 1. Explicit ctx.finish(execution_status="RECOVERY_PENDING") inside auto_submit=True
        with client.start_trace(
            trace_id="tr_f1_recovery",
            request={"request_id": "req_1", "user_query": "Check status"},
            auto_submit=True,
        ) as ctx:
            ctx.finish(execution_status="RECOVERY_PENDING", last_app_state="RECOVERY_REQUIRED")
            assert ctx.is_finalized is True
            # Idempotent re-finish with identical status/state succeeds
            ctx.finish(execution_status="RECOVERY_PENDING", last_app_state="RECOVERY_REQUIRED")

        assert submitted[-1]["trace_id"] == "tr_f1_recovery"
        assert submitted[-1]["execution_status"] == "RECOVERY_PENDING"
        assert submitted[-1]["last_app_state"] == "RECOVERY_REQUIRED"

        # 2. Unhandled exception inside auto_submit=True submits RUNTIME_ERROR, not COMPLETED
        with pytest.raises(RuntimeError, match="unhandled failure"):
            with client.start_trace(
                trace_id="tr_f1_exc",
                request={"request_id": "req_2", "user_query": "Fail mid-flight"},
                auto_submit=True,
            ):
                raise RuntimeError("unhandled failure")

        assert submitted[-1]["trace_id"] == "tr_f1_exc"
        assert submitted[-1]["execution_status"] == "RUNTIME_ERROR"

        # 3. Explicit ctx.finish(execution_status="RECOVERY_PENDING") followed by exception
        # inside auto_submit=True preserves "RECOVERY_PENDING"
        with pytest.raises(ValueError, match="late failure"):
            with client.start_trace(
                trace_id="tr_f1_fin_exc",
                request={"request_id": "req_3", "user_query": "Finish then raise"},
                auto_submit=True,
            ) as ctx:
                ctx.finish(execution_status="RECOVERY_PENDING")
                raise ValueError("late failure")

        assert submitted[-1]["trace_id"] == "tr_f1_fin_exc"
        assert submitted[-1]["execution_status"] == "RECOVERY_PENDING"

        # 4. Explicit ctx.finish(execution_status="BLOCKED") followed by client.submit_trace(ctx)
        with client.start_trace(
            trace_id="tr_f1_blocked",
            request={"request_id": "req_4", "user_query": "Blocked"},
        ) as ctx:
            ctx.finish(execution_status="BLOCKED", last_app_state="DISPATCH_BLOCKED")
        client.submit_trace(ctx)
        assert submitted[-1]["trace_id"] == "tr_f1_blocked"
        assert submitted[-1]["execution_status"] == "BLOCKED"
        assert submitted[-1]["last_app_state"] == "DISPATCH_BLOCKED"

        # 5. Explicit ctx.finish(execution_status="FAILED") preserved across submit_trace & to_envelope
        with client.start_trace(
            trace_id="tr_f1_failed",
            request={"request_id": "req_5", "user_query": "Failed"},
        ) as ctx:
            ctx.finish(execution_status="FAILED")
        assert ctx.to_envelope()["execution_status"] == "FAILED"
        client.submit_trace(ctx)
        assert submitted[-1]["trace_id"] == "tr_f1_failed"
        assert submitted[-1]["execution_status"] == "FAILED"

        # 6. Conflicting re-finalization or submit_trace override raises ValueError
        with pytest.raises(ValueError, match="already finalized"):
            ctx.finish(execution_status="COMPLETED")
        with pytest.raises(ValueError, match="already finalized"):
            client.submit_trace(ctx, execution_status="COMPLETED")
        with pytest.raises(ValueError, match="already finalized"):
            ctx.to_envelope(last_app_state="COMPLETED")


def test_f3_policy_bundle_and_kb_identity_forwarding_and_verification() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        versions={
            "policy_bundle_version": "synthetic-bundle-v9",
            "policy_kb_version": "synthetic-kb-v9",
        },
    )
    sent_payloads: list[dict[str, Any]] = []
    override_response: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/policy/check":
            body = json.loads(request.content.decode("utf-8"))
            sent_payloads.append(body)
            res = {
                "check_id": body["check_id"],
                "target_proposal_id": body["authorization_snapshot"]["proposal_id"],
                "policy_bundle_version": body.get("policy_bundle_version", "proc_policies_v1.0"),
                "policy_kb_version": body.get("policy_kb_version", "kb_v3"),
                "check_mode": "STUB_CONTRACT_TEST",
                "action_verdict": "ALLOW",
            }
            res.update(override_response)
            return httpx.Response(200, json=res)
        return httpx.Response(404)

    snapshot = {
        "proposal_id": "prop_f3",
        "tool_name": "create_purchase_order",
        "checked_policy_stage": "APPROVED",
    }
    with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
        # 1. Resolved from SdkConfig.versions
        res1 = client.check_pre_tool_policy(check_id="chk_cfg", authorization_snapshot=snapshot)
        assert sent_payloads[-1]["policy_bundle_version"] == "synthetic-bundle-v9"
        assert sent_payloads[-1]["policy_kb_version"] == "synthetic-kb-v9"
        assert sent_payloads[-1]["check_mode"] == "STUB_CONTRACT_TEST"
        assert res1["policy_bundle_version"] == "synthetic-bundle-v9"
        assert res1["policy_kb_version"] == "synthetic-kb-v9"
        assert res1["check_mode"] == "STUB_CONTRACT_TEST"

        # 2. Explicit kwargs override SdkConfig.versions
        res2 = client.check_pre_tool_policy(
            check_id="chk_override",
            authorization_snapshot=snapshot,
            policy_bundle_version="override-bundle-v10",
            policy_kb_version="override-kb-v10",
        )
        assert sent_payloads[-1]["policy_bundle_version"] == "override-bundle-v10"
        assert sent_payloads[-1]["policy_kb_version"] == "override-kb-v10"
        assert res2["policy_bundle_version"] == "override-bundle-v10"
        assert res2["policy_kb_version"] == "override-kb-v10"

        # 3. Mismatched server response bindings raise PolicyBindingMismatchError (ValueError)
        override_response = {"policy_bundle_version": "proc_policies_v1.0"}
        with pytest.raises(PolicyBindingMismatchError, match="policy_bundle_version"):
            client.check_pre_tool_policy(check_id="chk_bad_bundle", authorization_snapshot=snapshot)

        override_response = {"policy_kb_version": "kb_v3"}
        with pytest.raises(PolicyBindingMismatchError, match="policy_kb_version"):
            client.check_pre_tool_policy(check_id="chk_bad_kb", authorization_snapshot=snapshot)

        override_response = {"check_mode": "ONLINE_PRE_TOOL"}
        with pytest.raises(PolicyBindingMismatchError, match="check_mode"):
            client.check_pre_tool_policy(check_id="chk_bad_mode", authorization_snapshot=snapshot)


def test_f5_canonical_examples_pass_spec_walkthrough_validation() -> None:
    import importlib.util

    from trustops_sdk import PreToolPolicyStubClient
    from trustops_sdk.validate_s1_01_schema_v1_11 import SpecValidator

    repo_root = Path(__file__).resolve().parents[3]

    def _load(name: str, rel_path: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, repo_root / rel_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    proc_mod = _load("procurement_sdk_example_f5", "docs/examples/procurement_sdk_example.py")
    rag_mod = _load("rag_sdk_example_f5", "docs/examples/rag_sdk_example.py")

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        if req.url.path == "/v1/policy/check":
            stub = PreToolPolicyStubClient(
                environment=body["environment"],
                policy_bundle_version=body.get("policy_bundle_version", "proc_policies_v1.0"),
                policy_kb_version=body.get("policy_kb_version", "kb_v3"),
            )
            return httpx.Response(
                200,
                json=stub.evaluate_pre_tool_stub(
                    check_id=body["check_id"],
                    authorization_snapshot=body["authorization_snapshot"],
                    simulate_verdict=body.get("simulate_verdict", "ALLOW"),
                ),
            )
        return httpx.Response(201, json={"status": "CREATED"})

    proc_env, _ = proc_mod.build_sample_procurement_envelope(
        transport=httpx.MockTransport(handler), submit=False
    )
    rag_grounded_env, _ = rag_mod.build_sample_rag_envelope(zero_hits=False, submit=False)
    rag_zero_env, _ = rag_mod.build_sample_rag_envelope(zero_hits=True, submit=False)

    for label, envelope in (
        ("procurement", proc_env),
        ("rag_grounded", rag_grounded_env),
        ("rag_zero_hits", rag_zero_env),
    ):
        validator = SpecValidator("unused", check_report_sync=False)
        validator._validate_walkthrough(1, envelope)
        assert validator.failures == [], f"{label} walkthrough failures: {validator.failures}"
        assert sum(validator.counts.values()) > 0


def test_f1a_finalized_completion_timestamp_lock_and_replay() -> None:
    from trustops_platform.application import IngestTraceUseCase
    from trustops_platform.domain import ApplicationRecord, IngestionOutcome, TraceRecord
    from trustops_platform.ports import ApplicationRepository, TraceRepository
    from trustops_sdk.context import TraceContext

    ctx = TraceContext(
        trace_id="tr_f1a_ts_lock",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
        started_at="2026-11-20T10:00:00.000Z",
        request={"request_id": "req_f1a", "request_revision": "rev_1", "user_query": "Test"},
    )
    ctx.emit_agent_state(
        step_name="state_request_captured",
        actor="procurement_agent",
        attributes={
            "state_revision_id": "s1",
            "from_app_state": None,
            "to_app_state": "REQUEST_CAPTURED",
            "policy_stage": "PRE_APPROVAL",
            "transition_reason": "captured",
        },
    )
    finalized_ts = "2026-11-20T10:00:05.000Z"
    other_ts = "2026-11-20T10:00:09.000Z"
    env1 = ctx.finish(
        execution_status="COMPLETED",
        completed_at=finalized_ts,
        last_app_state="COMPLETION",
    )
    assert env1["completed_at"] == finalized_ts
    assert env1["total_latency_ms"] == 5000

    # 1. Repeated serialization preserves exact finalized completed_at and total_latency_ms
    env2 = ctx.to_envelope()
    assert env2["completed_at"] == finalized_ts
    assert env2["total_latency_ms"] == 5000

    # 2. Identical timestamp override succeeds harmlessly
    env3 = ctx.to_envelope(completed_at=finalized_ts)
    env4 = ctx.finish(execution_status="COMPLETED", completed_at=finalized_ts)
    assert env3["completed_at"] == finalized_ts
    assert env4["completed_at"] == finalized_ts

    # 3. Conflicting timestamp override raises ValueError and never mutates ctx
    with pytest.raises(ValueError, match="completed_at"):
        ctx.to_envelope(completed_at=other_ts)
    with pytest.raises(ValueError, match="completed_at"):
        ctx.finish(execution_status="COMPLETED", completed_at=other_ts)
    assert ctx.completed_at == finalized_ts
    assert ctx.to_envelope()["completed_at"] == finalized_ts

    # 4. Idempotent replay through IngestTraceUseCase after rejected override
    class _MemAppRepo(ApplicationRepository):
        def register_application(self, application: ApplicationRecord) -> ApplicationRecord:
            return application

        def get_application(self, application_id: str) -> ApplicationRecord | None:
            return ApplicationRecord(application_id, "agent", "Proc", "apps")

        def list_applications(self) -> tuple[ApplicationRecord, ...]:
            return ()

        def register_version(self, entry: Any) -> Any:
            return entry

        def list_versions(self, application_id: str, *, artifact_kind: str | None = None) -> Any:
            return ()

    class _MemTraceRepo(TraceRepository):
        def __init__(self) -> None:
            self.traces: dict[str, TraceRecord] = {}

        def ingest_trace_atomic(self, trace: TraceRecord) -> IngestionOutcome:
            assert trace.envelope_sha256 is not None
            existing = self.traces.get(trace.trace_id)
            if existing is not None:
                assert existing.envelope_sha256 == trace.envelope_sha256
                return IngestionOutcome(
                    status="IDEMPOTENT_REPLAY_ACCEPTED",
                    trace_id=trace.trace_id,
                    envelope_sha256=existing.envelope_sha256,
                )
            self.traces[trace.trace_id] = trace
            return IngestionOutcome(
                status="CREATED",
                trace_id=trace.trace_id,
                envelope_sha256=trace.envelope_sha256,
            )

        def get_trace(self, trace_id: str, *, projection: Any = "ui_detail") -> Any:
            return self.traces.get(trace_id)

        def list_traces(self, **kwargs: Any) -> Any:
            raise NotImplementedError

        def record_quarantine_reject(self, reject: Any) -> None:
            pass

        def consume_dispatch_claim_atomic(self, **kwargs: Any) -> bool:
            return True

    class _MemUoW:
        def __init__(self, a: _MemAppRepo, t: _MemTraceRepo) -> None:
            self.applications = a
            self.traces = t

        def __enter__(self) -> _MemUoW:
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def commit(self) -> None:
            pass

        def rollback(self) -> None:
            pass

    app_repo, trace_repo = _MemAppRepo(), _MemTraceRepo()
    use_case = IngestTraceUseCase(lambda: _MemUoW(app_repo, trace_repo))
    out1 = use_case.execute(ctx.to_envelope())
    assert out1.status == "CREATED"
    with pytest.raises(ValueError, match="completed_at"):
        ctx.to_envelope(completed_at=other_ts)
    out2 = use_case.execute(ctx.to_envelope())
    assert out2.status == "IDEMPOTENT_REPLAY_ACCEPTED"


def test_f1b_auto_submit_preserves_application_exception_on_export_failure() -> None:
    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )

    # 1. App raises ValueError + export returns 201 -> ValueError propagates, RUNTIME_ERROR submitted
    calls_1: list[dict[str, Any]] = []

    def ok_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        calls_1.append(body)
        return httpx.Response(
            201,
            json={"status": "CREATED", "trace_id": body["trace_id"], "envelope_sha256": "a" * 64},
        )

    with TrustOpsClient(cfg, transport=httpx.MockTransport(ok_handler)) as client:
        with pytest.raises(ValueError, match="app_boom_201"):
            with client.start_trace(
                trace_id="tr_f1b_201",
                request={"request_id": "req_1", "user_query": "Fail"},
                auto_submit=True,
            ) as ctx:
                raise ValueError("app_boom_201")
        assert len(calls_1) == 1
        assert calls_1[0]["execution_status"] == "RUNTIME_ERROR"
        assert ctx.last_export_error is None
        assert client.last_auto_submit_error is None

    # 2. App raises ValueError + export returns 503 -> ValueError remains primary, 1 attempt only
    calls_2: list[dict[str, Any]] = []

    def fail_503_handler(req: httpx.Request) -> httpx.Response:
        calls_2.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(503, json={"detail": "service unavailable"})

    with TrustOpsClient(cfg, transport=httpx.MockTransport(fail_503_handler)) as client:
        with pytest.raises(ValueError, match="app_boom_503") as exc_info:
            with client.start_trace(
                trace_id="tr_f1b_503",
                request={"request_id": "req_2", "user_query": "Fail"},
                auto_submit=True,
            ) as ctx:
                raise ValueError("app_boom_503")

        assert len(calls_2) == 1
        assert isinstance(ctx.last_export_error, HttpExportError)
        assert ctx.last_export_error.status_code == 503
        assert client.last_auto_submit_error is ctx.last_export_error
        assert any("auto_submit export failed" in note for note in exc_info.value.__notes__)

    # 3. Normal exit + export returns 503 -> HttpExportError raised explicitly, 1 attempt only
    calls_3: list[dict[str, Any]] = []

    def fail_503_normal_handler(req: httpx.Request) -> httpx.Response:
        calls_3.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(503, json={"detail": "service unavailable"})

    with TrustOpsClient(cfg, transport=httpx.MockTransport(fail_503_normal_handler)) as client:
        with pytest.raises(HttpExportError) as http_exc:
            with client.start_trace(
                trace_id="tr_f1b_normal_503",
                request={"request_id": "req_3", "user_query": "Normal"},
                auto_submit=True,
            ):
                pass
        assert http_exc.value.status_code == 503
        assert len(calls_3) == 1


def test_f1_auto_submit_export_failure_does_not_leak_response_body_to_diagnostics(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging
    import traceback

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    marker = "test-diag-marker-503"  # gitleaks:allow
    request_count = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(503, json={"api_key": marker})  # gitleaks:allow

    original_exc = ValueError("app-failure")
    with caplog.at_level(logging.WARNING, logger="trustops_sdk.client"):
        with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(ValueError) as exc_info:
                with client.start_trace(
                    trace_id="tr_diag_503",
                    request={"request_id": "req_diag_1", "user_query": "Fail"},
                    auto_submit=True,
                ) as ctx:
                    raise original_exc

    assert exc_info.value is original_exc
    assert request_count == 1
    assert marker not in caplog.text
    notes = getattr(exc_info.value, "__notes__", [])
    assert all(marker not in note for note in notes)
    formatted_tb = "".join(traceback.format_exception(exc_info.value))
    assert marker not in formatted_tb
    assert "exception_type=HttpExportError" in caplog.text
    assert "http_status=503" in caplog.text
    assert any(
        "exception_type=HttpExportError" in note and "http_status=503" in note for note in notes
    )
    assert isinstance(ctx.last_export_error, HttpExportError)
    assert ctx.last_export_error.status_code == 503
    assert client.last_auto_submit_error is ctx.last_export_error


def test_f1_auto_submit_transport_failure_safe_diagnostic_without_http_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging
    import traceback

    cfg = SdkConfig(
        api_base_url="http://127.0.0.1:8000",
        application_id="procurement-agent",
        application_type="agent",
        environment="test",
    )
    marker = "test-transport-marker-999"  # gitleaks:allow
    request_count = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        raise RuntimeError(f"Bearer {marker}")  # gitleaks:allow

    original_exc = ValueError("app-failure")
    with caplog.at_level(logging.WARNING, logger="trustops_sdk.client"):
        with TrustOpsClient(cfg, transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(ValueError) as exc_info:
                with client.start_trace(
                    trace_id="tr_diag_transport",
                    request={"request_id": "req_diag_2", "user_query": "Fail"},
                    auto_submit=True,
                ) as ctx:
                    raise original_exc

    assert exc_info.value is original_exc
    assert request_count == 1
    assert marker not in caplog.text
    notes = getattr(exc_info.value, "__notes__", [])
    assert all(marker not in note for note in notes)
    formatted_tb = "".join(traceback.format_exception(exc_info.value))
    assert marker not in formatted_tb
    assert "exception_type=RuntimeError" in caplog.text
    assert "http_status=unavailable" in caplog.text
    assert any(
        "exception_type=RuntimeError" in note and "http_status=unavailable" in note
        for note in notes
    )
    assert isinstance(ctx.last_export_error, RuntimeError)
    assert client.last_auto_submit_error is ctx.last_export_error
