"""Domain records and exceptions for TrustOps platform-core."""

from .application_registry import (
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ApplicationRecord,
    VersionRegistryConflictError,
    VersionRegistryEntry,
)
from .trace_aggregate import (
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    IngestionOutcome,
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
    "IngestionOutcome",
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
