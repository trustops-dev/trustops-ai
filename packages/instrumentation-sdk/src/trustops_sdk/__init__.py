"""TrustOps AI Python Instrumentation SDK package."""

from . import validate_s1_01_schema_v1_11 as schema_validator
from .client import PolicyBindingMismatchError, TrustOpsClient
from .config import SdkConfig
from .context import EventEmitter, TraceContext
from .exporters import HttpExportError, HttpTraceExporter, JsonlTraceExporter, OTelSpanMapper
from .identifiers import (
    compute_canonical_digest,
    compute_content_hash,
    compute_envelope_sha256,
    generate_event_id,
    generate_span_id,
    generate_trace_id,
    utc_now_iso,
)
from .integrations import (
    ProcurementRuntimeEmitter,
    RagPipelineTraceAdapter,
    RagRuntimeEmitter,
    build_correlation_headers,
    extract_correlation_headers,
)
from .redaction import REDACTED_PLACEHOLDER, SENSITIVE_KEY_NAMES, redact_sensitive_fields
from .span_builder import SpanBuilder, SpanEnvelope
from .trustops_sdk import (
    SDK_VERSION,
    InMemoryIngestionGate,
    OTelGenAIMapper,
    PreToolPolicyStubClient,
    SqliteTransactionalClaimGate,
    run_week2_sdk_self_test,
)
from .validate_s1_01_schema_v1_11 import (
    EnvelopeValidationResult,
    validate_trace_envelope,
)

__all__ = [
    "EnvelopeValidationResult",
    "EventEmitter",
    "HttpExportError",
    "HttpTraceExporter",
    "InMemoryIngestionGate",
    "JsonlTraceExporter",
    "OTelGenAIMapper",
    "OTelSpanMapper",
    "PolicyBindingMismatchError",
    "PreToolPolicyStubClient",
    "ProcurementRuntimeEmitter",
    "REDACTED_PLACEHOLDER",
    "RagPipelineTraceAdapter",
    "RagRuntimeEmitter",
    "SDK_VERSION",
    "SENSITIVE_KEY_NAMES",
    "SdkConfig",
    "SpanBuilder",
    "SpanEnvelope",
    "SqliteTransactionalClaimGate",
    "TraceContext",
    "TrustOpsClient",
    "build_correlation_headers",
    "compute_canonical_digest",
    "compute_content_hash",
    "compute_envelope_sha256",
    "extract_correlation_headers",
    "generate_event_id",
    "generate_span_id",
    "generate_trace_id",
    "redact_sensitive_fields",
    "run_week2_sdk_self_test",
    "schema_validator",
    "utc_now_iso",
    "validate_trace_envelope",
]
