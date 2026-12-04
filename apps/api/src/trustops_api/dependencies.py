"""FastAPI dependency providers."""

from __future__ import annotations

from fastapi import Request

from trustops_platform.application import (
    GetTraceUseCase,
    IngestTraceUseCase,
    ListTracesUseCase,
    RegisterApplicationUseCase,
)

from .bootstrap import AppContainer


def get_container(request: Request) -> AppContainer:
    """Return the application container from FastAPI state."""
    container: AppContainer = request.app.state.container
    return container


def get_register_application_use_case(request: Request) -> RegisterApplicationUseCase:
    return get_container(request).register_application


def get_ingest_trace_use_case(request: Request) -> IngestTraceUseCase:
    return get_container(request).ingest_trace


def get_trace_use_case(request: Request) -> GetTraceUseCase:
    return get_container(request).get_trace


def get_list_traces_use_case(request: Request) -> ListTracesUseCase:
    return get_container(request).list_traces
