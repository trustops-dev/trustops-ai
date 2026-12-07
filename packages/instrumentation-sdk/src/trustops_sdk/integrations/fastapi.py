"""FastAPI correlation and trace header helpers."""

from __future__ import annotations

import uuid
from collections.abc import Mapping

CORRELATION_ID_HEADER = "X-Correlation-ID"
TRACE_ID_HEADER = "X-TrustOps-Trace-ID"


def extract_correlation_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Extract or generate correlation and trace propagation headers."""
    lowered = {k.lower(): v for k, v in headers.items()}
    correlation_id = lowered.get(CORRELATION_ID_HEADER.lower()) or uuid.uuid4().hex
    out = {CORRELATION_ID_HEADER: correlation_id}
    trace_id = lowered.get(TRACE_ID_HEADER.lower())
    if trace_id:
        out[TRACE_ID_HEADER] = trace_id
    return out


def build_correlation_headers(
    correlation_id: str,
    *,
    trace_id: str | None = None,
) -> dict[str, str]:
    """Construct outbound HTTP headers propagating correlation and trace IDs."""
    headers = {CORRELATION_ID_HEADER: correlation_id}
    if trace_id is not None:
        headers[TRACE_ID_HEADER] = trace_id
    return headers
