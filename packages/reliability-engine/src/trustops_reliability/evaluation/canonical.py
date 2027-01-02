"""Dependency-free canonical JSON domain validator and SHA-256 digest helper.

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/evaluation/canonical.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)

Implements ``trustops-canonical-json-v1`` validation and argument digest
computation without importing ``trustops_sdk`` (preserving Import Linter
independence between ``trustops_reliability`` and ``trustops_sdk``).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from typing import Any

__all__ = [
    "CANONICAL_JSON_V1_VERSION",
    "CanonicalJsonError",
    "canonical_json_bytes",
    "compute_arguments_digest",
    "inspect_canonical_json_domain",
    "validate_canonical_json_domain",
]

CANONICAL_JSON_V1_VERSION = "trustops-canonical-json-v1"
_ASCII_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1


class CanonicalJsonError(ValueError):
    """Raised when a value violates the ``trustops-canonical-json-v1`` domain."""


def _is_valid_utf8_nfc(value: str) -> bool:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return unicodedata.normalize("NFC", value) == value


def _collect_domain_violations(
    obj: Any,
    *,
    allow_floats: bool,
    path: str,
    violations: list[str],
) -> None:
    if obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, int):
        if not (_INT64_MIN <= obj <= _INT64_MAX):
            violations.append(
                f"{path}: integer out of signed 64-bit bounds "
                f"(bit_length={obj.bit_length()}, negative={obj < 0})"
            )
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            violations.append(f"{path}: non-finite float ({obj!r}) is forbidden")
        elif not allow_floats:
            violations.append(f"{path}: raw float ({obj!r}) is forbidden when allow_floats=False")
        return
    if isinstance(obj, str):
        if not _is_valid_utf8_nfc(obj):
            violations.append(f"{path}: string must be NFC Unicode without unpaired surrogates")
        return
    if isinstance(obj, list):
        for index, item in enumerate(obj):
            _collect_domain_violations(
                item,
                allow_floats=allow_floats,
                path=f"{path}[{index}]",
                violations=violations,
            )
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str) or _ASCII_KEY_RE.fullmatch(key) is None:
                violations.append(f"{path}: dictionary key {key!r} must match ^[A-Za-z0-9_.-]+$")
                continue
            _collect_domain_violations(
                value,
                allow_floats=allow_floats,
                path=f"{path}.{key}",
                violations=violations,
            )
        return
    violations.append(f"{path}: unsupported Python type {type(obj).__name__}")


def inspect_canonical_json_domain(
    obj: Any,
    allow_floats: bool = False,
) -> tuple[str, ...]:
    """Return human-readable canonical JSON domain violations (empty tuple when valid)."""
    violations: list[str] = []
    _collect_domain_violations(obj, allow_floats=allow_floats, path="$", violations=violations)
    return tuple(violations)


def validate_canonical_json_domain(obj: Any, allow_floats: bool = False) -> bool:
    """Return True iff ``obj`` satisfies ``trustops-canonical-json-v1``."""
    return len(inspect_canonical_json_domain(obj, allow_floats=allow_floats)) == 0


def canonical_json_bytes(
    obj: Any,
    enforce_domain: bool = True,
    allow_floats: bool = False,
) -> bytes:
    """Serialize ``obj`` to UTF-8 compact sorted-key canonical JSON bytes."""
    if enforce_domain:
        violations = inspect_canonical_json_domain(obj, allow_floats=allow_floats)
        if violations:
            raise CanonicalJsonError(
                f"ERR_CANONICAL_JSON_DOMAIN_VIOLATION: {'; '.join(violations)}"
            )
    serialized = json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return serialized.encode("utf-8")


def compute_arguments_digest(
    obj: Any,
    *,
    enforce_domain: bool = True,
    allow_floats: bool = False,
) -> str:
    """Return ``sha256:<64-hex>`` over the canonical JSON encoding of ``obj``."""
    payload_bytes = canonical_json_bytes(
        obj,
        enforce_domain=enforce_domain,
        allow_floats=allow_floats,
    )
    return "sha256:" + hashlib.sha256(payload_bytes).hexdigest()
