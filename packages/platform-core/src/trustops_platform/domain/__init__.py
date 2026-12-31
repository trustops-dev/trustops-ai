"""Domain records and exceptions for TrustOps platform-core."""

from .application_registry import (
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ApplicationRecord,
    VersionRegistryConflictError,
    VersionRegistryEntry,
)
from .trace_aggregate import (
    FAILURE_CLASSES_ENUM,
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    IngestionOutcome,
    InvalidFilterError,
    QuarantinedTraceRecord,
    StructuralTraceValidationError,
    TraceEventRecord,
    TraceNotFoundError,
    TracePage,
    TraceProjection,
    TraceRecord,
    TraceSummary,
)
from .trace_completeness import (
    BatchCompletenessReport,
    EvidenceCompleteness,
    MissingEventEntry,
    TraceCompletenessReport,
    measure_batch_completeness,
    measure_trace_completeness,
)

__all__ = [
    "ApplicationAlreadyExistsError",
    "ApplicationNotFoundError",
    "ApplicationRecord",
    "BatchCompletenessReport",
    "ClaimConsumptionError",
    "ConflictingTraceReplayError",
    "EvidenceCompleteness",
    "FAILURE_CLASSES_ENUM",
    "IngestionOutcome",
    "InvalidFilterError",
    "MissingEventEntry",
    "QuarantinedTraceRecord",
    "StructuralTraceValidationError",
    "TraceCompletenessReport",
    "TraceEventRecord",
    "TraceNotFoundError",
    "TracePage",
    "TraceProjection",
    "TraceRecord",
    "TraceSummary",
    "VersionRegistryConflictError",
    "VersionRegistryEntry",
    "measure_batch_completeness",
    "measure_trace_completeness",
]
