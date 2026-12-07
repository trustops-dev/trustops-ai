"""Identifier, timestamp, and canonical digest helpers for TrustOps SDK."""

from __future__ import annotations

import datetime
import hashlib
import uuid
from typing import Any

from .validate_s1_01_schema_v1_11 import (
    canonical_json_bytes,
    compute_arguments_digest,
    compute_business_payload_sha256,
    compute_content_hash,
)


def generate_trace_id(prefix: str = "tr") -> str:
    """Return a globally unique TrustOps trace identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def generate_event_id(prefix: str = "evt") -> str:
    """Return a unique event identifier within a trace."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def generate_span_id(prefix: str = "sp") -> str:
    """Return a unique OpenTelemetry-compatible span identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted in ISO-8601 with trailing 'Z'."""
    return (
        datetime.datetime.now(datetime.UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def compute_canonical_digest(obj: Any) -> str:
    """Compute a `sha256:...` digest using trustops-canonical-json-v1."""
    return compute_arguments_digest(obj)


def compute_envelope_sha256(envelope: dict[str, Any]) -> str:
    """Compute a deterministic 64-char hex SHA-256 digest of a trace envelope."""
    return hashlib.sha256(canonical_json_bytes(envelope)).hexdigest()


__all__ = [
    "canonical_json_bytes",
    "compute_business_payload_sha256",
    "compute_canonical_digest",
    "compute_content_hash",
    "compute_envelope_sha256",
    "generate_event_id",
    "generate_span_id",
    "generate_trace_id",
    "utc_now_iso",
]
