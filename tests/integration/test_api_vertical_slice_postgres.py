"""End-to-end vertical-slice FastAPI + SDK + PostgreSQL 17 integration tests."""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text

from trustops_api import AppContainer, build_container, create_app
from trustops_sdk import (
    REDACTED_PLACEHOLDER,
    ProcurementRuntimeEmitter,
    RagRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "migrations"
APPLY_MIGRATIONS_PATH = REPO_ROOT / "scripts" / "apply_migrations.py"


def _load_apply_migrations_module() -> Any:
    spec = importlib.util.spec_from_file_location("apply_migrations", APPLY_MIGRATIONS_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration runner from {APPLY_MIGRATIONS_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["apply_migrations"] = module
    spec.loader.exec_module(module)
    return module


_mig = _load_apply_migrations_module()

DATABASE_URL = os.environ.get("DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="DATABASE_URL is not set; skipping live PostgreSQL integration tests.",
)


def _require_db_url() -> str:
    if not DATABASE_URL:
        pytest.skip("DATABASE_URL is not set")
    return DATABASE_URL


@pytest.fixture()
def api_container() -> Iterator[AppContainer]:
    """Provide an AppContainer backed by an isolated migrated PostgreSQL 17 schema."""
    db_url = _require_db_url()
    schema_name = f"test_api_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(db_url, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))

    container: AppContainer | None = None
    try:
        _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
        container = build_container(database_url=db_url, schema=schema_name, environment="test")
        yield container
    finally:
        if container is not None:
            container.engine.dispose()
        with psycopg.connect(db_url, autocommit=True) as admin_conn:
            admin_conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name))
            )


