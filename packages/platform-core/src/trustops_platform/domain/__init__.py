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

__all__ = [
    "ApplicationAlreadyExistsError",
    "ApplicationNotFoundError",
    "ApplicationRecord",
    "ClaimConsumptionError",
    "ConflictingTraceReplayError",
    "FAILURE_CLASSES_ENUM",
    "IngestionOutcome",
    "InvalidFilterError",
    "QuarantinedTraceRecord",
    "StructuralTraceValidationError",
    "TraceEventRecord",
    "TraceNotFoundError",
    "TracePage",
    "TraceProjection",
    "TraceRecord",
    "TraceSummary",
    "VersionRegistryConflictError",
    "VersionRegistryEntry",
]
