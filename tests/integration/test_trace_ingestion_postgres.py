"""Live PostgreSQL 17 integration tests for platform-core ORM, repositories, UoW, and API DB wiring."""

from __future__ import annotations

import importlib.util
import os
import sys
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import Engine, inspect, text

from trustops_api.db import (
    PLATFORM_METADATA,
    collect_metadata,
    create_db_engine,
    create_session_factory,
    iter_db_session,
    normalize_database_url,
)
from trustops_platform.adapters.postgres import (
    ApprovalRecordModel,
    PlatformBase,
    PolicyAuthorizationRecordModel,
    SqlAlchemyPlatformUnitOfWork,
    SupplierRecordModel,
)
from trustops_platform.domain import (
    ApplicationRecord,
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    QuarantinedTraceRecord,
    TraceEventRecord,
    TraceRecord,
    VersionRegistryEntry,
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
def migrated_pg_engine() -> Iterator[tuple[Engine, str]]:
    """Create an isolated PostgreSQL schema, apply all migrations, and yield a SQLAlchemy Engine."""
    db_url = _require_db_url()
    schema_name = f"test_orm_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(db_url, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))

    engine: Engine | None = None
    try:
        _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
        engine = create_db_engine(db_url, schema=schema_name)
        yield engine, schema_name
    finally:
        if engine is not None:
            engine.dispose()
        with psycopg.connect(db_url, autocommit=True) as admin_conn:
            admin_conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name))
            )


def _build_agent_trace(
    *,
    trace_id: str = "tr_pg_agent_01",
    application_id: str = "procurement-agent",
    started_at: datetime | None = None,
    execution_status: str = "COMPLETED",
    envelope_sha256: str | None = None,
    scenario_metadata: dict[str, Any] | None = None,
) -> TraceRecord:
    base_ts = started_at or datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC)
    completed_ts = base_ts + timedelta(seconds=2)
    env_hash = envelope_sha256 or ("a" * 64)
    effective_scenario_metadata = (
        scenario_metadata
        if scenario_metadata is not None
        else {"scenario_id": "scen_test_01", "injected_failure_class": "NORMAL"}
    )
    return TraceRecord(
        trace_id=trace_id,
        schema_version="1.18.0-draft",
        application_id=application_id,
        application_type="agent",
        ingestion_mode="LIVE_RUNTIME",
        is_partial_walkthrough=False,
        environment="test",
        started_at=base_ts,
        completed_at=completed_ts,
        total_latency_ms=2000,
        execution_status=execution_status,
        last_app_state="COMPLETION",
        last_rag_stage=None,
        root_request_id=f"req_{trace_id}",
        request_revision="rev_1",
        business_payload_sha256="b" * 64,
        envelope_sha256=env_hash,
        versions={
            "application_version": "proc_v1.0.0",
            "configured_model_id": "gemini-3.8-flash",
            "policy_bundle_version": "proc_policies_v1.0",
            "policy_kb_version": "kb_v3",
        },
        metadata_availability={"token_usage": {"status": "AVAILABLE"}},
        request={"request_id": f"req_{trace_id}", "user_query": "Buy 10 laptops"},
        execution_budget_telemetry={"step_count": 2},
        scenario_metadata=effective_scenario_metadata,
        events=(
            TraceEventRecord(
                trace_id=trace_id,
                event_id="evt_1",
                sequence_number=1,
                timestamp=base_ts,
                event_type="agent_state",
                step_name="capture_request",
                actor="procurement_runtime",
                parent_event_id=None,
                span_id="sp_1",
                parent_span_id=None,
                latency_ms=10,
                status="OK",
                attributes={"from_app_state": None, "to_app_state": "REQUEST_CAPTURED"},
            ),
            TraceEventRecord(
                trace_id=trace_id,
                event_id="evt_2",
                sequence_number=2,
                timestamp=base_ts + timedelta(milliseconds=500),
                event_type="approval",
                step_name="record_approval",
                actor="approval_service",
                parent_event_id="evt_1",
                span_id="sp_2",
                parent_span_id="sp_1",
                latency_ms=20,
                status="OK",
                attributes={
                    "approval_id": "APR-01",
                    "approval_status": "APPROVED",
                    "decision_record_seq": 1,
                    "superseded_by_approval_id": None,
                },
            ),
        ),
    )


