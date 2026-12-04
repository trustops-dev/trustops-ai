"""Deterministic paginated trace listing use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from trustops_platform.domain.trace_aggregate import TracePage
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork


class ListTracesUseCase:
    """Queries filtered, cursor-paginated trace summaries."""

    def __init__(self, uow_factory: Callable[[], PlatformUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    def execute(
        self,
        *,
        application_id: str | None = None,
        application_type: str | None = None,
        execution_status: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 25,
        cursor: str | None = None,
    ) -> TracePage:
        if limit < 1 or limit > 100:
            raise ValueError(f"limit must be between 1 and 100 inclusive, got {limit}")
        with self._uow_factory() as uow:
            return uow.traces.list_traces(
                application_id=application_id,
                application_type=application_type,
                execution_status=execution_status,
                from_ts=from_ts,
                to_ts=to_ts,
                limit=limit,
                cursor=cursor,
            )
