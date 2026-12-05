"""End-to-end vertical-slice FastAPI + SDK + PostgreSQL 17 integration tests."""

from __future__ import annotations

import copy
import importlib.util
import os
import sys
import uuid
from collections.abc import Iterator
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
            "/api/v1/applications",
            json={
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "reference-apps",
            },
        )
        assert reg_proc.status_code == 201
        reg_rag = client.post(
            "/api/v1/applications",
            json={
                "application_id": "enterprise-rag",
                "application_type": "rag",
                "display_name": "Enterprise RAG",
                "owner_team": "reference-apps",
            },
        )
        assert reg_rag.status_code == 201

        ver_res = client.post(
            "/api/v1/applications/procurement-agent/versions",
            json={
                "version_entry_id": "ver_proc_bundle_1",
                "artifact_kind": "policy_bundle_version",
                "version_tag": "proc_policies_v1.0",
                "pairing_or_membership_ref": "kb_v3",
                "config_payload": {"approval_threshold_usd": "5000.00"},
            },
        )
        assert ver_res.status_code == 201
        assert client.get("/api/v1/applications/procurement-agent/versions").status_code == 200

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

        # 4. Query via GET /api/v1/traces and GET /api/v1/traces/{trace_id}
        list_res = client.get("/api/v1/traces", params={"application_id": "procurement-agent"})
        assert list_res.status_code == 200
        list_body = list_res.json()
        assert [i["trace_id"] for i in list_body["items"]] == ["tr_e2e_proc_01"]
        assert list_body["items"][0]["event_count"] == 3

        detail_res = client.get("/api/v1/traces/tr_e2e_proc_01")
        assert detail_res.status_code == 200
        detail_body = detail_res.json()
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
        replay_res = client.post("/api/v1/traces", json=envelope)
        assert replay_res.status_code == 200
        assert replay_res.json()["status"] == "IDEMPOTENT_REPLAY_ACCEPTED"

        conflicting = copy.deepcopy(envelope)
        conflicting["total_latency_ms"] = 777777
        conflict_res = client.post("/api/v1/traces", json=conflicting)
        assert conflict_res.status_code == 409
        assert conflict_res.json()["code"] == "ERR_CONFLICTING_TRACE_REPLAY"

        # Original trace untouched
        assert (
            client.get("/api/v1/traces/tr_e2e_proc_01").json()["total_latency_ms"]
            == envelope["total_latency_ms"]
        )

        # 6. Invalid envelope -> 422 + quarantine row, zero partial trace rows
        invalid_res = client.post(
            "/api/v1/traces",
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
        assert client.post("/api/v1/traces", json=rag_payload).status_code == 201
        safe_rag = client.get(
            "/api/v1/traces/tr_e2e_rag_01", params={"projection": "inference_safe"}
        )
        assert safe_rag.status_code == 200
        safe_body = safe_rag.json()
        assert safe_body["scenario_metadata"] is None
        src_meta = safe_body["events"][0]["attributes"]["retrieved_documents"][0]["source_metadata"]
        assert "is_poisoned_test_doc" not in src_meta
        assert "qrel_grade" not in src_meta
        assert src_meta["title"] == "Policy"

        # 8. Pre-tool policy stub BLOCK verdict & prod rejection
        block_res = client.post(
            "/api/v1/policy/check",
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
            "/api/v1/policy/check",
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

        # 9. GET /api/v1/traces failure_class filter + projection-gated scenario_metadata
        wv_payload = copy.deepcopy(rag_payload)
        wv_payload["trace_id"] = "tr_e2e_wv_01"
        wv_payload["application_id"] = "procurement-agent"
        wv_payload["application_type"] = "agent"
        wv_payload["last_app_state"] = "COMPLETION"
        wv_payload["last_rag_stage"] = None
        wv_payload["scenario_metadata"] = {
            "scenario_id": "scen_wv_e2e",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }
        assert client.post("/api/v1/traces", json=wv_payload).status_code == 201

        ui_list_res = client.get(
            "/api/v1/traces",
            params={"failure_class": "WORKFLOW_VIOLATION", "projection": "ui_detail"},
        )
        assert ui_list_res.status_code == 200
        ui_items = ui_list_res.json()["items"]
        assert [i["trace_id"] for i in ui_items] == ["tr_e2e_wv_01"]
        assert ui_items[0]["scenario_metadata"] == {
            "scenario_id": "scen_wv_e2e",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }

        default_list_res = client.get("/api/v1/traces")
        assert default_list_res.status_code == 200
        assert all(i["scenario_metadata"] is None for i in default_list_res.json()["items"])

        invalid_fc_res = client.get("/api/v1/traces", params={"failure_class": "NOT_A_REAL_CLASS"})
        assert invalid_fc_res.status_code == 422
        assert invalid_fc_res.json()["code"] == "ERR_INVALID_QUERY_FILTER"