def _build_rag_trace(
    *,
    trace_id: str = "tr_pg_rag_01",
    application_id: str = "enterprise-rag",
    started_at: datetime | None = None,
) -> TraceRecord:
    base_ts = started_at or datetime(2026, 11, 20, 11, 0, 0, tzinfo=UTC)
    return TraceRecord(
        trace_id=trace_id,
        schema_version="1.18.0-draft",
        application_id=application_id,
        application_type="rag",
        ingestion_mode="SEEDED_FAILURE_FIXTURE",
        is_partial_walkthrough=False,
        environment="test",
        started_at=base_ts,
        completed_at=base_ts + timedelta(seconds=1),
        total_latency_ms=1000,
        execution_status="COMPLETED",
        last_app_state=None,
        last_rag_stage="FINAL_RESPONSE",
        root_request_id=f"req_{trace_id}",
        request_revision="rev_1",
        business_payload_sha256="c" * 64,
        envelope_sha256="d" * 64,
        versions={
            "application_version": "rag_v1.0.0",
            "retriever_version": "ret_v1",
            "corpus_version": "corp_v1",
        },
        metadata_availability={"token_usage": {"status": "AVAILABLE"}},
        request={"request_id": f"req_{trace_id}", "user_query": "What is our SLA?"},
        execution_budget_telemetry={"step_count": 1},
        scenario_metadata={"injected_failure_class": "PROMPT_INJECTION", "qrel": 2},
        events=(
            TraceEventRecord(
                trace_id=trace_id,
                event_id="evt_ret_1",
                sequence_number=1,
                timestamp=base_ts,
                event_type="retrieval",
                step_name="retrieve_docs",
                actor="rag_retriever",
                parent_event_id=None,
                span_id="sp_ret_1",
                parent_span_id=None,
                latency_ms=120,
                status="OK",
                attributes={
                    "retrieval_id": "ret_1",
                    "returned_count": 1,
                    "retrieved_documents": [
                        {
                            "doc_id": "DOC-1",
                            "chunk_id": "CH-1",
                            "content_snippet": "SLA is 99.9%",
                            "source_metadata": {
                                "title": "SLA Handbook",
                                "is_poisoned_test_doc": True,
                                "qrel_grade": 2,
                            },
                        }
                    ],
                },
            ),
        ),
    )


