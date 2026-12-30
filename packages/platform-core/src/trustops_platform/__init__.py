"""Trace ingestion, storage, and synchronous platform orchestration."""

from .adapters.postgres import SqlAlchemyPlatformUnitOfWork
from .application import (
    GetTraceUseCase,
    IngestTraceUseCase,
    ListTracesUseCase,
    RegisterApplicationCommand,
    RegisterApplicationUseCase,
    RegisterVersionCommand,
)
from .domain import (
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ApplicationRecord,
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    IngestionOutcome,
    QuarantinedTraceRecord,
    StructuralTraceValidationError,
    TraceEventRecord,
    TraceNotFoundError,
    TracePage,
    TraceRecord,
    TraceSummary,
    VersionRegistryConflictError,
    VersionRegistryEntry,
)

__all__ = [
    "ApplicationAlreadyExistsError",
    "ApplicationNotFoundError",
    "ApplicationRecord",
    "ClaimConsumptionError",
    "ConflictingTraceReplayError",
    "GetTraceUseCase",
    "IngestTraceUseCase",
    "IngestionOutcome",
    "ListTracesUseCase",
    "QuarantinedTraceRecord",
    "RegisterApplicationCommand",
    "RegisterApplicationUseCase",
    "RegisterVersionCommand",
    "SqlAlchemyPlatformUnitOfWork",
    "StructuralTraceValidationError",
    "TraceEventRecord",
    "TraceNotFoundError",
    "TracePage",
    "TraceRecord",
    "TraceSummary",
    "VersionRegistryConflictError",
    "VersionRegistryEntry",
]
