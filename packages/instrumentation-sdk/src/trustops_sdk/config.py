"""Immutable configuration for the TrustOps Python Instrumentation SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .trustops_sdk import SENSITIVE_KEY_NAMES


@dataclass(frozen=True)
class SdkConfig:
    """Immutable SDK client configuration."""

    api_base_url: str
    application_id: str
    application_type: Literal["agent", "rag"]
    environment: Literal["dev", "test", "ci", "staging", "prod"] = "dev"
    ingestion_mode: Literal["LIVE_RUNTIME", "SEEDED_FAILURE_FIXTURE", "REPLAY_VERIFICATION"] = (
        "LIVE_RUNTIME"
    )
    schema_version: str = "1.18.0-draft"
    versions: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 10.0
    sensitive_keys: frozenset[str] = field(default_factory=lambda: frozenset(SENSITIVE_KEY_NAMES))
