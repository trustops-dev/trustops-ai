"""Deterministic JSON and its digest (``trustops-canonical-json-v1``, OD-13).

The platform's schema validator uses the same encoding. Governance may not import it, so the few
lines are repeated here and a test compares the two.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any


def canonical_bytes(value: object, default: Callable[[Any], object] | None = None) -> bytes:
    """Sorted keys, no spaces, UTF-8. Raises ``TypeError`` or ``ValueError`` if not encodable."""
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
        default=default,
    )
    return encoded.encode("utf-8")


def digest(value: object, default: Callable[[Any], object] | None = None) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value, default)).hexdigest()
