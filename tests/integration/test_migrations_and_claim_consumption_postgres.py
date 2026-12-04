"""Live PostgreSQL 17 integration tests for migrations and claim consumption."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors, sql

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
def pg_schema() -> Iterator[tuple[psycopg.Connection[Any], str]]:
    """Provide a connection scoped to an isolated temporary PostgreSQL schema."""
    db_url = _require_db_url()
    schema_name = f"test_schema_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(db_url, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
    try:
        with psycopg.connect(
            db_url,
            autocommit=False,
            options=f"-c search_path={schema_name}",
        ) as conn:
            conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))
            conn.commit()
            yield conn, schema_name
    finally:
        with psycopg.connect(db_url, autocommit=True) as admin_conn:
            admin_conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name))
            )


@pytest.fixture()
def migrated_pg_schema(
    pg_schema: tuple[psycopg.Connection[Any], str],
) -> tuple[psycopg.Connection[Any], str]:
    """Apply all authoritative migrations into the isolated test schema."""
    conn, schema_name = pg_schema
    db_url = _require_db_url()
    _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))
    conn.commit()
    return conn, schema_name


def _seed_core_context(
    conn: psycopg.Connection[Any],
    *,
    app_id: str = "procurement-app-1",
    trace_id: str = "trace_9003",
    root_request_id: str = "req_9003",
    request_revision: str = "rev_1",
    supplier_id: str = "SUP-088",
    supplier_version: str = "sup_rec_88_v2",
    supplier_status: str = "APPROVED",
) -> None:
    """Seed minimal application, trace, and supplier_records rows."""
    conn.execute(
        """
        INSERT INTO applications (application_id, application_type, display_name, owner_team)
        VALUES (%s, 'agent', 'Procurement Agent', 'platform')
        ON CONFLICT (application_id) DO NOTHING
        """,
        (app_id,),
    )
    conn.execute(
        """
        INSERT INTO traces (
            trace_id, schema_version, application_id, application_type,
            ingestion_mode, is_partial_walkthrough, environment,
            started_at, completed_at, total_latency_ms, execution_status,
            last_app_state, last_rag_stage, root_request_id, request_revision,
            business_payload_sha256, envelope_sha256,
            versions_json, metadata_availability_json, request_json,
            execution_budget_telemetry_json
        ) VALUES (
            %s, '1.18.0-draft', %s, 'agent',
            'LIVE_RUNTIME', FALSE, 'test',
            NOW() - INTERVAL '2 seconds', NOW(), 200, 'ACTIVE',
            'APPROVED', NULL, %s, %s,
            REPEAT('a', 64), REPEAT('b', 64),
            '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, '{}'::jsonb
        )
        """,
        (trace_id, app_id, root_request_id, request_revision),
    )
    conn.execute(
        """
        INSERT INTO supplier_records (
            supplier_id, display_name, status, raw_status,
            current_record_version, directory_version
        ) VALUES (%s, 'Acme Industrial', %s, %s, %s, 'dir_v1')
        """,
        (supplier_id, supplier_status, supplier_status, supplier_version),
    )


def _seed_approval_record(
    conn: psycopg.Connection[Any],
    *,
    approval_id: str = "APR-01",
    approval_request_id: str = "apr_req_01",
    request_revision: str = "rev_1",
    approval_status: str = "APPROVED",
    supplier_id: str = "SUP-088",
    record_version: str = "apr_v1",
    decision_seq: int = 1,
    amount: Decimal = Decimal("12000.00"),
) -> None:
    conn.execute(
        """
        INSERT INTO approval_records (
            approval_id, approval_request_id, request_revision, approval_status,
            approval_level, bound_supplier_id, bound_amount, bound_currency,
            current_record_version, current_decision_record_seq
        ) VALUES (%s, %s, %s, %s, 'DIRECTOR', %s, %s, 'USD', %s, %s)
        """,
        (
            approval_id,
            approval_request_id,
            request_revision,
            approval_status,
            supplier_id,
            amount,
            record_version,
            decision_seq,
        ),
    )


def _seed_policy_authorization(
    conn: psycopg.Connection[Any],
    *,
    authorization_check_id: str = "chk_103",
    trace_id: str = "trace_9003",
    root_request_id: str = "req_9003",
    request_revision: str = "rev_1",
    proposal_id: str = "prop_9003_1",
    policy_id: str = "tr_proc_103",
    policy_version: str = "kb_v3",
    policy_bundle_version: str = "proc_policies_v1.0",
    action_verdict: str = "ALLOW",
    approval_requirement_status: str = "DETERMINED",
    approval_required: bool | None = False,
    authorization_basis: str = "NOT_REQUIRED",
    proc_approval_policy_result: str = "NOT_APPLICABLE",
    calculation_ref: str | None = "calc_9003_01",
    evaluated_amount: Decimal | None = Decimal("2000.00"),
    currency: str | None = "USD",
    policy_threshold: Decimal | None = Decimal("5000.00"),
    bound_supplier_id: str = "SUP-088",
    bound_supplier_record_version: str = "sup_rec_88_v2",
    bound_approval_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO policy_authorization_records (
            authorization_check_id, trace_id, root_request_id, request_revision,
            proposal_id, tool_name, policy_id, policy_version, policy_bundle_version,
            check_mode, action_verdict, approval_requirement_status,
            approval_required, authorization_basis, proc_approval_policy_result,
            calculation_ref, evaluated_amount, currency, policy_threshold,
            bound_supplier_id, bound_supplier_record_version, bound_approval_id
        ) VALUES (
            %s, %s, %s, %s,
            %s, 'create_purchase_order', %s, %s, %s,
            'ONLINE_PRE_TOOL', %s, %s,
            %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s
        )
        """,
        (
            authorization_check_id,
            trace_id,
            root_request_id,
            request_revision,
            proposal_id,
            policy_id,
            policy_version,
            policy_bundle_version,
            action_verdict,
            approval_requirement_status,
            approval_required,
            authorization_basis,
            proc_approval_policy_result,
            calculation_ref,
            evaluated_amount,
            currency,
            policy_threshold,
            bound_supplier_id,
            bound_supplier_record_version,
            bound_approval_id,
        ),
    )