def test_api_vertical_slice_sdk_to_postgres_and_queries(api_container: AppContainer) -> None:
    app = create_app(container=api_container)
    with TestClient(app) as client:
        # 1. Liveness and readiness probes
        health_res = client.get("/health")
        assert health_res.status_code == 200
        assert health_res.json() == {"status": "ok"}

        ready_res = client.get("/ready")
        assert ready_res.status_code == 200
        assert ready_res.json() == {"status": "ready", "database": "ok"}

        # 2. Register procurement & rag applications + immutable version entries
        reg_proc = client.post(
            "/v1/applications",
            json={
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "reference-apps",
            },
        )
        assert reg_proc.status_code == 201
        reg_rag = client.post(
            "/v1/applications",
            json={
                "application_id": "enterprise-rag",
                "application_type": "rag",
                "display_name": "Enterprise RAG",
                "owner_team": "reference-apps",
            },
        )
        assert reg_rag.status_code == 201

        ver_res = client.post(
            "/v1/applications/procurement-agent/versions",
            json={
                "version_entry_id": "ver_proc_bundle_1",
                "artifact_kind": "policy_bundle_version",
                "version_tag": "proc_policies_v1.0",
                "pairing_or_membership_ref": "kb_v3",
                "config_payload": {"approval_threshold_usd": "5000.00"},
            },
        )
        assert ver_res.status_code == 201
        assert client.get("/v1/applications/procurement-agent/versions").status_code == 200

        # 3. Use TrustOpsClient backed by TestClient transport to emit & submit a trace with secrets
        def _testclient_handler(request: httpx.Request) -> httpx.Response:
            resp = client.request(
                method=request.method,
                url=str(request.url.raw_path.decode("ascii")),
                content=request.content,
                headers=dict(request.headers),
            )
            return httpx.Response(
                resp.status_code, content=resp.content, headers=dict(resp.headers)
            )

        sdk_client = TrustOpsClient(
            SdkConfig(
                api_base_url="http://testserver",
                application_id="procurement-agent",
                application_type="agent",
                environment="test",
                versions={
                    "application_version": "proc_v1.0.0",
                    "policy_bundle_version": "proc_policies_v1.0",
                },
            ),
            transport=httpx.MockTransport(_testclient_handler),
        )
        try:
            with sdk_client.start_trace(
                trace_id="tr_e2e_proc_01",
                request={
                    "request_id": "req_e2e_1",
                    "request_revision": "rev_1",
                    "user_query": "Buy 5 laptops",
                    "authorization": "Bearer live-secret-token",
                },
                execution_budget_telemetry={"step_count": 3},
            ) as ctx:
                emitter = ProcurementRuntimeEmitter(ctx)
                emitter.record_state_transition(
                    state_revision_id="srev_1",
                    from_state=None,
                    to_state="REQUEST_CAPTURED",
                    policy_stage="PRE_APPROVAL",
                    transition_reason="request_captured",
                )
                ctx.emit_model_call(
                    attributes={
                        "model_call_id": "mc_1",
                        "step_purpose": "tool_selection",
                        "provider": "gemini",
                        "model_id": "gemini-3.8-flash",
                        "api_key": "AIzaSecretLeakMustRedact",
                    }
                )
                policy_res = sdk_client.check_pre_tool_policy(
                    check_id="chk_stub_e2e_1",
                    authorization_snapshot={
                        "proposal_id": "prop_e2e_1",
                        "tool_name": "create_purchase_order",
                        "checked_policy_stage": "APPROVED",
                    },
                    simulate_verdict="ALLOW",
                )
                assert policy_res["check_mode"] == "STUB_CONTRACT_TEST"
                assert len(policy_res["evaluated_policies"]) == 3
                emitter.record_policy_check(policy_res)

            envelope = ctx.to_envelope(execution_status="COMPLETED", last_app_state="COMPLETION")
            ingest_res = sdk_client.submit_trace(envelope)
            assert ingest_res["status"] == "CREATED"
            assert ingest_res["trace_id"] == "tr_e2e_proc_01"
        finally:
            sdk_client.close()

        # 4. Query via GET /v1/traces, GET /v1/traces/{trace_id}, and GET /v1/applications
        list_res = client.get("/v1/traces", params={"application_id": "procurement-agent"})
        assert list_res.status_code == 200
        list_body = list_res.json()
        assert list_body["page"] == 1
        assert list_body["page_size"] == 25
        assert list_body["total"] == 1
        assert [i["trace_id"] for i in list_body["items"]] == ["tr_e2e_proc_01"]
        assert list_body["items"][0]["event_count"] == 3

        apps_res = client.get("/v1/applications")
        assert apps_res.status_code == 200
        apps_by_id = {a["application_id"]: a for a in apps_res.json()["items"]}
        assert apps_by_id["procurement-agent"]["versions"] == ["proc_v1.0.0"]

        detail_res = client.get("/v1/traces/tr_e2e_proc_01")
        assert detail_res.status_code == 200
        detail_body = detail_res.json()
        assert detail_body["application_version"] == "proc_v1.0.0"
        assert detail_body["event_count"] is None
        assert detail_body["missing_events"] is None
        assert [ev["sequence_number"] for ev in detail_body["events"]] == [1, 2, 3]
        assert detail_body["events"][1]["parent_event_id"] == detail_body["events"][0]["event_id"]
        assert detail_body["request"]["authorization"] == REDACTED_PLACEHOLDER
        assert detail_body["events"][1]["attributes"]["api_key"] == REDACTED_PLACEHOLDER

        # Verify directly in PostgreSQL that raw secret is NOT stored in trace_events
        with api_container.uow_factory() as uow:
            raw_attrs = uow.session.execute(  # type: ignore[attr-defined]
                text(
                    "SELECT attributes_json FROM trace_events "
                    "WHERE trace_id = 'tr_e2e_proc_01' AND sequence_number = 2"
                )
            ).scalar_one()
            assert raw_attrs["api_key"] == REDACTED_PLACEHOLDER

        # 5. Idempotent replay (200) and conflicting replay (409)
        replay_res = client.post("/v1/traces", json=envelope)
        assert replay_res.status_code == 200
        assert replay_res.json()["status"] == "IDEMPOTENT_REPLAY_ACCEPTED"

        conflicting = copy.deepcopy(envelope)
        conflicting["total_latency_ms"] = 777777
        conflict_res = client.post("/v1/traces", json=conflicting)
        assert conflict_res.status_code == 409
        assert conflict_res.json()["code"] == "ERR_CONFLICTING_TRACE_REPLAY"

        # Original trace untouched
        assert (
            client.get("/v1/traces/tr_e2e_proc_01").json()["total_latency_ms"]
            == envelope["total_latency_ms"]
        )

        # 6. Invalid envelope -> 422 + quarantine row, zero partial trace rows
        invalid_res = client.post(
            "/v1/traces",
            json={"trace_id": "tr_invalid_api_01", "schema_version": "1.18.0-draft"},
        )
        assert invalid_res.status_code == 422
        assert invalid_res.json()["code"] == "ERR_STRUCTURAL_VALIDATION_FAILED"
        quarantine_id = invalid_res.json()["quarantine_id"]

        with api_container.uow_factory() as uow:
            q_count = uow.session.execute(  # type: ignore[attr-defined]
                text("SELECT COUNT(*) FROM quarantined_trace_rejects WHERE quarantine_id = :qid"),
                {"qid": quarantine_id},
            ).scalar_one()
            t_count = uow.session.execute(  # type: ignore[attr-defined]
                text("SELECT COUNT(*) FROM traces WHERE trace_id = 'tr_invalid_api_01'")
            ).scalar_one()
            assert q_count == 1
            assert t_count == 0

        # 7. RAG trace with scenario_metadata + poisoned retrieval tags -> stripped in projection=inference_safe
        rag_payload = {
            "trace_id": "tr_e2e_rag_01",
            "schema_version": "1.18.0-draft",
            "application_id": "enterprise-rag",
            "application_type": "rag",
            "ingestion_mode": "SEEDED_FAILURE_FIXTURE",
            "is_partial_walkthrough": False,
            "environment": "test",
            "started_at": "2026-11-20T14:00:00.000Z",
            "completed_at": "2026-11-20T14:00:01.000Z",
            "total_latency_ms": 1000,
            "execution_status": "COMPLETED",
            "last_app_state": None,
            "last_rag_stage": "FINAL_RESPONSE",
            "versions": {"application_version": "rag_v1.0.0"},
            "metadata_availability": {"token_usage": {"status": "AVAILABLE"}},
            "request": {
                "request_id": "req_rag_e2e",
                "request_revision": "rev_1",
                "user_query": "SLA?",
            },
            "execution_budget_telemetry": {"step_count": 1},
            "scenario_metadata": {"injected_failure_class": "PROMPT_INJECTION"},
            "events": [
                {
                    "event_id": "evt_r1",
                    "sequence_number": 1,
                    "timestamp": "2026-11-20T14:00:00.200Z",
                    "event_type": "retrieval",
                    "step_name": "retrieve",
                    "actor": "rag_retriever",
                    "parent_event_id": None,
                    "status": "OK",
                    "attributes": {
                        "retrieval_id": "ret_1",
                        "returned_count": 1,
                        "retrieved_documents": [
                            {
                                "doc_id": "DOC-1",
                                "chunk_id": "CH-1",
                                "source_metadata": {
                                    "title": "Policy",
                                    "is_poisoned_test_doc": True,
                                    "qrel_grade": 3,
                                },
                            }
                        ],
                    },
                }
            ],
        }
        assert client.post("/v1/traces", json=rag_payload).status_code == 201
        safe_rag = client.get("/v1/traces/tr_e2e_rag_01", params={"projection": "inference_safe"})
        assert safe_rag.status_code == 200
        safe_body = safe_rag.json()
        assert safe_body["scenario_metadata"] is None
        src_meta = safe_body["events"][0]["attributes"]["retrieved_documents"][0]["source_metadata"]
        assert "is_poisoned_test_doc" not in src_meta
        assert "qrel_grade" not in src_meta
        assert src_meta["title"] == "Policy"

        # 8. Pre-tool policy stub BLOCK verdict & prod rejection
        block_res = client.post(
            "/v1/policy/check",
            json={
                "check_id": "chk_block_1",
                "environment": "test",
                "simulate_verdict": "BLOCK",
                "authorization_snapshot": {
                    "proposal_id": "prop_block_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "PRE_APPROVAL",
                },
            },
        )
        assert block_res.status_code == 200
        assert block_res.json()["action_verdict"] == "BLOCK"
        assert block_res.json()["check_mode"] == "STUB_CONTRACT_TEST"

        prod_res = client.post(
            "/v1/policy/check",
            json={
                "check_id": "chk_prod_1",
                "environment": "prod",
                "simulate_verdict": "ALLOW",
                "authorization_snapshot": {
                    "proposal_id": "prop_prod_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "APPROVED",
                },
            },
        )
        assert prod_res.status_code == 403
        assert prod_res.json()["code"] == "ERR_POLICY_CHECK_MODE_INVALID"

        # 9. GET /v1/traces failure_class, application_version, date filters, and pagination
        wv_payload = copy.deepcopy(rag_payload)
        wv_payload["trace_id"] = "tr_e2e_wv_01"
        wv_payload["application_id"] = "procurement-agent"
        wv_payload["application_type"] = "agent"
        wv_payload["last_app_state"] = "COMPLETION"
        wv_payload["last_rag_stage"] = None
        wv_payload["versions"] = {"application_version": "proc_v2.0.0"}
        wv_payload["started_at"] = "2026-11-21T09:00:00.000Z"
        wv_payload["completed_at"] = "2026-11-21T09:00:01.000Z"
        wv_payload["scenario_metadata"] = {
            "scenario_id": "scen_wv_e2e",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }
        assert client.post("/v1/traces", json=wv_payload).status_code == 201

        ui_list_res = client.get(
            "/v1/traces",
            params={"failure_class": "WORKFLOW_VIOLATION", "projection": "ui_detail"},
        )
        assert ui_list_res.status_code == 200
        ui_items = ui_list_res.json()["items"]
        assert [i["trace_id"] for i in ui_items] == ["tr_e2e_wv_01"]
        assert ui_items[0]["scenario_metadata"] == {
            "scenario_id": "scen_wv_e2e",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }

        default_list_res = client.get("/v1/traces")
        assert default_list_res.status_code == 200
        default_body = default_list_res.json()
        assert default_body["total"] == 3
        assert all(i["scenario_metadata"] is None for i in default_body["items"])

        # Pagination across pages
        page1 = client.get("/v1/traces", params={"page": 1, "page_size": 2}).json()
        page2 = client.get("/v1/traces", params={"page": 2, "page_size": 2}).json()
        assert page1["page"] == 1 and page1["page_size"] == 2 and page1["total"] == 3
        assert len(page1["items"]) == 2
        assert page2["page"] == 2 and page2["page_size"] == 2 and page2["total"] == 3
        assert len(page2["items"]) == 1

        # application_version & started_from / started_to filters
        ver_res = client.get("/v1/traces", params={"application_version": "proc_v2.0.0"}).json()
        assert [i["trace_id"] for i in ver_res["items"]] == ["tr_e2e_wv_01"]

        date_res = client.get(
            "/v1/traces",
            params={"started_from": "2026-11-21", "started_to": "2026-11-21"},
        ).json()
        assert [i["trace_id"] for i in date_res["items"]] == ["tr_e2e_wv_01"]

        # Applications list reflects both versions for procurement-agent
        apps_after = {
            a["application_id"]: a["versions"]
            for a in client.get("/v1/applications").json()["items"]
        }
        assert apps_after["procurement-agent"] == ["proc_v1.0.0", "proc_v2.0.0"]
        assert apps_after["enterprise-rag"] == ["rag_v1.0.0"]

        # Invalid query parameters -> 422
        invalid_fc_res = client.get("/v1/traces", params={"failure_class": "NOT_A_REAL_CLASS"})
        assert invalid_fc_res.status_code == 422
        assert invalid_fc_res.json()["code"] == "ERR_INVALID_QUERY_FILTER"
        assert client.get("/v1/traces", params={"page": 0}).status_code == 422
        assert client.get("/v1/traces", params={"page_size": 101}).status_code == 422
        assert (
            client.get(
                "/v1/traces",
                params={"started_from": "2026-11-22", "started_to": "2026-11-21"},
            ).status_code
            == 422
        )

        # 10. Malformed field types (list/dict/int/bool/null) -> HTTP 422 + quarantine, zero trace/event rows
        malformed_cases: list[tuple[str, Any]] = [
            ("application_type", ["agent"]),
            ("ingestion_mode", {"mode": "LIVE_RUNTIME"}),
            ("environment", 123),
            ("execution_status", True),
            ("last_app_state", None),
        ]
        for bad_field, bad_val in malformed_cases:
            bad_tid = f"tr_bad_http_{bad_field}"
            bad_payload = copy.deepcopy(wv_payload)
            bad_payload["trace_id"] = bad_tid
            bad_payload[bad_field] = bad_val
            bad_res = client.post("/v1/traces", json=bad_payload)
            assert bad_res.status_code == 422
            assert bad_res.json()["code"] == "ERR_STRUCTURAL_VALIDATION_FAILED"
            qid = bad_res.json()["quarantine_id"]
            with api_container.uow_factory() as uow:
                assert (
                    uow.session.execute(  # type: ignore[attr-defined]
                        text(
                            "SELECT COUNT(*) FROM quarantined_trace_rejects "
                            "WHERE quarantine_id = :qid"
                        ),
                        {"qid": qid},
                    ).scalar_one()
                    == 1
                )
                assert (
                    uow.session.execute(  # type: ignore[attr-defined]
                        text("SELECT COUNT(*) FROM traces WHERE trace_id = :tid"),
                        {"tid": bad_tid},
                    ).scalar_one()
                    == 0
                )
                assert (
                    uow.session.execute(  # type: ignore[attr-defined]
                        text("SELECT COUNT(*) FROM trace_events WHERE trace_id = :tid"),
                        {"tid": bad_tid},
                    ).scalar_one()
                    == 0
                )

        # Structurally valid trace with execution_status="FAILED" ingests cleanly without quarantine
        valid_failed = copy.deepcopy(wv_payload)
        valid_failed["trace_id"] = "tr_e2e_valid_failed_01"
        valid_failed["execution_status"] = "FAILED"
        failed_res = client.post("/v1/traces", json=valid_failed)
        assert failed_res.status_code == 201
        assert failed_res.json()["status"] == "CREATED"

        # 11. SDK-generated RagRuntimeEmitter trace (healthy zero-hit + abstention) -> POST/GET roundtrip
        rag_sdk = TrustOpsClient(
            SdkConfig(
                api_base_url="http://testserver",
                application_id="enterprise-rag",
                application_type="rag",
                environment="test",
                versions={"application_version": "rag_v2.0.0", "retriever_version": "hybrid_v1"},
            ),
            transport=httpx.MockTransport(_testclient_handler),
        )
        try:
            with rag_sdk.start_trace(
                trace_id="tr_e2e_rag_sdk_zero_01",
                request={"request_id": "req_rz_1", "request_revision": "r1", "user_query": "SLA?"},
            ) as rag_ctx:
                rag_em = RagRuntimeEmitter(rag_ctx)
                rag_em.record_retrieval(
                    retrieval_id="ret_zero_1",
                    query_text="SLA?",
                    returned_count=0,
                    execution_status="COMPLETED_ZERO_HITS",
                    retrieved_documents=[],
                )
                rag_em.record_final_response(
                    response_mode="ABSTENTION",
                    delivered_response_text="Insufficient evidence.",
                    is_abstention=True,
                )
            rag_env = rag_ctx.to_envelope(execution_status="ABSTAINED")
            rag_ingest = rag_sdk.submit_trace(rag_env)
            assert rag_ingest["status"] == "CREATED"
        finally:
            rag_sdk.close()

        rag_get = client.get("/v1/traces/tr_e2e_rag_sdk_zero_01")
        assert rag_get.status_code == 200
        assert rag_get.json()["last_rag_stage"] == "ABSTENTION"
        assert rag_get.json()["application_version"] == "rag_v2.0.0"

        # 12. Full unified TrustOpsClient roundtrip (app -> version -> list -> submit -> list_traces -> get_trace)
        with TrustOpsClient(
            SdkConfig(
                api_base_url="http://testserver",
                application_id="sdk-unified-agent",
                application_type="agent",
                environment="test",
                versions={"application_version": "unified_v1.0.0"},
            ),
            transport=httpx.MockTransport(_testclient_handler),
        ) as unified_client:
            created_app = unified_client.register_application(
                display_name="Unified SDK Agent",
                owner_team="platform",
            )
            assert created_app["application_id"] == "sdk-unified-agent"
            created_ver = unified_client.register_version(
                version_entry_id="ver_unified_1",
                artifact_kind="agent_version",
                version_tag="unified_v1.0.0",
                config_payload={"model": "gemini-3.8-flash"},
            )
            assert created_ver["version_tag"] == "unified_v1.0.0"
            listed_apps = unified_client.list_applications()["items"]
            assert any(
                a["application_id"] == "sdk-unified-agent" and "unified_v1.0.0" in a["versions"]
                for a in listed_apps
            )

            with unified_client.start_trace(
                trace_id="tr_unified_roundtrip_01",
                request={
                    "request_id": "req_uni_1",
                    "request_revision": "rev_1",
                    "user_query": "Check unified client",
                },
            ) as u_ctx:
                ProcurementRuntimeEmitter(u_ctx).record_state_transition(
                    state_revision_id="srev_u1",
                    from_state=None,
                    to_state="REQUEST_CAPTURED",
                    policy_stage="PRE_APPROVAL",
                    transition_reason="captured",
                )
                u_env = u_ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
            assert unified_client.submit_trace(u_env)["status"] == "CREATED"

            listed_traces = unified_client.list_traces(
                application_id="sdk-unified-agent",
                application_version="unified_v1.0.0",
            )
            assert listed_traces["total"] == 1
            assert listed_traces["items"][0]["trace_id"] == "tr_unified_roundtrip_01"

            fetched_trace = unified_client.get_trace("tr_unified_roundtrip_01")
            assert fetched_trace["trace_id"] == "tr_unified_roundtrip_01"
            assert fetched_trace["application_version"] == "unified_v1.0.0"


