"""Sensitive-field redaction helpers for TrustOps SDK."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from .trustops_sdk import REDACTED_PLACEHOLDER, SENSITIVE_KEY_NAMES


def redact_sensitive_fields(
    obj: Any,
    *,
    sensitive_keys: Collection[str] | None = None,
) -> Any:
    """Recursively redact configured secret keys while preserving payload structure."""
    key_set = (
        {k.lower() for k in sensitive_keys} if sensitive_keys is not None else SENSITIVE_KEY_NAMES
    )
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            if isinstance(key, str) and key.lower() in key_set:
                out[key] = REDACTED_PLACEHOLDER
            else:
                out[key] = redact_sensitive_fields(value, sensitive_keys=key_set)
        return out
    if isinstance(obj, list):
        return [redact_sensitive_fields(item, sensitive_keys=key_set) for item in obj]
    if isinstance(obj, tuple):
        return tuple(redact_sensitive_fields(item, sensitive_keys=key_set) for item in obj)
    return obj


__all__ = [
    "REDACTED_PLACEHOLDER",
    "SENSITIVE_KEY_NAMES",
    "redact_sensitive_fields",
]