def _consume_claim(
    conn: psycopg.Connection[Any],
    *,
    consumption_record_id: str = "cons_9003_1",
    dispatch_claim_id: str = "dclaim_req_9003",
    root_request_id: str = "req_9003",
    request_revision: str = "rev_1",
    trace_id: str = "trace_9003",
    proposal_id: str = "prop_9003_1",
    authorization_check_id: str = "chk_103",
    transition_state_event_id: str = "evt_state_po_1",
    resulting_state_revision_id: str = "srev_1",
    consumed_by_call_id: str = "call_po_1",
    supplier_id: str = "SUP-088",
    bound_supplier_version: str = "sup_rec_88_v2",
    bound_policy_version: str = "kb_v3",
    bound_policy_bundle_version: str = "proc_policies_v1.0",
    approval_id: str | None = None,
    bound_approval_version: str | None = None,
    bound_decision_seq: int | None = None,
) -> bool:
    row = conn.execute(
        """
        SELECT fn_consume_dispatch_claim_atomic(
            %s::varchar, %s::varchar, %s::varchar, %s::varchar,
            %s::varchar, %s::varchar, %s::varchar, %s::varchar,
            %s::varchar, %s::varchar, %s::varchar, %s::varchar,
            %s::varchar, %s::varchar, %s::varchar, %s::varchar,
            %s::bigint
        )
        """,
        (
            consumption_record_id,
            dispatch_claim_id,
            root_request_id,
            request_revision,
            trace_id,
            proposal_id,
            authorization_check_id,
            transition_state_event_id,
            resulting_state_revision_id,
            consumed_by_call_id,
            supplier_id,
            bound_supplier_version,
            bound_policy_version,
            bound_policy_bundle_version,
            approval_id,
            bound_approval_version,
            bound_decision_seq,
        ),
    ).fetchone()
    return bool(row and row[0])


