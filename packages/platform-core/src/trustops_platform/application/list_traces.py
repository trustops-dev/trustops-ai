"""Deterministic paginated trace listing use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from trustops_platform.domain.trace_aggregate import (
    FAILURE_CLASSES_ENUM,
    InvalidFilterError,
    TracePage,
    TraceProjection,
)
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork


class ListTracesUseCase:
    """Queries filtered, paginated trace summaries."""

    def __init__(self, uow_factory: Callable[[], PlatformUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    def execute(
        self,
        *,
        application_id: str | None = None,
        application_type: str | None = None,
        application_version: str | None = None,
        execution_status: str | None = None,
        failure_class: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 25,
        cursor: str | None = None,
        page: int | None = None,
        page_size: int | None = None,
        projection: TraceProjection = "inference_safe",
    ) -> TracePage:
        effective_limit = page_size if page_size is not None else limit
        if effective_limit < 1 or effective_limit > 100:
            raise InvalidFilterError(
                f"page_size/limit must be between 1 and 100 inclusive, got {effective_limit}"
            )
        if page is not None and page < 1:
            raise InvalidFilterError(f"page must be >= 1, got {page}")
        if from_ts is not None and to_ts is not None and from_ts > to_ts:
            raise InvalidFilterError("started_from must be <= started_to.")
        if failure_class is not None and failure_class not in FAILURE_CLASSES_ENUM:
            raise InvalidFilterError(f"Unsupported failure_class filter: {failure_class!r}")
        if projection not in ("ui_detail", "inference_safe"):
            raise InvalidFilterError(f"Unsupported trace projection: {projection!r}")
        with self._uow_factory() as uow:
            return uow.traces.list_traces(
                application_id=application_id,
                application_type=application_type,
                application_version=application_version,
                execution_status=execution_status,
                failure_class=failure_class,
                from_ts=from_ts,
                to_ts=to_ts,
                limit=limit,
                cursor=cursor,
                page=page,
                page_size=page_size,
                projection=projection,
            )
