"""Real PostgreSQL tests on disposable databases, never the application's database."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "scripts/db/migrate.py"


def psql(env: dict[str, str], sql: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["psql", "-X", "-w", "-v", "ON_ERROR_STOP=1", "-qAt", "-c", sql],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def query(env: dict[str, str], sql: str) -> str:
    result = psql(env, sql)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def migrate(env: dict[str, str], directory: Path | None = None) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(RUNNER), "--apply"]
    if directory is not None:
        command.extend(["--directory", str(directory)])
    return subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=60)


@pytest.fixture
def database() -> Iterator[dict[str, str]]:
    if os.environ.get("TRUSTOPS_DATABASE_TESTS") != "1":
        pytest.fail("Set TRUSTOPS_DATABASE_TESTS=1 only for an isolated PostgreSQL test instance")
    if not all(os.environ.get(key) for key in ("PGHOST", "PGDATABASE", "PGUSER")):
        pytest.fail("Explicit PGHOST, PGDATABASE and PGUSER are required")
    admin = os.environ.copy()
    name = "trustops_migration_test_" + uuid.uuid4().hex
    query(admin, f'CREATE DATABASE "{name}"')
    env = {**admin, "PGDATABASE": name}
    try:
        yield env
    finally:
        query(admin, f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def ready(database: dict[str, str]) -> dict[str, str]:
    result = migrate(database)
    assert result.returncode == 0, result.stderr
    return database


def test_fresh_apply_and_repeat(ready: dict[str, str]) -> None:
    assert (
        query(ready, "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")
        == "001,002"
    )
    before = query(ready, "SELECT string_agg(sha256, ',' ORDER BY version) FROM schema_migrations")
    result = migrate(ready)
    assert result.returncode == 0, result.stderr
    assert "Already applied" in result.stdout
    assert (
        query(ready, "SELECT string_agg(sha256, ',' ORDER BY version) FROM schema_migrations")
        == before
    )


def test_upgrade_preserves_existing_rows(database: dict[str, str], tmp_path: Path) -> None:
    shutil.copyfile(ROOT / "migrations/001_core.sql", tmp_path / "001_core.sql")
    assert migrate(database, tmp_path).returncode == 0
    query(database, "INSERT INTO applications VALUES ('retained', 'agent', 'Test', 'test', NOW())")
    result = migrate(database)
    assert result.returncode == 0, result.stderr
    assert (
        query(database, "SELECT count(*) FROM applications WHERE application_id='retained'") == "1"
    )
    assert query(database, "SELECT count(*) FROM schema_migrations") == "2"


def test_changed_applied_migration_rejected(ready: dict[str, str], tmp_path: Path) -> None:
    for file in (ROOT / "migrations").glob("*.sql"):
        shutil.copyfile(file, tmp_path / file.name)
    file = tmp_path / "001_core.sql"
    file.write_text("-- changed\n" + file.read_text(encoding="utf8"), encoding="utf8", newline="\n")
    result = migrate(ready, tmp_path)
    assert result.returncode != 0
    assert "checksum changed" in result.stderr
    assert query(ready, "SELECT count(*) FROM schema_migrations") == "2"


def test_missing_applied_migration_rejected(ready: dict[str, str], tmp_path: Path) -> None:
    shutil.copyfile(ROOT / "migrations/001_core.sql", tmp_path / "001_core.sql")
    result = migrate(ready, tmp_path)
    assert result.returncode != 0
    assert "migration missing" in result.stderr


def test_failure_rolls_back_schema_and_ledger(database: dict[str, str], tmp_path: Path) -> None:
    shutil.copyfile(ROOT / "migrations/001_core.sql", tmp_path / "001_core.sql")
    (tmp_path / "002_fail.sql").write_text(
        "BEGIN;\nCREATE TABLE partial_change(id INT);\nSELECT 1/0;\nCOMMIT;\n", encoding="utf8"
    )
    result = migrate(database, tmp_path)
    assert result.returncode != 0
    assert (
        query(
            database,
            "SELECT to_regclass('public.applications') IS NULL AND to_regclass('public.schema_migrations') IS NULL AND to_regclass('public.partial_change') IS NULL",
        )
        == "t"
    )


@pytest.mark.parametrize("empty_ledger", [False, True])
def test_untracked_database_not_silently_adopted(
    database: dict[str, str], empty_ledger: bool
) -> None:
    query(database, "CREATE TABLE preexisting(id INT)")
    if empty_ledger:
        query(
            database,
            "CREATE TABLE schema_migrations(version TEXT PRIMARY KEY, filename TEXT, sha256 CHAR(64), applied_at TIMESTAMPTZ)",
        )
    result = migrate(database)
    assert result.returncode != 0
    assert "explicit baseline review required" in result.stderr
    assert query(database, "SELECT to_regclass('public.applications') IS NULL") == "t"


def seed(env: dict[str, str], case: str) -> None:
    required = case not in {"not_required", "not_required_stale_supplier", "unexpected_approval"}
    snapshot: dict[str, Any] = {
        "tool_name": "create_purchase_order",
        "proposal_id": "proposal",
        "root_request_id": "root",
        "request_revision": "rev",
        "resulting_dispatch_state_revision": "state",
        "supplier_evidence_ref": {
            "supplier_id": "supplier",
            "supplier_record_version": "supplier-v1",
        },
        "dispatch_claim": {
            "dispatch_claim_id": "claim",
            "bound_approval_record_version": "approval-v1" if required else None,
        },
        "calculation_evidence_ref": {"approval_required": required},
        "approval_evidence_ref": {
            "approval_id": "approval",
            "approval_record_version": "approval-v1",
            "decision_record_seq": 1,
            "trusted_source_verified": True,
        }
        if required
        else None,
    }
    if case == "unknown_requirement":
        del snapshot["calculation_evidence_ref"]["approval_required"]
    if case == "string_requirement":
        snapshot["calculation_evidence_ref"]["approval_required"] = "false"
    if case == "wrong_binding":
        snapshot["root_request_id"] = "different-root"
    attributes = {
        "check_id": "check",
        "target_proposal_id": "proposal",
        "action_verdict": "BLOCK" if case == "blocked_check" else "ALLOW",
        "authorization_snapshot": snapshot,
    }
    payload = json.dumps(attributes).replace("'", "''")
    query(
        env,
        """INSERT INTO applications(application_id, application_type, display_name, owner_team)
        VALUES ('app', 'agent', 'Test', 'test');
        INSERT INTO traces(trace_id,schema_version,application_id,application_type,ingestion_mode,environment,
            started_at,completed_at,total_latency_ms,execution_status,last_app_state,root_request_id,request_revision,
            envelope_sha256,versions_json,metadata_availability_json,request_json,execution_budget_telemetry_json)
        VALUES ('trace','1.18.0-draft','app','agent','REPLAY_VERIFICATION','test',NOW(),NOW(),0,'COMPLETED',
            'PO_CREATION','root','rev',repeat('a',64),'{}','{}','{}','{}');
        INSERT INTO supplier_records(supplier_id,display_name,status,raw_status,current_record_version,directory_version)
        VALUES ('supplier','Test','APPROVED','APPROVED','supplier-v1','directory-v1');""",
    )
    if required and case != "missing_approval":
        query(
            env,
            """INSERT INTO approval_records(approval_id,approval_request_id,request_revision,approval_status,
            approval_level,bound_supplier_id,bound_amount,bound_currency,current_record_version,current_decision_record_seq)
            VALUES ('approval','approval-request','rev','APPROVED','manager','supplier',6000,'USD','approval-v1',1)""",
        )
    if case != "missing_check":
        query(
            env,
            f"INSERT INTO trace_events(trace_id,event_id,sequence_number,timestamp,event_type,step_name,actor,status,attributes_json) VALUES ('trace','check-event',1,NOW(),'policy_check','check','synthetic-test','COMPLETED','{payload}'::jsonb)",
        )
    if case in {"stale_supplier", "not_required_stale_supplier"}:
        query(env, "UPDATE supplier_records SET current_record_version='supplier-v2'")
    if case == "stale_approval":
        query(env, "UPDATE approval_records SET current_record_version='approval-v2'")
    if case == "revoked_approval":
        query(env, "UPDATE approval_records SET approval_status='DENIED'")
    if case == "superseded_approval":
        query(env, "UPDATE approval_records SET superseded_by_approval_id='approval'")


def consume(case: str) -> str:
    absent = case in {
        "not_required",
        "not_required_stale_supplier",
        "caller_omits_required_approval",
    }
    approval_args = "NULL,NULL,NULL" if absent else "'approval','approval-v1',1"
    return (
        "SELECT fn_consume_dispatch_claim_atomic('consumption','claim','root','rev','trace','proposal','check','transition','state','call','supplier','supplier-v1',"
        + approval_args
        + ")"
    )


@pytest.mark.parametrize(
    "case,success",
    [
        ("required", True),
        ("not_required", True),
        ("missing_approval", False),
        ("caller_omits_required_approval", False),
        ("unexpected_approval", False),
        ("unknown_requirement", False),
        ("string_requirement", False),
        ("wrong_binding", False),
        ("stale_supplier", False),
        ("not_required_stale_supplier", False),
        ("stale_approval", False),
        ("revoked_approval", False),
        ("superseded_approval", False),
        ("missing_check", False),
        ("blocked_check", False),
    ],
)
def test_claim_paths(ready: dict[str, str], case: str, success: bool) -> None:
    seed(ready, case)
    result = psql(ready, consume(case))
    assert (result.returncode == 0) == success, result.stderr
    assert query(ready, "SELECT count(*) FROM dispatch_claim_ledger") == ("1" if success else "0")
    if case == "not_required":
        assert (
            query(
                ready,
                "SELECT bound_approval_record_version IS NULL AND observed_approval_record_version_at_consumption IS NULL AND bound_decision_record_seq IS NULL AND observed_decision_record_seq_at_consumption IS NULL FROM dispatch_claim_ledger",
            )
            == "t"
        )


def test_concurrent_claim_consumed_once(ready: dict[str, str]) -> None:
    seed(ready, "not_required")
    command = [
        "psql",
        "-X",
        "-w",
        "-v",
        "ON_ERROR_STOP=1",
        "-qAt",
        "-c",
        "BEGIN;" + consume("not_required") + ";SELECT pg_sleep(0.2);COMMIT;",
    ]
    processes = [
        subprocess.Popen(
            command, env=ready, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for _ in range(2)
    ]
    results = [(process.communicate(timeout=30), process.returncode) for process in processes]
    assert sum(code == 0 for _, code in results) == 1, results
    assert query(ready, "SELECT count(*) FROM dispatch_claim_ledger") == "1"