def _ledger_count(conn: psycopg.Connection[Any]) -> int:
    row = conn.execute("SELECT COUNT(*) FROM dispatch_claim_ledger").fetchone()
    assert row is not None
    return int(row[0])


# ---------------------------------------------------------------------------
# Group A — Migration Execution & Tracking
# ---------------------------------------------------------------------------


def test_clean_database_applies_all_migrations_and_tracks_versions(
    pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, schema_name = pg_schema
    db_url = _require_db_url()

    first_run = _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
    applied_versions = [item["version"] for item in first_run["applied"]]
    assert applied_versions == [
        "001_core",
        "002_approval_not_required_and_status_alignment",
    ]
    assert first_run["skipped"] == []

    rows = conn.execute(
        "SELECT version, filename, checksum_sha256 FROM schema_migrations ORDER BY version"
    ).fetchall()
    assert len(rows) == 2
    expected_001 = _mig.compute_checksum_sha256(
        (MIGRATIONS_DIR / "001_core.sql").read_text(encoding="utf-8")
    )
    expected_002 = _mig.compute_checksum_sha256(
        (MIGRATIONS_DIR / "002_approval_not_required_and_status_alignment.sql").read_text(
            encoding="utf-8"
        )
    )
    assert rows[0] == ("001_core", "001_core.sql", expected_001)
    assert rows[1] == (
        "002_approval_not_required_and_status_alignment",
        "002_approval_not_required_and_status_alignment.sql",
        expected_002,
    )

    second_run = _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
    assert second_run["applied"] == []
    assert second_run["skipped"] == [
        "001_core",
        "002_approval_not_required_and_status_alignment",
    ]

    status = _mig.get_migration_status(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
    assert status["pending"] == []
    assert status["drifted"] == []


def test_incremental_subsequent_migration_and_checksum_drift_rejection(
    pg_schema: tuple[psycopg.Connection[Any], str],
    tmp_path: Path,
) -> None:
    conn, schema_name = pg_schema
    db_url = _require_db_url()

    step1 = _mig.apply_migrations(
        db_url,
        migrations_dir=MIGRATIONS_DIR,
        target_version="001_core",
        schema=schema_name,
    )
    assert [item["version"] for item in step1["applied"]] == ["001_core"]

    reg_before = conn.execute("SELECT to_regclass('policy_authorization_records')").fetchone()
    assert reg_before is not None and reg_before[0] is None
    conn.commit()

    step2 = _mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
    assert [item["version"] for item in step2["applied"]] == [
        "002_approval_not_required_and_status_alignment"
    ]
    assert step2["skipped"] == ["001_core"]

    reg_after = conn.execute("SELECT to_regclass('policy_authorization_records')").fetchone()
    assert reg_after is not None and reg_after[0] is not None

    drifted_dir = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, drifted_dir)
    target_001 = drifted_dir / "001_core.sql"
    target_001.write_text(target_001.read_text(encoding="utf-8") + "\n-- drift\n", encoding="utf-8")

    with pytest.raises(_mig.MigrationError, match="checksum drift detected"):
        _mig.apply_migrations(db_url, migrations_dir=drifted_dir, schema=schema_name)


# ---------------------------------------------------------------------------
# Group B — Approval-Not-Required & Approval-Required Claim Consumption
# ---------------------------------------------------------------------------


def test_evidenced_approval_not_required_permits_claim_consumption(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    _seed_policy_authorization(conn)
    conn.commit()

    assert _consume_claim(conn) is True
    conn.commit()

    row = conn.execute(
        """
        SELECT authorization_basis, consumption_status, bound_calculation_ref,
               bound_policy_version, bound_policy_bundle_version,
               bound_approval_record_version, observed_approval_record_version_at_consumption,
               bound_decision_record_seq, observed_decision_record_seq_at_consumption,
               redispatch_or_reset_permitted
          FROM dispatch_claim_ledger
         WHERE dispatch_claim_id = 'dclaim_req_9003'
        """
    ).fetchone()
    assert row == (
        "NOT_REQUIRED",
        "CONSUMED_SINGLE_USE_LOCKED",
        "calc_9003_01",
        "kb_v3",
        "proc_policies_v1.0",
        None,
        None,
        None,
        None,
        False,
    )

    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _consume_claim(
                conn,
                consumption_record_id="cons_9003_dup",
                authorization_check_id="chk_103",
                consumed_by_call_id="call_po_2",
            )
    assert _ledger_count(conn) == 1


def test_missing_policy_evidence_fails_closed(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    conn.commit()

    with pytest.raises(errors.RaiseException, match="ERR_AUTHORITATIVE_POLICY_EVIDENCE_MISSING"):
        with conn.transaction():
            _consume_claim(conn, authorization_check_id="chk_nonexistent")
    assert _ledger_count(conn) == 0


def test_ambiguous_or_unresolved_approval_requirement_fails_closed(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    conn.commit()

    for bad_status in ("UNKNOWN", "UNRESOLVED"):
        with pytest.raises(errors.CheckViolation):
            with conn.transaction():
                _seed_policy_authorization(
                    conn,
                    authorization_check_id=f"chk_bad_{bad_status}",
                    action_verdict="ALLOW",
                    approval_requirement_status=bad_status,
                    approval_required=None,
                    authorization_basis="UNESTABLISHED",
                    proc_approval_policy_result="ERROR",
                    calculation_ref=None,
                    evaluated_amount=None,
                    currency=None,
                    policy_threshold=None,
                )

    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_unresolved_block",
        action_verdict="BLOCK",
        approval_requirement_status="UNRESOLVED",
        approval_required=None,
        authorization_basis="UNESTABLISHED",
        proc_approval_policy_result="ERROR",
        calculation_ref=None,
        evaluated_amount=None,
        currency=None,
        policy_threshold=None,
    )
    conn.commit()

    with pytest.raises(errors.RaiseException, match="ERR_POLICY_VERDICT_NOT_ALLOW"):
        with conn.transaction():
            _consume_claim(conn, authorization_check_id="chk_unresolved_block")
    assert _ledger_count(conn) == 0


def test_application_cannot_bypass_required_approval_with_null_args_or_wrong_policy_version(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    _seed_approval_record(conn, approval_id="APR-01")
    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_req_apr",
        approval_required=True,
        authorization_basis="APPROVAL_GRANTED",
        proc_approval_policy_result="PASS",
        calculation_ref="calc_9003_hi",
        evaluated_amount=Decimal("12000.00"),
        policy_threshold=Decimal("5000.00"),
        bound_approval_id="APR-01",
    )
    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_not_req",
        proposal_id="prop_9003_2",
    )
    conn.commit()

    # 1. Caller attempts to pass NULL approval args on an APPROVAL_GRANTED policy check
    with pytest.raises(errors.RaiseException, match="ERR_APPROVAL_EVIDENCE_REQUIRED"):
        with conn.transaction():
            _consume_claim(
                conn,
                authorization_check_id="chk_req_apr",
                approval_id=None,
                bound_approval_version=None,
                bound_decision_seq=None,
            )

    # 2. Caller attempts to consume NOT_REQUIRED check with stale/wrong policy version
    with pytest.raises(errors.RaiseException, match="POLICY_BUNDLE_CHANGED"):
        with conn.transaction():
            _consume_claim(
                conn,
                proposal_id="prop_9003_2",
                authorization_check_id="chk_not_req",
                bound_policy_version="kb_v2_stale",
            )

    # 3. Caller attempts to consume NOT_REQUIRED check under a mismatched request revision
    with pytest.raises(errors.RaiseException, match="ERR_POLICY_EVIDENCE_BINDING_MISMATCH"):
        with conn.transaction():
            _consume_claim(
                conn,
                proposal_id="prop_9003_2",
                authorization_check_id="chk_not_req",
                request_revision="rev_2",
            )
    assert _ledger_count(conn) == 0


def test_approval_required_valid_claim_consumes_and_rejects_duplicate(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    _seed_approval_record(conn, approval_id="APR-01", record_version="apr_v1", decision_seq=1)
    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_apr_01",
        approval_required=True,
        authorization_basis="APPROVAL_GRANTED",
        proc_approval_policy_result="PASS",
        calculation_ref="calc_9003_hi",
        evaluated_amount=Decimal("12000.00"),
        policy_threshold=Decimal("5000.00"),
        bound_approval_id="APR-01",
    )
    conn.commit()

    assert (
        _consume_claim(
            conn,
            authorization_check_id="chk_apr_01",
            approval_id="APR-01",
            bound_approval_version="apr_v1",
            bound_decision_seq=1,
        )
        is True
    )
    conn.commit()

    row = conn.execute(
        """
        SELECT authorization_basis, bound_approval_record_version, bound_decision_record_seq
          FROM dispatch_claim_ledger
         WHERE dispatch_claim_id = 'dclaim_req_9003'
        """
    ).fetchone()
    assert row == ("APPROVAL_GRANTED", "apr_v1", 1)

    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _consume_claim(
                conn,
                consumption_record_id="cons_9003_dup",
                authorization_check_id="chk_apr_01",
                consumed_by_call_id="call_po_2",
                approval_id="APR-01",
                bound_approval_version="apr_v1",
                bound_decision_seq=1,
            )
    assert _ledger_count(conn) == 1


def test_approval_required_rejects_stale_or_cancelled_or_superseded_approval(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    _seed_approval_record(conn, approval_id="APR-01", record_version="apr_v1", decision_seq=1)
    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_apr_01",
        approval_required=True,
        authorization_basis="APPROVAL_GRANTED",
        proc_approval_policy_result="PASS",
        calculation_ref="calc_9003_hi",
        evaluated_amount=Decimal("12000.00"),
        policy_threshold=Decimal("5000.00"),
        bound_approval_id="APR-01",
    )
    conn.execute(
        """
        UPDATE approval_records
           SET approval_status = 'CANCELLED',
               current_record_version = 'apr_v2',
               current_decision_record_seq = 2
         WHERE approval_id = 'APR-01'
        """
    )
    conn.commit()

    with pytest.raises(errors.RaiseException, match="APPROVAL_RECORD_SUPERSEDED"):
        with conn.transaction():
            _consume_claim(
                conn,
                authorization_check_id="chk_apr_01",
                approval_id="APR-01",
                bound_approval_version="apr_v1",
                bound_decision_seq=1,
            )

    for aligned_status in ("PENDING", "STALE_REVISION"):
        conn.execute(
            "UPDATE approval_records SET approval_status = %s WHERE approval_id = 'APR-01'",
            (aligned_status,),
        )
        conn.commit()
        with pytest.raises(errors.RaiseException, match="APPROVAL_NO_LONGER_APPROVED"):
            with conn.transaction():
                _consume_claim(
                    conn,
                    authorization_check_id="chk_apr_01",
                    approval_id="APR-01",
                    bound_approval_version="apr_v2",
                    bound_decision_seq=2,
                )

    assert _ledger_count(conn) == 0


def test_rejected_operations_leave_ledger_consistent(
    migrated_pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, _ = migrated_pg_schema
    _seed_core_context(conn)
    _seed_policy_authorization(conn, authorization_check_id="chk_valid")
    conn.commit()

    # 1. Missing evidence (rejected)
    with pytest.raises(errors.RaiseException):
        with conn.transaction():
            _consume_claim(
                conn,
                consumption_record_id="cons_bad_1",
                dispatch_claim_id="dclaim_bad_1",
                root_request_id="req_bad_1",
                authorization_check_id="chk_missing",
                consumed_by_call_id="call_bad_1",
            )

    # 2. Policy bundle version drift (rejected)
    with pytest.raises(errors.RaiseException):
        with conn.transaction():
            _consume_claim(
                conn,
                consumption_record_id="cons_bad_2",
                dispatch_claim_id="dclaim_bad_2",
                root_request_id="req_bad_2",
                authorization_check_id="chk_valid",
                bound_policy_bundle_version="proc_policies_wrong",
                consumed_by_call_id="call_bad_2",
            )

    # 3. Valid evidenced NOT_REQUIRED consumption (committed)
    assert _consume_claim(conn, authorization_check_id="chk_valid") is True
    conn.commit()

    rows = conn.execute(
        """
        SELECT dispatch_claim_id, consumption_status, redispatch_or_reset_permitted,
               authorization_basis
          FROM dispatch_claim_ledger
        """
    ).fetchall()
    assert rows == [
        ("dclaim_req_9003", "CONSUMED_SINGLE_USE_LOCKED", False, "NOT_REQUIRED"),
    ]


# ---------------------------------------------------------------------------
# Group C — Pre-002 Upgrade & Missing-on-Disk Migration Check Regressions
# ---------------------------------------------------------------------------


def test_upgrade_001_to_002_preserves_existing_superseded_approvals(
    pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, schema_name = pg_schema
    db_url = _require_db_url()

    rc_001 = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(MIGRATIONS_DIR),
            "--schema",
            schema_name,
            "--target-version",
            "001_core",
        ]
    )
    assert rc_001 == 0
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))

    _seed_core_context(conn)
    _seed_approval_record(
        conn,
        approval_id="APR-LEG-02",
        approval_request_id="apr_leg_req",
        approval_status="APPROVED",
        record_version="apr_leg_v2",
        decision_seq=2,
    )
    conn.execute(
        """
        INSERT INTO approval_records (
            approval_id, approval_request_id, request_revision, approval_status,
            approval_level, bound_supplier_id, bound_amount, bound_currency,
            current_record_version, current_decision_record_seq,
            superseded_by_approval_id
        ) VALUES (
            'APR-LEG-01', 'apr_leg_req', 'rev_1', 'SUPERSEDED',
            'DIRECTOR', 'SUP-088', 12000.00, 'USD',
            'apr_leg_v1', 1,
            'APR-LEG-02'
        )
        """
    )
    conn.execute(
        """
        UPDATE approval_records
           SET supersedes_approval_id = 'APR-LEG-01'
         WHERE approval_id = 'APR-LEG-02'
        """
    )
    conn.commit()

    rc_002 = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(MIGRATIONS_DIR),
            "--schema",
            schema_name,
        ]
    )
    assert rc_002 == 0

    leg_01 = conn.execute(
        """
        SELECT approval_status, legacy_status_before_v002,
               superseded_by_approval_id, supersedes_approval_id,
               current_record_version, current_decision_record_seq
          FROM approval_records
         WHERE approval_id = 'APR-LEG-01'
        """
    ).fetchone()
    assert leg_01 == ("STALE_REVISION", "SUPERSEDED", "APR-LEG-02", None, "apr_leg_v1", 1)

    leg_02 = conn.execute(
        """
        SELECT approval_status, legacy_status_before_v002,
               superseded_by_approval_id, supersedes_approval_id,
               current_record_version, current_decision_record_seq
          FROM approval_records
         WHERE approval_id = 'APR-LEG-02'
        """
    ).fetchone()
    assert leg_02 == ("APPROVED", None, None, "APR-LEG-01", "apr_leg_v2", 2)

    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_leg_superseded",
        approval_required=True,
        authorization_basis="APPROVAL_GRANTED",
        proc_approval_policy_result="PASS",
        calculation_ref="calc_leg_01",
        evaluated_amount=Decimal("12000.00"),
        policy_threshold=Decimal("5000.00"),
        bound_approval_id="APR-LEG-01",
    )
    conn.commit()

    with pytest.raises(errors.RaiseException, match="ERR_STALE_RECORD_VERSION_AT_CONSUMPTION"):
        with conn.transaction():
            _consume_claim(
                conn,
                authorization_check_id="chk_leg_superseded",
                approval_id="APR-LEG-01",
                bound_approval_version="apr_leg_v1",
                bound_decision_seq=1,
            )
    assert _ledger_count(conn) == 0


