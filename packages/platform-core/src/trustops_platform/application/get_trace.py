"""Trace detail retrieval use case supporting projection isolation."""

from __future__ import annotations

from collections.abc import Callable

from trustops_platform.domain.trace_aggregate import (
    TraceNotFoundError,
    TraceProjection,
    TraceRecord,
)
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork


class GetTraceUseCase:
    """Loads a trace by trace_id under either ui_detail or inference_safe projection."""

    def __init__(self, uow_factory: Callable[[], PlatformUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    def execute(
        self,
        trace_id: str,
        *,
        projection: TraceProjection = "ui_detail",
    ) -> TraceRecord:
        if projection not in ("ui_detail", "inference_safe"):
            raise ValueError(f"Unsupported trace projection: {projection!r}")
        with self._uow_factory() as uow:
            trace = uow.traces.get_trace(trace_id, projection=projection)
            if trace is None:
                raise TraceNotFoundError(trace_id)
            return trace