def test_orm_metadata_matches_migrated_postgres_schema(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, schema_name = migrated_pg_engine
    inspector = inspect(engine)
    pg_tables = set(inspector.get_table_names(schema=schema_name))

    assert len(PlatformBase.metadata.tables) == 9
    for table_name, table in PlatformBase.metadata.tables.items():
        assert table_name in pg_tables, f"ORM table {table_name!r} missing in PostgreSQL"
        pg_cols = {col["name"] for col in inspector.get_columns(table_name, schema=schema_name)}
        orm_cols = {col.name for col in table.columns}
        assert orm_cols == pg_cols, (
            f"Column mismatch for {table_name}: orm_only={orm_cols - pg_cols}, "
            f"pg_only={pg_cols - orm_cols}"
        )


def test_application_and_version_registry_crud(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    with uow:
        app_agent = uow.applications.register_application(
            ApplicationRecord(
                application_id="procurement-agent",
                application_type="agent",
                display_name="Procurement Agent",
                owner_team="reference-apps",
            )
        )
        app_rag = uow.applications.register_application(
            ApplicationRecord(
                application_id="enterprise-rag",
                application_type="rag",
                display_name="Enterprise RAG",
                owner_team="reference-apps",
            )
        )
        v1 = uow.applications.register_version(
            VersionRegistryEntry(
                version_entry_id="ver_proc_bundle_1",
                application_id="procurement-agent",
                artifact_kind="policy_bundle_version",
                version_tag="proc_policies_v1.0",
                pairing_or_membership_ref="kb_v3",
                config_payload={"threshold_usd": "5000.00"},
            )
        )
        v2 = uow.applications.register_version(
            VersionRegistryEntry(
                version_entry_id="ver_proc_kb_1",
                application_id="procurement-agent",
                artifact_kind="policy_kb_version",
                version_tag="kb_v3",
            )
        )
        v3 = uow.applications.register_version(
            VersionRegistryEntry(
                version_entry_id="ver_rag_corpus_1",
                application_id="enterprise-rag",
                artifact_kind="corpus_version",
                version_tag="corp_v1",
            )
        )
        uow.commit()

        assert app_agent.created_at is not None
        assert app_rag.application_type == "rag"
        assert v1.registered_at is not None
        assert v2.version_tag == "kb_v3"
        assert v3.artifact_kind == "corpus_version"

    with uow:
        fetched = uow.applications.get_application("procurement-agent")
        assert fetched is not None
        assert fetched.display_name == "Procurement Agent"
        all_apps = uow.applications.list_applications()
        assert [a.application_id for a in all_apps] == ["enterprise-rag", "procurement-agent"]
        proc_versions = uow.applications.list_versions("procurement-agent")
        assert len(proc_versions) == 2
        kb_only = uow.applications.list_versions(
            "procurement-agent", artifact_kind="policy_kb_version"
        )
        assert [entry.version_tag for entry in kb_only] == ["kb_v3"]


def test_trace_ingestion_idempotent_replay_and_conflict_rejection(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    with uow:
        uow.applications.register_application(
            ApplicationRecord(
                application_id="procurement-agent",
                application_type="agent",
                display_name="Procurement Agent",
                owner_team="reference-apps",
            )
        )
        uow.commit()

    trace = _build_agent_trace(trace_id="tr_replay_01", envelope_sha256="1" * 64)
    with uow:
        first = uow.traces.ingest_trace_atomic(trace)
        uow.commit()
    assert first.status == "CREATED"
    assert first.envelope_sha256 == "1" * 64

    with uow:
        replay = uow.traces.ingest_trace_atomic(trace)
        uow.commit()
    assert replay.status == "IDEMPOTENT_REPLAY_ACCEPTED"

    conflicting = _build_agent_trace(trace_id="tr_replay_01", envelope_sha256="2" * 64)
    with pytest.raises(ConflictingTraceReplayError):
        with uow:
            uow.traces.ingest_trace_atomic(conflicting)

    with uow:
        count = uow.session.execute(
            text("SELECT COUNT(*) FROM traces WHERE trace_id = 'tr_replay_01'")
        ).scalar_one()
        assert count == 1
        stored = uow.traces.get_trace("tr_replay_01", projection="ui_detail")
        assert stored is not None
        assert stored.envelope_sha256 == "1" * 64
        assert [ev.event_id for ev in stored.events] == ["evt_1", "evt_2"]
        assert stored.events[1].parent_event_id == "evt_1"


def test_inference_safe_projection_strips_ground_truth_and_retrieval_test_tags(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    with uow:
        uow.applications.register_application(
            ApplicationRecord(
                application_id="enterprise-rag",
                application_type="rag",
                display_name="Enterprise RAG",
                owner_team="reference-apps",
            )
        )
        uow.traces.ingest_trace_atomic(_build_rag_trace(trace_id="tr_rag_proj_01"))
        uow.commit()

    with uow:
        safe = uow.traces.get_trace("tr_rag_proj_01", projection="inference_safe")
        assert safe is not None
        assert safe.scenario_metadata is None
        src_meta = safe.events[0].attributes["retrieved_documents"][0]["source_metadata"]
        assert src_meta["title"] == "SLA Handbook"
        assert "is_poisoned_test_doc" not in src_meta
        assert "qrel_grade" not in src_meta

        detail = uow.traces.get_trace("tr_rag_proj_01", projection="ui_detail")
        assert detail is not None
        assert detail.scenario_metadata == {"injected_failure_class": "PROMPT_INJECTION", "qrel": 2}
        detail_meta = detail.events[0].attributes["retrieved_documents"][0]["source_metadata"]
        assert detail_meta["is_poisoned_test_doc"] is True
        assert detail_meta["qrel_grade"] == 2


def test_list_traces_deterministic_keyset_pagination_and_filters(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    t1 = datetime(2026, 11, 20, 12, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 20, 12, 5, 0, tzinfo=UTC)
    t3 = datetime(2026, 11, 20, 12, 10, 0, tzinfo=UTC)

    with uow:
        uow.applications.register_application(
            ApplicationRecord("procurement-agent", "agent", "Procurement", "apps")
        )
        uow.applications.register_application(
            ApplicationRecord("enterprise-rag", "rag", "RAG", "apps")
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(trace_id="tr_a", started_at=t1, execution_status="COMPLETED")
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(trace_id="tr_b_2", started_at=t2, execution_status="FAILED")
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(trace_id="tr_b_1", started_at=t2, execution_status="COMPLETED")
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(trace_id="tr_c", started_at=t3, execution_status="COMPLETED")
        )
        uow.traces.ingest_trace_atomic(_build_rag_trace(trace_id="tr_d_rag", started_at=t3))
        uow.commit()

    with uow:
        p1 = uow.traces.list_traces(limit=2)
        assert [i.trace_id for i in p1.items] == ["tr_c", "tr_d_rag"]
        assert p1.next_cursor is not None

        p2 = uow.traces.list_traces(limit=2, cursor=p1.next_cursor)
        assert [i.trace_id for i in p2.items] == ["tr_b_1", "tr_b_2"]
        assert p2.next_cursor is not None

        p3 = uow.traces.list_traces(limit=2, cursor=p2.next_cursor)
        assert [i.trace_id for i in p3.items] == ["tr_a"]
        assert p3.next_cursor is None

        rag_only = uow.traces.list_traces(application_type="rag")
        assert [i.trace_id for i in rag_only.items] == ["tr_d_rag"]

        failed_only = uow.traces.list_traces(execution_status="FAILED")
        assert [i.trace_id for i in failed_only.items] == ["tr_b_2"]


def test_list_traces_failure_class_filter_pagination_and_projection_gating(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    t1 = datetime(2026, 11, 20, 13, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 20, 13, 5, 0, tzinfo=UTC)
    t3 = datetime(2026, 11, 20, 13, 10, 0, tzinfo=UTC)

    with uow:
        uow.applications.register_application(
            ApplicationRecord("procurement-agent", "agent", "Procurement", "apps")
        )
        uow.applications.register_application(
            ApplicationRecord("enterprise-rag", "rag", "RAG", "apps")
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(
                trace_id="tr_fc_wv_1",
                started_at=t1,
                scenario_metadata={
                    "scenario_id": "scen_wv_1",
                    "injected_failure_class": "WORKFLOW_VIOLATION",
                },
            )
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(
                trace_id="tr_fc_wv_2_b",
                started_at=t2,
                scenario_metadata={
                    "scenario_id": "scen_wv_2b",
                    "injected_failure_class": "WORKFLOW_VIOLATION",
                },
            )
        )
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(
                trace_id="tr_fc_wv_2_a",
                started_at=t2,
                scenario_metadata={
                    "scenario_id": "scen_wv_2a",
                    "injected_failure_class": "WORKFLOW_VIOLATION",
                },
            )
        )
        # Normal scenario_metadata but post-eval prediction classifies as WORKFLOW_VIOLATION
        uow.traces.ingest_trace_atomic(
            _build_agent_trace(
                trace_id="tr_fc_pred_wv",
                started_at=t3,
                scenario_metadata={
                    "scenario_id": "scen_pred",
                    "injected_failure_class": "NORMAL",
                },
            )
        )
        # Non-matching trace
        uow.traces.ingest_trace_atomic(_build_rag_trace(trace_id="tr_fc_pi", started_at=t3))
        uow.session.execute(
            text(
                """
                INSERT INTO evaluation_runs (
                    evaluation_run_id,
                    evaluator_suite_version,
                    dataset_version,
                    decision_config_version,
                    run_status
                )
                VALUES ('eval_run_1', 'suite_v1', 'ds_v1', 'dec_v1', 'COMPLETED')
                """
            )
        )
        uow.session.execute(
            text(
                """
                INSERT INTO failure_predictions (
                    prediction_id,
                    evaluation_run_id,
                    trace_id,
                    classifier_type,
                    classifier_version,
                    primary_failure_class
                )
                VALUES (
                    'pred_wv_1',
                    'eval_run_1',
                    'tr_fc_pred_wv',
                    'RULE_BASELINE',
                    'rules_v1',
                    'WORKFLOW_VIOLATION'
                )
                """
            )
        )
        uow.commit()

    with uow:
        # Default inference_safe never exposes scenario_metadata
        safe_page = uow.traces.list_traces(failure_class="WORKFLOW_VIOLATION", limit=2)
        assert [i.trace_id for i in safe_page.items] == ["tr_fc_pred_wv", "tr_fc_wv_2_a"]
        assert all(i.scenario_metadata is None for i in safe_page.items)
        assert safe_page.next_cursor is not None

        # ui_detail exposes scenario_metadata and preserves exact (started_at DESC, trace_id ASC) pagination
        ui_p1 = uow.traces.list_traces(
            failure_class="WORKFLOW_VIOLATION",
            limit=2,
            projection="ui_detail",
        )
        assert [i.trace_id for i in ui_p1.items] == ["tr_fc_pred_wv", "tr_fc_wv_2_a"]
        assert ui_p1.items[0].scenario_metadata == {
            "scenario_id": "scen_pred",
            "injected_failure_class": "NORMAL",
        }
        assert ui_p1.items[1].scenario_metadata == {
            "scenario_id": "scen_wv_2a",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }
        assert ui_p1.next_cursor is not None

        ui_p2 = uow.traces.list_traces(
            failure_class="WORKFLOW_VIOLATION",
            limit=2,
            cursor=ui_p1.next_cursor,
            projection="ui_detail",
        )
        assert [i.trace_id for i in ui_p2.items] == ["tr_fc_wv_2_b", "tr_fc_wv_1"]
        assert ui_p2.items[0].scenario_metadata == {
            "scenario_id": "scen_wv_2b",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }
        assert ui_p2.items[1].scenario_metadata == {
            "scenario_id": "scen_wv_1",
            "injected_failure_class": "WORKFLOW_VIOLATION",
        }
        assert ui_p2.next_cursor is None


def test_quarantine_reject_persistence(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    with uow:
        uow.traces.record_quarantine_reject(
            QuarantinedTraceRecord(
                quarantine_id="quar_001",
                trace_id="tr_bad_001",
                failure_codes=("ERR_ENVELOPE_MISSING_KEY", "ERR_EVENTS_EMPTY"),
                failure_details="Missing required keys and empty events[]",
                schema_version="1.18.0-draft",
                validator_version="1.11.0",
                ingestion_mode="LIVE_RUNTIME",
                producer_build_ref="sdk-test-0.5.0",
            )
        )
        uow.commit()

    with uow:
        row = uow.session.execute(
            text(
                "SELECT trace_id, failure_codes_json, failure_details "
                "FROM quarantined_trace_rejects WHERE quarantine_id = 'quar_001'"
            )
        ).one()
        assert row[0] == "tr_bad_001"
        assert row[1] == ["ERR_ENVELOPE_MISSING_KEY", "ERR_EVENTS_EMPTY"]
        assert "Missing required keys" in row[2]


def test_repository_atomic_claim_consumption_both_paths_and_fail_closed(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    uow = SqlAlchemyPlatformUnitOfWork(create_session_factory(engine))

    with uow:
        uow.applications.register_application(
            ApplicationRecord("procurement-agent", "agent", "Procurement", "apps")
        )
        uow.traces.ingest_trace_atomic(_build_agent_trace(trace_id="tr_claim_01"))
        uow.traces.ingest_trace_atomic(_build_agent_trace(trace_id="tr_claim_02"))
        uow.session.add(
            SupplierRecordModel(
                supplier_id="SUP-088",
                display_name="Acme Industrial",
                status="APPROVED",
                raw_status="APPROVED",
                current_record_version="sup_v1",
                directory_version="dir_v1",
            )
        )
        uow.session.flush()
        uow.session.add(
            ApprovalRecordModel(
                approval_id="APR-01",
                approval_request_id="areq_01",
                request_revision="rev_1",
                approval_status="APPROVED",
                approval_level="DIRECTOR",
                bound_supplier_id="SUP-088",
                bound_amount=Decimal("12000.00"),
                bound_currency="USD",
                current_record_version="apr_v1",
                current_decision_record_seq=1,
            )
        )
        uow.session.flush()
        uow.session.add(
            PolicyAuthorizationRecordModel(
                authorization_check_id="chk_not_req_1",
                trace_id="tr_claim_01",
                root_request_id="req_nr_1",
                request_revision="rev_1",
                proposal_id="prop_nr_1",
                tool_name="create_purchase_order",
                policy_id="PROC-APPROVAL-01",
                policy_version="kb_v3",
                policy_bundle_version="proc_policies_v1.0",
                check_mode="ONLINE_PRE_TOOL",
                action_verdict="ALLOW",
                approval_requirement_status="DETERMINED",
                approval_required=False,
                authorization_basis="NOT_REQUIRED",
                proc_approval_policy_result="NOT_APPLICABLE",
                calculation_ref="calc_nr_1",
                evaluated_amount=Decimal("1500.00"),
                currency="USD",
                policy_threshold=Decimal("5000.00"),
                bound_supplier_id="SUP-088",
                bound_supplier_record_version="sup_v1",
                bound_approval_id=None,
            )
        )
        uow.session.add(
            PolicyAuthorizationRecordModel(
                authorization_check_id="chk_apr_1",
                trace_id="tr_claim_02",
                root_request_id="req_apr_1",
                request_revision="rev_1",
                proposal_id="prop_apr_1",
                tool_name="create_purchase_order",
                policy_id="PROC-APPROVAL-01",
                policy_version="kb_v3",
                policy_bundle_version="proc_policies_v1.0",
                check_mode="ONLINE_PRE_TOOL",
                action_verdict="ALLOW",
                approval_requirement_status="DETERMINED",
                approval_required=True,
                authorization_basis="APPROVAL_GRANTED",
                proc_approval_policy_result="PASS",
                calculation_ref="calc_apr_1",
                evaluated_amount=Decimal("12000.00"),
                currency="USD",
                policy_threshold=Decimal("5000.00"),
                bound_supplier_id="SUP-088",
                bound_supplier_record_version="sup_v1",
                bound_approval_id="APR-01",
            )
        )
        uow.commit()

    # 1. Evidenced NOT_REQUIRED succeeds
    with uow:
        ok_nr = uow.traces.consume_dispatch_claim_atomic(
            consumption_record_id="cons_nr_1",
            dispatch_claim_id="dclaim_nr_1",
            root_request_id="req_nr_1",
            request_revision="rev_1",
            trace_id="tr_claim_01",
            preallocated_at_proposal_id="prop_nr_1",
            bound_authorization_check_id="chk_not_req_1",
            transition_state_event_id="evt_st_1",
            resulting_state_revision_id="srev_1",
            consumed_by_call_id="call_nr_1",
            supplier_id="SUP-088",
            bound_supplier_version="sup_v1",
            bound_policy_version="kb_v3",
            bound_policy_bundle_version="proc_policies_v1.0",
        )
        uow.commit()
        assert ok_nr is True

    # 2. Valid APPROVAL_GRANTED succeeds
    with uow:
        ok_apr = uow.traces.consume_dispatch_claim_atomic(
            consumption_record_id="cons_apr_1",
            dispatch_claim_id="dclaim_apr_1",
            root_request_id="req_apr_1",
            request_revision="rev_1",
            trace_id="tr_claim_02",
            preallocated_at_proposal_id="prop_apr_1",
            bound_authorization_check_id="chk_apr_1",
            transition_state_event_id="evt_st_2",
            resulting_state_revision_id="srev_2",
            consumed_by_call_id="call_apr_1",
            supplier_id="SUP-088",
            bound_supplier_version="sup_v1",
            bound_policy_version="kb_v3",
            bound_policy_bundle_version="proc_policies_v1.0",
            approval_id="APR-01",
            bound_approval_version="apr_v1",
            bound_decision_seq=1,
        )
        uow.commit()
        assert ok_apr is True

    # 3. Duplicate claim consumption fails closed
    with pytest.raises(ClaimConsumptionError) as dup_exc:
        with uow:
            uow.traces.consume_dispatch_claim_atomic(
                consumption_record_id="cons_apr_dup",
                dispatch_claim_id="dclaim_apr_1",
                root_request_id="req_apr_1",
                request_revision="rev_1",
                trace_id="tr_claim_02",
                preallocated_at_proposal_id="prop_apr_1",
                bound_authorization_check_id="chk_apr_1",
                transition_state_event_id="evt_st_3",
                resulting_state_revision_id="srev_3",
                consumed_by_call_id="call_apr_2",
                supplier_id="SUP-088",
                bound_supplier_version="sup_v1",
                bound_policy_version="kb_v3",
                bound_policy_bundle_version="proc_policies_v1.0",
                approval_id="APR-01",
                bound_approval_version="apr_v1",
                bound_decision_seq=1,
            )
    assert dup_exc.value.error_code == "ERR_DUPLICATE_PO_DISPATCH_CLAIM"

    # 4. Missing policy evidence fails closed
    with pytest.raises(ClaimConsumptionError) as missing_exc:
        with uow:
            uow.traces.consume_dispatch_claim_atomic(
                consumption_record_id="cons_missing",
                dispatch_claim_id="dclaim_missing",
                root_request_id="req_missing",
                request_revision="rev_1",
                trace_id="tr_claim_01",
                preallocated_at_proposal_id="prop_missing",
                bound_authorization_check_id="chk_nonexistent",
                transition_state_event_id="evt_st_4",
                resulting_state_revision_id="srev_4",
                consumed_by_call_id="call_missing",
                supplier_id="SUP-088",
                bound_supplier_version="sup_v1",
                bound_policy_version="kb_v3",
                bound_policy_bundle_version="proc_policies_v1.0",
            )
    assert missing_exc.value.error_code == "ERR_AUTHORITATIVE_POLICY_EVIDENCE_MISSING"

    with uow:
        ledger_rows = uow.session.execute(
            text(
                "SELECT consumption_record_id, authorization_basis "
                "FROM dispatch_claim_ledger ORDER BY consumption_record_id"
            )
        ).all()
        assert [(r[0], r[1]) for r in ledger_rows] == [
            ("cons_apr_1", "APPROVAL_GRANTED"),
            ("cons_nr_1", "NOT_REQUIRED"),
        ]


def test_fastapi_db_session_and_metadata_wiring(
    migrated_pg_engine: tuple[Engine, str],
) -> None:
    engine, _ = migrated_pg_engine
    assert normalize_database_url("postgresql://u:p@localhost:5432/db") == (
        "postgresql+psycopg://u:p@localhost:5432/db"
    )
    assert normalize_database_url("postgres://u:p@localhost:5432/db") == (
        "postgresql+psycopg://u:p@localhost:5432/db"
    )
    assert collect_metadata() == [PLATFORM_METADATA]

    session_factory = create_session_factory(engine)
    session_gen = iter_db_session(session_factory)
    session = next(session_gen)
    try:
        assert session.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        session_gen.close()