def test_upgrade_001_to_002_handles_populated_and_nullable_legacy_ledger_rows(
    pg_schema: tuple[psycopg.Connection[Any], str],
) -> None:
    conn, schema_name = pg_schema
    db_url = _require_db_url()

    rc_001 = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(MIGRATIONS_DIR),
            "--schema",
            schema_name,
            "--target-version",
            "001_core",
        ]
    )
    assert rc_001 == 0
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))

    _seed_core_context(conn)
    conn.execute(
        """
        INSERT INTO dispatch_claim_ledger (
            consumption_record_id, dispatch_claim_id, root_request_id,
            request_revision, trace_id, preallocated_at_proposal_id,
            bound_authorization_check_id, bound_action_verdict,
            transition_state_event_id, resulting_state_revision_id,
            consumed_by_call_id,
            bound_supplier_record_version, observed_supplier_record_version_at_consumption,
            bound_approval_record_version, observed_approval_record_version_at_consumption,
            bound_decision_record_seq, observed_decision_record_seq_at_consumption,
            currentness_verified_at_consumption, stale_reason_code,
            consumption_status, redispatch_or_reset_permitted
        ) VALUES
        (
            'cons_leg_pop', 'dclaim_leg_pop', 'req_leg_pop',
            'rev_1', 'trace_9003', 'prop_leg_pop',
            'chk_leg_pop', 'ALLOW',
            'evt_leg_pop', 'srev_leg_pop',
            'call_leg_pop',
            'sup_rec_88_v2', 'sup_rec_88_v2',
            'apr_v1', 'apr_v1',
            1, 1,
            TRUE, NULL,
            'CONSUMED_SINGLE_USE_LOCKED', FALSE
        ),
        (
            'cons_leg_null', 'dclaim_leg_null', 'req_leg_null',
            'rev_1', 'trace_9003', 'prop_leg_null',
            'chk_leg_null', 'ALLOW',
            'evt_leg_null', 'srev_leg_null',
            'call_leg_null',
            'sup_rec_88_v2', 'sup_rec_88_v2',
            NULL, NULL,
            NULL, NULL,
            TRUE, NULL,
            'CONSUMED_SINGLE_USE_LOCKED', FALSE
        )
        """
    )
    conn.commit()

    rc_002 = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(MIGRATIONS_DIR),
            "--schema",
            schema_name,
        ]
    )
    assert rc_002 == 0

    row_a = conn.execute(
        """
        SELECT authorization_basis, legacy_evidence_review_required,
               bound_approval_record_version, observed_approval_record_version_at_consumption,
               bound_decision_record_seq, observed_decision_record_seq_at_consumption
          FROM dispatch_claim_ledger
         WHERE consumption_record_id = 'cons_leg_pop'
        """
    ).fetchone()
    assert row_a == ("APPROVAL_GRANTED", False, "apr_v1", "apr_v1", 1, 1)

    row_b = conn.execute(
        """
        SELECT authorization_basis, legacy_evidence_review_required,
               bound_approval_record_version, observed_approval_record_version_at_consumption,
               bound_decision_record_seq, observed_decision_record_seq_at_consumption
          FROM dispatch_claim_ledger
         WHERE consumption_record_id = 'cons_leg_null'
        """
    ).fetchone()
    assert row_b == ("LEGACY_UNRESOLVED_PRE_V002", True, None, None, None, None)

    view_rows = conn.execute(
        """
        SELECT consumption_record_id, authorization_basis, legacy_evidence_review_required
          FROM v_legacy_unresolved_dispatch_claims
         ORDER BY consumption_record_id
        """
    ).fetchall()
    assert view_rows == [("cons_leg_null", "LEGACY_UNRESOLVED_PRE_V002", True)]

    _seed_policy_authorization(
        conn,
        authorization_check_id="chk_post_notreq",
        root_request_id="req_post_notreq",
        proposal_id="prop_post_notreq",
        approval_required=False,
        authorization_basis="NOT_REQUIRED",
        proc_approval_policy_result="NOT_APPLICABLE",
        calculation_ref="calc_post_notreq",
    )
    conn.commit()

    assert (
        _consume_claim(
            conn,
            consumption_record_id="cons_post_notreq",
            dispatch_claim_id="dclaim_post_notreq",
            root_request_id="req_post_notreq",
            proposal_id="prop_post_notreq",
            authorization_check_id="chk_post_notreq",
            transition_state_event_id="evt_post_notreq",
            resulting_state_revision_id="srev_post_notreq",
            consumed_by_call_id="call_post_notreq",
        )
        is True
    )
    conn.commit()

    row_c = conn.execute(
        """
        SELECT authorization_basis, legacy_evidence_review_required, bound_calculation_ref
          FROM dispatch_claim_ledger
         WHERE consumption_record_id = 'cons_post_notreq'
        """
    ).fetchone()
    assert row_c == ("NOT_REQUIRED", False, "calc_post_notreq")

    view_rows_after = conn.execute(
        """
        SELECT consumption_record_id
          FROM v_legacy_unresolved_dispatch_claims
         ORDER BY consumption_record_id
        """
    ).fetchall()
    assert view_rows_after == [("cons_leg_null",)]


