"""PostgreSQL SQLAlchemy 2.0 adapters for TrustOps platform-core."""

from .application_repository import PostgresApplicationRepository
from .models import (
    ApplicationModel,
    ApprovalRecordModel,
    DispatchClaimLedgerModel,
    PlatformBase,
    PolicyAuthorizationRecordModel,
    QuarantinedTraceRejectModel,
    SupplierRecordModel,
    TraceEventModel,
    TraceModel,
    VersionRegistryModel,
)
from .trace_repository import PostgresTraceRepository
from .unit_of_work import SqlAlchemyPlatformUnitOfWork

__all__ = [
    "ApplicationModel",
    "ApprovalRecordModel",
    "DispatchClaimLedgerModel",
    "PlatformBase",
    "PolicyAuthorizationRecordModel",
    "PostgresApplicationRepository",
    "PostgresTraceRepository",
    "QuarantinedTraceRejectModel",
    "SqlAlchemyPlatformUnitOfWork",
    "SupplierRecordModel",
    "TraceEventModel",
    "TraceModel",
    "VersionRegistryModel",
]
