"""Contract tests validating Week 4 Compose dev/test stacks, Dockerfiles, and .env.example."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_DEFERRED_SERVICES = frozenset({"kafka", "redis", "celery", "neo4j", "qdrant", "weaviate"})


def _load_yaml(path: Path) -> dict[str, Any]:
    assert path.is_file(), f"Expected file to exist: {path}"
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), f"{path.name} must parse to a YAML mapping"
    return loaded


def test_compose_dev_configuration_matches_approved_baseline() -> None:
    compose = _load_yaml(REPO_ROOT / "compose.yml")
    services = compose.get("services")
    assert isinstance(services, dict)
    assert {"postgres", "migrations", "api", "dashboard"}.issubset(services.keys())
    assert FORBIDDEN_DEFERRED_SERVICES.isdisjoint({k.lower() for k in services})

    pg = services["postgres"]
    assert pg["image"] == "postgres:17"
    assert "healthcheck" in pg

    mig = services["migrations"]
    assert mig["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert "scripts/apply_migrations.py" in " ".join(mig["command"])

    api = services["api"]
    assert api["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert api["depends_on"]["migrations"]["condition"] == "service_completed_successfully"
    assert api["environment"]["TRUSTOPS_POLICY_MODE"] == "STUB_CONTRACT_TEST"
    assert "healthcheck" in api

    dash = services["dashboard"]
    assert dash["depends_on"]["api"]["condition"] == "service_healthy"
    assert dash["environment"]["TRUSTOPS_API_URL"] == "http://api:8000"


def test_compose_test_configuration_is_ephemeral_and_verifies_migrations() -> None:
    compose = _load_yaml(REPO_ROOT / "compose.test.yml")
    services = compose.get("services")
    assert isinstance(services, dict)
    assert {"postgres", "migrations", "api"}.issubset(services.keys())
    assert FORBIDDEN_DEFERRED_SERVICES.isdisjoint({k.lower() for k in services})

    pg = services["postgres"]
    assert pg["image"] == "postgres:17"
    assert "tmpfs" in pg
    assert "volumes" not in compose

    mig_cmd = " ".join(services["migrations"]["command"])
    assert "scripts/apply_migrations.py" in mig_cmd
    assert "--check" in mig_cmd

    api = services["api"]
    assert api["environment"]["TRUSTOPS_ENV"] == "test"
    assert api["environment"]["TRUSTOPS_POLICY_MODE"] == "STUB_CONTRACT_TEST"


def test_dockerfiles_and_env_example_enforce_non_root_and_no_real_secrets() -> None:
    api_df = (REPO_ROOT / "infra" / "docker" / "api" / "Dockerfile").read_text(encoding="utf-8")
    dash_df = (REPO_ROOT / "infra" / "docker" / "dashboard" / "Dockerfile").read_text(
        encoding="utf-8"
    )
    assert "FROM python:3.12-slim" in api_df
    assert "USER trustops" in api_df
    assert "trustops_api.main:create_app" in api_df
    assert "FROM node:24.21.0-slim" in dash_df
    assert "USER node" in dash_df

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for required_var in (
        "POSTGRES_USER=",
        "POSTGRES_PASSWORD=CHANGE_ME_LOCAL_DEV_ONLY",
        "POSTGRES_DB=",
        "DATABASE_URL=",
        "TRUSTOPS_ENV=",
        "TRUSTOPS_POLICY_MODE=STUB_CONTRACT_TEST",
        "TRUSTOPS_API_URL=",
    ):
        assert required_var in env_example