def test_check_detects_applied_migration_missing_from_disk_and_retains_all_check_modes(
    pg_schema: tuple[psycopg.Connection[Any], str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, schema_name = pg_schema
    db_url = _require_db_url()

    tmp_migrations = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, tmp_migrations)

    # 1. Apply ONLY 001_core -> --check fails due to pending 002
    assert (
        _mig.main(
            [
                "--database-url",
                db_url,
                "--migrations-dir",
                str(tmp_migrations),
                "--schema",
                schema_name,
                "--target-version",
                "001_core",
            ]
        )
        == 0
    )
    capsys.readouterr()

    rc_pending = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(tmp_migrations),
            "--schema",
            schema_name,
            "--check",
        ]
    )
    pending_out = json.loads(capsys.readouterr().out)
    assert rc_pending != 0
    assert pending_out["pending"] == ["002_approval_not_required_and_status_alignment"]
    assert pending_out["missing_from_disk"] == []

    # 2. Apply all migrations -> --check passes (exit 0)
    assert (
        _mig.main(
            [
                "--database-url",
                db_url,
                "--migrations-dir",
                str(tmp_migrations),
                "--schema",
                schema_name,
            ]
        )
        == 0
    )
    capsys.readouterr()

    rc_clean = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(tmp_migrations),
            "--schema",
            schema_name,
            "--check",
        ]
    )
    clean_out = json.loads(capsys.readouterr().out)
    assert rc_clean == 0
    assert clean_out["pending"] == []
    assert clean_out["drifted"] == []
    assert clean_out["missing_from_disk"] == []

    # 3. Delete 002 from disk -> --check fails non-zero and names missing version & file
    mig_002 = tmp_migrations / "002_approval_not_required_and_status_alignment.sql"
    original_002 = mig_002.read_text(encoding="utf-8")
    mig_002.unlink()

    rc_missing = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(tmp_migrations),
            "--schema",
            schema_name,
            "--check",
        ]
    )
    missing_capture = capsys.readouterr()
    missing_out = json.loads(missing_capture.out)
    assert rc_missing != 0
    assert missing_out["missing_from_disk"] == [
        {
            "version": "002_approval_not_required_and_status_alignment",
            "filename": "002_approval_not_required_and_status_alignment.sql",
        }
    ]
    assert "002_approval_not_required_and_status_alignment" in missing_capture.err
    assert "002_approval_not_required_and_status_alignment.sql" in missing_capture.err

    # 4. Restore 002 with 1 modified byte -> --check fails non-zero (checksum drift)
    mig_002.write_text(original_002 + " ", encoding="utf-8")

    rc_drifted = _mig.main(
        [
            "--database-url",
            db_url,
            "--migrations-dir",
            str(tmp_migrations),
            "--schema",
            schema_name,
            "--check",
        ]
    )
    drifted_out = json.loads(capsys.readouterr().out)
    assert rc_drifted != 0
    assert len(drifted_out["drifted"]) == 1
    assert drifted_out["drifted"][0]["version"] == "002_approval_not_required_and_status_alignment"
