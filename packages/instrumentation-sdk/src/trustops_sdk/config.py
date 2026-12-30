"""Immutable configuration for the TrustOps Python Instrumentation SDK."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Literal

from .trustops_sdk import SENSITIVE_KEY_NAMES

_VALID_APPLICATION_TYPES = frozenset({"agent", "rag"})
_VALID_ENVIRONMENTS = frozenset({"dev", "test", "ci", "staging", "prod"})
_VALID_INGESTION_MODES = frozenset(
    {"LIVE_RUNTIME", "SEEDED_FAILURE_FIXTURE", "REPLAY_VERIFICATION"}
)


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

    def __post_init__(self) -> None:
        if not isinstance(self.api_base_url, str):
            raise ValueError("api_base_url must be a non-empty http(s) URL string.")
        stripped_url = self.api_base_url.strip()
        if not stripped_url.startswith(("http://", "https://")) or len(stripped_url) <= len(
            "https://"
        ):
            raise ValueError("api_base_url must be a valid http:// or https:// URL.")
        if not isinstance(self.application_id, str) or not self.application_id.strip():
            raise ValueError("application_id must be a non-empty string.")
        if self.application_type not in _VALID_APPLICATION_TYPES:
            raise ValueError(
                f"application_type must be one of {sorted(_VALID_APPLICATION_TYPES)}, got {self.application_type!r}."
            )
        if self.environment not in _VALID_ENVIRONMENTS:
            raise ValueError(
                f"environment must be one of {sorted(_VALID_ENVIRONMENTS)}, got {self.environment!r}."
            )
        if self.ingestion_mode not in _VALID_INGESTION_MODES:
            raise ValueError(
                f"ingestion_mode must be one of {sorted(_VALID_INGESTION_MODES)}, got {self.ingestion_mode!r}."
            )
        if not isinstance(self.schema_version, str) or not self.schema_version.strip():
            raise ValueError("schema_version must be a non-empty string.")
        if (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a finite positive number.")
        if not isinstance(self.versions, dict):
            raise ValueError("versions must be a dictionary.")
        object.__setattr__(self, "versions", copy.deepcopy(self.versions))
        object.__setattr__(self, "sensitive_keys", frozenset(self.sensitive_keys))