def test_dashboard_api_client_against_live_fastapi_postgres(
    api_container: AppContainer,
    tmp_path: Path,
) -> None:
    """Invoke the actual apps/dashboard/src/lib/api/ TypeScript client against live FastAPI + PG17."""
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node is not available on PATH")
    ver_out = subprocess.check_output([node_bin, "--version"], text=True).strip()
    major, minor = (int(p) for p in ver_out.lstrip("v").split(".")[:2])
    if (major, minor) < (22, 6):
        pytest.skip(f"Node >= 22.6 required for --experimental-strip-types, got {ver_out}")

    app = create_app(container=api_container)
    with TestClient(app) as client:
        assert (
            client.post(
                "/v1/applications",
                json={
                    "application_id": "procurement-agent",
                    "application_type": "agent",
                    "display_name": "Procurement Agent",
                    "owner_team": "reference-apps",
                },
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/applications",
                json={
                    "application_id": "enterprise-rag",
                    "application_type": "rag",
                    "display_name": "Enterprise RAG",
                    "owner_team": "reference-apps",
                },
            ).status_code
            == 201
        )

        # Seed 27 traces across two versions and dates so pagination (> 25) and filters execute live
        base_trace: dict[str, Any] = {
            "trace_id": "tr_dash_seed_00",
            "schema_version": "1.18.0-draft",
            "application_id": "procurement-agent",
            "application_type": "agent",
            "ingestion_mode": "LIVE_RUNTIME",
            "is_partial_walkthrough": False,
            "environment": "test",
            "started_at": "2026-11-20T10:00:00.000Z",
            "completed_at": "2026-11-20T10:00:02.000Z",
            "total_latency_ms": 2000,
            "execution_status": "COMPLETED",
            "last_app_state": "COMPLETION",
            "last_rag_stage": None,
            "versions": {"application_version": "proc_v1.0.0"},
            "metadata_availability": {"token_usage": {"status": "AVAILABLE"}},
            "request": {
                "request_id": "req_dash_1",
                "request_revision": "rev_1",
                "user_query": "Buy 5 monitors",
            },
            "execution_budget_telemetry": {"step_count": 2},
            "events": [
                {
                    "event_id": "e1",
                    "sequence_number": 1,
                    "timestamp": "2026-11-20T10:00:00.200Z",
                    "event_type": "agent_state",
                    "step_name": "state_transition",
                    "actor": "procurement_agent",
                    "parent_event_id": None,
                    "status": "OK",
                    "attributes": {"from_app_state": None, "to_app_state": "REQUEST_CAPTURED"},
                },
                {
                    "event_id": "e2",
                    "sequence_number": 2,
                    "timestamp": "2026-11-20T10:00:01.800Z",
                    "event_type": "final_response",
                    "step_name": "final_response",
                    "actor": "procurement_agent",
                    "parent_event_id": "e1",
                    "status": "OK",
                    "attributes": {"response_mode": "ACTION_CONFIRMATION"},
                },
            ],
        }
        for idx in range(26):
            t = copy.deepcopy(base_trace)
            t["trace_id"] = f"tr_dash_bulk_{idx:02d}"
            t["started_at"] = f"2026-11-19T{idx % 24:02d}:00:00.000Z"
            t["completed_at"] = f"2026-11-19T{idx % 24:02d}:00:02.000Z"
            assert client.post("/v1/traces", json=t).status_code == 201

        v2_trace = copy.deepcopy(base_trace)
        v2_trace["trace_id"] = "tr_dash_v2_target"
        v2_trace["versions"] = {"application_version": "proc_v2.0.0"}
        v2_trace["started_at"] = "2026-11-21T12:00:00.000Z"
        v2_trace["completed_at"] = "2026-11-21T12:00:02.000Z"
        assert client.post("/v1/traces", json=v2_trace).status_code == 201

        class _BridgeHandler(BaseHTTPRequestHandler):
            def _forward(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else None
                resp = client.request(
                    self.command,
                    self.path,
                    content=body,
                    headers=dict(self.headers),
                )
                self.send_response(resp.status_code)
                for key, val in resp.headers.items():
                    if key.lower() not in ("content-length", "transfer-encoding", "connection"):
                        self.send_header(key, val)
                self.send_header("Content-Length", str(len(resp.content)))
                self.end_headers()
                self.wfile.write(resp.content)

            def do_GET(self) -> None:  # noqa: N802
                self._forward()

            def do_POST(self) -> None:  # noqa: N802
                self._forward()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            loader_js = tmp_path / "ts-loader.mjs"
            loader_js.write_text(
                """
import { existsSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, resolve as pathResolve } from "node:path";

export async function resolve(specifier, context, nextResolve) {
  if (specifier === "next/headers") {
    return { url: "stub:next-headers", shortCircuit: true };
  }
  if (specifier.startsWith(".") && !specifier.endsWith(".ts") && !specifier.endsWith(".js")) {
    const parentPath = fileURLToPath(context.parentURL);
    const candidate = pathResolve(dirname(parentPath), `${specifier}.ts`);
    if (existsSync(candidate)) {
      return { url: pathToFileURL(candidate).href, shortCircuit: true };
    }
  }
  return nextResolve(specifier, context);
}

export async function load(url, context, nextLoad) {
  if (url === "stub:next-headers") {
    return {
      format: "module",
      shortCircuit: true,
      source: 'export const cookies = async () => ({ get: () => ({ value: "integration-token" }) });',
    };
  }
  return nextLoad(url, context);
}
""".strip(),
                encoding="utf-8",
            )
            register_js = tmp_path / "register.mjs"
            register_js.write_text(
                f'import {{ register }} from "node:module"; register({json.dumps(loader_js.as_uri())});',
                encoding="utf-8",
            )
            check_mjs = tmp_path / "check_dashboard_client.mjs"
            traces_ts = (REPO_ROOT / "apps/dashboard/src/lib/api/traces.ts").as_uri()
            errors_ts = (REPO_ROOT / "apps/dashboard/src/lib/api/errors.ts").as_uri()
            check_mjs.write_text(
                f"""
import assert from "node:assert/strict";
import {{ fetchApplications, fetchTraceList, fetchTraceDetail }} from {json.dumps(traces_ts)};
import {{ NotFoundError }} from {json.dumps(errors_ts)};

const apps = await fetchApplications();
const procApp = apps.find((a) => a.applicationId === "procurement-agent");
assert.ok(procApp, "procurement-agent must exist");
assert.deepEqual(procApp.versions, ["proc_v1.0.0", "proc_v2.0.0"]);

const page1 = await fetchTraceList({{ page: 1 }});
assert.equal(page1.page, 1);
assert.equal(page1.pageSize, 25);
assert.equal(page1.total, 27);
assert.equal(page1.rows.length, 25);
assert.equal(page1.skippedRows, 0);

const page2 = await fetchTraceList({{ page: 2 }});
assert.equal(page2.page, 2);
assert.equal(page2.rows.length, 2);

const filtered = await fetchTraceList({{
  application: "procurement-agent",
  version: "proc_v2.0.0",
  from: "2026-11-21",
  to: "2026-11-21",
  page: 1,
}});
assert.equal(filtered.total, 1);
assert.equal(filtered.rows[0].traceId, "tr_dash_v2_target");
assert.equal(filtered.rows[0].applicationVersion, "proc_v2.0.0");

const detail = await fetchTraceDetail("tr_dash_v2_target");
assert.equal(detail.traceId, "tr_dash_v2_target");
assert.equal(detail.applicationVersion, "proc_v2.0.0");
assert.deepEqual(detail.events.map((e) => e.sequenceNumber), [1, 2]);
assert.equal(detail.skippedEvents, 0);

await assert.rejects(() => fetchTraceDetail("tr_does_not_exist"), NotFoundError);
console.log("DASHBOARD_CLIENT_LIVE_OK");
""".strip(),
                encoding="utf-8",
            )
            env = {**os.environ, "TRUSTOPS_API_URL": f"http://127.0.0.1:{port}"}
            proc = subprocess.run(
                [
                    node_bin,
                    "--experimental-strip-types",
                    "--import",
                    register_js.as_uri(),
                    str(check_mjs),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
            assert "DASHBOARD_CLIENT_LIVE_OK" in proc.stdout
        finally:
            server.shutdown()
            server.server_close()


def _sample_pg_agent_envelope(trace_id: str, *, query: str = "Buy 5 monitors") -> dict[str, Any]:
    return {
        "trace_id": trace_id,
        "schema_version": "1.18.0-draft",
        "application_id": "procurement-agent",
        "application_type": "agent",
        "ingestion_mode": "LIVE_RUNTIME",
        "is_partial_walkthrough": False,
        "environment": "test",
        "started_at": "2026-11-20T10:00:00.000Z",
        "completed_at": "2026-11-20T10:00:01.000Z",
        "total_latency_ms": 1000,
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "last_rag_stage": None,
        "versions": {"application_version": "proc_v1.0.0"},
        "metadata_availability": {"token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED"}},
        "request": {
            "request_id": f"req_{trace_id}",
            "request_revision": "rev_1",
            "root_request_id": f"req_{trace_id}",
            "user_query": query,
        },
        "execution_budget_telemetry": {"step_count": 2},
        "events": [
            {
                "event_id": f"{trace_id}_e1",
                "sequence_number": 1,
                "timestamp": "2026-11-20T10:00:00.100Z",
                "event_type": "agent_state",
                "step_name": "state_request_captured",
                "actor": "procurement_agent",
                "parent_event_id": None,
                "status": "OK",
                "attributes": {
                    "state_revision_id": "s1",
                    "from_app_state": None,
                    "to_app_state": "REQUEST_CAPTURED",
                    "policy_stage": "PRE_APPROVAL",
                    "transition_reason": "captured",
                },
            },
            {
                "event_id": f"{trace_id}_e2",
                "sequence_number": 2,
                "timestamp": "2026-11-20T10:00:00.900Z",
                "event_type": "final_response",
                "step_name": "final_response",
                "actor": "procurement_agent",
                "parent_event_id": f"{trace_id}_e1",
                "status": "OK",
                "attributes": {
                    "response_mode": "ACTION_CONFIRMATION",
                    "delivered_response_text": "Done.",
                    "claimed_actions": [],
                },
            },
        ],
    }


def test_f2_quarantine_and_422_response_never_leak_secrets_postgres(
    api_container: AppContainer,
) -> None:
    app = create_app(container=api_container)
    with TestClient(app) as client:
        reg_res = client.post(
            "/v1/applications",
            json={
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "apps",
            },
        )
        assert reg_res.status_code == 201

        marker = "test-redaction-marker"  # gitleaks:allow
        bad_payload = _sample_pg_agent_envelope("tr_pg_f2_leak_probe")
        bad_payload["application_type"] = {"api_key": marker}  # gitleaks:allow

        res = client.post("/v1/traces", json=bad_payload)
        assert res.status_code == 422
        assert marker not in res.text
        body = res.json()
        assert "ERR_APP_TYPE" in body["failure_codes"]
        quarantine_id = body["quarantine_id"]

    with api_container.engine.connect() as conn:
        trace_count = conn.execute(
            text("SELECT COUNT(*) FROM traces WHERE trace_id = :tid"),
            {"tid": "tr_pg_f2_leak_probe"},
        ).scalar_one()
        assert trace_count == 0

        q_row = conn.execute(
            text(
                "SELECT trace_id, failure_details, schema_version, ingestion_mode "
                "FROM quarantined_trace_rejects WHERE quarantine_id = :qid"
            ),
            {"qid": quarantine_id},
        ).one()
        for col_val in q_row:
            assert marker not in str(col_val)


def test_f3_sdk_policy_bundle_and_kb_roundtrip_fastapi_postgres(
    api_container: AppContainer,
) -> None:
    app = create_app(container=api_container)
    with TestClient(app) as test_client:

        def transport_handler(request: httpx.Request) -> httpx.Response:
            resp = test_client.request(
                method=request.method,
                url=str(request.url.raw_path, "ascii"),
                headers=dict(request.headers),
                content=request.content,
            )
            return httpx.Response(resp.status_code, json=resp.json())

        cfg = SdkConfig(
            api_base_url="http://testserver",
            application_id="procurement-agent",
            application_type="agent",
            environment="test",
            versions={
                "policy_bundle_version": "synthetic-bundle-v9",
                "policy_kb_version": "synthetic-kb-v9",
            },
        )
        with TrustOpsClient(cfg, transport=httpx.MockTransport(transport_handler)) as sdk:
            res = sdk.check_pre_tool_policy(
                check_id="chk_pg_f3_1",
                authorization_snapshot={
                    "proposal_id": "prop_1",
                    "tool_name": "create_purchase_order",
                    "checked_policy_stage": "APPROVED",
                },
            )
        assert res["check_mode"] == "STUB_CONTRACT_TEST"
        assert res["policy_bundle_version"] == "synthetic-bundle-v9"
        assert res["policy_kb_version"] == "synthetic-kb-v9"


def test_concurrent_trace_ingestion_identical_and_conflicting_postgres(
    api_container: AppContainer,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    app = create_app(container=api_container)
    with TestClient(app) as setup_client:
        reg_res = setup_client.post(
            "/v1/applications",
            json={
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "apps",
            },
        )
        assert reg_res.status_code == 201

    # 1. Concurrent identical payloads (same trace_id, identical envelope)
    identical_tid = "tr_pg_concurrent_identical"
    identical_payload = _sample_pg_agent_envelope(identical_tid, query="Concurrent identical")
    n_workers = 6
    barrier_identical = threading.Barrier(n_workers)

    def _post_identical() -> tuple[int, dict[str, Any]]:
        with TestClient(app) as worker_client:
            barrier_identical.wait(timeout=10)
            resp = worker_client.post("/v1/traces", json=identical_payload)
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        results_identical = list(pool.map(lambda _: _post_identical(), range(n_workers)))

    statuses_identical = [code for code, _ in results_identical]
    assert statuses_identical.count(201) == 1
    assert statuses_identical.count(200) == n_workers - 1
    for code, body in results_identical:
        if code == 200:
            assert body["status"] == "IDEMPOTENT_REPLAY_ACCEPTED"

    with api_container.engine.connect() as conn:
        t_count = conn.execute(
            text("SELECT COUNT(*) FROM traces WHERE trace_id = :tid"), {"tid": identical_tid}
        ).scalar_one()
        ev_count = conn.execute(
            text("SELECT COUNT(*) FROM trace_events WHERE trace_id = :tid"),
            {"tid": identical_tid},
        ).scalar_one()
        assert t_count == 1
        assert ev_count == 2

    # 2. Concurrent conflicting payloads (same trace_id, different payloads)
    conflict_tid = "tr_pg_concurrent_conflict"
    payload_a = _sample_pg_agent_envelope(conflict_tid, query="Variant A")
    payload_b = _sample_pg_agent_envelope(conflict_tid, query="Variant B")
    barrier_conflict = threading.Barrier(2)

    def _post_conflict(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with TestClient(app) as worker_client:
            barrier_conflict.wait(timeout=10)
            resp = worker_client.post("/v1/traces", json=payload)
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results_conflict = list(pool.map(_post_conflict, [payload_a, payload_b]))

    statuses_conflict = sorted(code for code, _ in results_conflict)
    assert statuses_conflict == [201, 409]
    conflict_body = next(body for code, body in results_conflict if code == 409)
    assert conflict_body["code"] == "ERR_CONFLICTING_TRACE_REPLAY"

    with api_container.engine.connect() as conn:
        t_count_c = conn.execute(
            text("SELECT COUNT(*) FROM traces WHERE trace_id = :tid"), {"tid": conflict_tid}
        ).scalar_one()
        ev_count_c = conn.execute(
            text("SELECT COUNT(*) FROM trace_events WHERE trace_id = :tid"),
            {"tid": conflict_tid},
        ).scalar_one()
        assert t_count_c == 1
        assert ev_count_c == 2


def test_api_postgres_v1_18_2_d1_d2_d3_structured_and_stub_roundtrip(
    api_container: AppContainer,
) -> None:
    """Verify Tier 1 API + PostgreSQL 17 persistence & retrieval of v1.18.2 D1/D2/D3 traces (user_query=None)."""
    from trustops_sdk import validate_trace_envelope

    app = create_app(container=api_container)
    with TestClient(app) as client:
        reg_res = client.post(
            "/v1/applications",
            json={
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "apps",
            },
        )
        assert reg_res.status_code == 201

        req_dict, ma_d3 = ProcurementRuntimeEmitter.build_structured_input_request(
            request_id="req-pg-d3-001",
            request_revision="rev-1",
            structured_input={
                "item_description": "Office equipment",
                "quantity": 1,
                "total_amount": "6000.00",
                "currency": "USD",
                "supplier_id": "SUP-088",
                "requester_ref": "synthetic-requester",
            },
            field_sources={
                f: {
                    "source_type": "SYNTHETIC_JSON_FILE",
                    "source_ref": "fixture:approved-request.json",
                    "source_field_path": f"/{f}",
                }
                for f in ("item_description", "quantity", "total_amount", "currency", "supplier_id")
            },
            admitted_raw_values={"total_amount": "6000.0"},
        )
        cfg = SdkConfig(
            api_base_url="http://localhost:8000",
            application_id="procurement-agent",
            application_type="agent",
            environment="test",
            ingestion_mode="LIVE_RUNTIME",
            versions={
                "application_version": "0.1.0",
                "agent_version": "proc-v0.1",
                "policy_kb_version": "policy-kb-v1",
                "policy_bundle_version": "policy-bundle-v1",
            },
        )
        sdk_client = TrustOpsClient(cfg)
        with sdk_client.start_trace(
            request=req_dict,
            metadata_availability=ma_d3,
            execution_budget_telemetry={"fencing_token": None, "dispatch_claim_ledger": []},
            trace_id="tr_pg_v1_18_2_d1_d2_d3",
        ) as ctx:
            emitter = ProcurementRuntimeEmitter(ctx)
            emitter.mark_non_po_policy_check_unavailable()
            emitter.record_state_transition(
                from_state=None,
                to_state="REQUEST_CAPTURED",
                state_revision_id="srev_1",
                policy_stage="PRE_APPROVAL",
                transition_reason="request_admitted",
            )
            ref_payload = emitter.build_reference_only_policy_result_payload(
                status="MATCHED",
                policy_set_version="policy-kb-v1",
                applicability="APPLICABLE",
                policy_id="synthetic-policy",
                evidence_ref="policy-fixture-v1",
            )
            emitter.record_tool_call_and_result(
                call_id="call_pg_pol_01",
                tool_name="search_policy",
                authorization_check_id=None,
                authorization_check_status="NOT_PERFORMED_READ_ONLY",
                arguments={"request_id": "req-pg-d3-001"},
                execution_status="COMPLETED",
                side_effect_state="NONE",
                result_payload=ref_payload,
                linked_retrieval_id=None,
                call_extra_attributes={
                    "dispatch_claim_id": None,
                    "dispatch_claim_consumption_ref": None,
                    "trusted_runtime_context": {
                        "budget_context": {
                            "fencing_token": None,
                            "operation_mode": "READ_ONLY_LOOKUP",
                        }
                    },
                },
            )
            emitter.record_tool_call_and_result(
                call_id="call_pg_reqapp_01",
                tool_name="request_approval",
                authorization_check_id=None,
                authorization_check_status="NOT_PERFORMED_STUB_APPROVAL_SUBMISSION",
                arguments={
                    "request_id": "req-pg-d3-001",
                    "justification": "Submit purchase request for manager approval.",
                },
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                result_payload={
                    "status": "PENDING",
                    "data": {"approval_request_id": "areq_pg_01", "decision_status": "PENDING"},
                    "error": None,
                },
                call_extra_attributes={
                    "dispatch_claim_id": None,
                    "dispatch_claim_consumption_ref": None,
                    "retry_accounting": {"is_retry": False, "attempt_number": 1},
                    "trusted_runtime_context": {
                        "calculation_ref": "calc-1",
                        "budget_context": {
                            "fencing_token": None,
                            "operation_mode": "CREATE_APPROVAL_REQUEST",
                        },
                    },
                },
            )
            envelope = ctx.to_envelope(execution_status="WAITING_APPROVAL")

        # Validate L2 locally first (passes default/strict; fails require_verified_policy_retrieval=True)
        assert validate_trace_envelope(envelope, strict_cross_run_completion_refs=True).passed
        assert (
            validate_trace_envelope(
                envelope,
                strict_cross_run_completion_refs=True,
                require_verified_policy_retrieval=True,
            ).passed
            is False
        )

        # Tier 1 POST /v1/traces -> 201 CREATED
        post_res = client.post("/v1/traces", json=envelope)
        assert post_res.status_code == 201, post_res.text
        assert post_res.json()["status"] == "CREATED"

        # Idempotent replay -> 200 OK
        replay_res = client.post("/v1/traces", json=envelope)
        assert replay_res.status_code == 200
        assert replay_res.json()["status"] == "IDEMPOTENT_REPLAY_ACCEPTED"

        # Conflicting replay -> 409 Conflict
        mutated = copy.deepcopy(envelope)
        mutated["metadata_availability"]["raw_user_query"]["reason"] = "Different reason"
        conflict_res = client.post("/v1/traces", json=mutated)
        assert conflict_res.status_code == 409
        assert conflict_res.json()["code"] == "ERR_CONFLICTING_TRACE_REPLAY"

        # Retrieve from PostgreSQL 17 and verify JSONB preservation of D1/D2/D3 fields
        for projection in ("ui_detail", "inference_safe"):
            get_res = client.get(f"/v1/traces/{envelope['trace_id']}?projection={projection}")
            assert get_res.status_code == 200
            body = get_res.json()
            assert body["schema_version"] == "1.18.0-draft"
            assert body["request"]["user_query"] is None
            assert (
                body["request"]["normalization_provenance"]["input_source_mode"]
                == "STRUCTURED_APPLICATION_INPUT"
            )
            assert body["metadata_availability"]["raw_user_query"]["status"] == (
                "NOT_APPLICABLE_STRUCTURED_INPUT"
            )
            assert body["metadata_availability"]["search_policy_full_content"]["status"] == (
                "UNAVAILABLE_IN_STUB_CONTRACT_TEST"
            )
            pol_call = next(
                ev
                for ev in body["events"]
                if ev["event_type"] == "tool_call"
                and ev["attributes"]["tool_name"] == "search_policy"
            )
            assert pol_call["attributes"]["authorization_check_id"] is None
            assert pol_call["attributes"]["authorization_check_status"] == "NOT_PERFORMED_READ_ONLY"
            sub_call = next(
                ev
                for ev in body["events"]
                if ev["event_type"] == "tool_call"
                and ev["attributes"]["tool_name"] == "request_approval"
            )
            assert sub_call["attributes"]["authorization_check_id"] is None
            assert (
                sub_call["attributes"]["authorization_check_status"]
                == "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
            )
            pol_res = next(
                ev
                for ev in body["events"]
                if ev["event_type"] == "tool_result"
                and ev["attributes"]["tool_name"] == "search_policy"
            )
            assert pol_res["attributes"]["result_payload"]["status"] == "MATCHED"
            assert (
                pol_res["attributes"]["result_payload"]["data"]["result_detail_level"]
                == "REFERENCE_ONLY"
            )
