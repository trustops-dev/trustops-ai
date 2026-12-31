"""Framework and runtime integration helpers for TrustOps SDK."""

from .agent_runtime import ProcurementRuntimeEmitter
from .fastapi import (
    CORRELATION_ID_HEADER,
    TRACE_ID_HEADER,
    build_correlation_headers,
    extract_correlation_headers,
)
from .rag_runtime import RagPipelineTraceAdapter, RagRuntimeEmitter

__all__ = [
    "CORRELATION_ID_HEADER",
    "ProcurementRuntimeEmitter",
    "RagPipelineTraceAdapter",
    "RagRuntimeEmitter",
    "TRACE_ID_HEADER",
    "build_correlation_headers",
    "extract_correlation_headers",
]
