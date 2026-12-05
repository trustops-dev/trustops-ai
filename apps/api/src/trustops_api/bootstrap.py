"""Composition root wiring database sessions, repositories, and use cases."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from trustops_api.db import create_db_engine, create_session_factory
from trustops_platform.adapters.postgres import SqlAlchemyPlatformUnitOfWork
from trustops_platform.application import (
    GetTraceUseCase,
    IngestTraceUseCase,
    ListTracesUseCase,
    RegisterApplicationUseCase,
)
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork


@dataclass(frozen=True)
class AppContainer:
    """Dependency container owned by the FastAPI application instance."""

    engine: Engine
    session_factory: sessionmaker[Session]
    uow_factory: Callable[[], PlatformUnitOfWork]
    register_application: RegisterApplicationUseCase
    ingest_trace: IngestTraceUseCase
    get_trace: GetTraceUseCase
    list_traces: ListTracesUseCase
    environment: str


def build_container(
    *,
    database_url: str | None = None,
    schema: str | None = None,
    environment: str | None = None,
) -> AppContainer:
    """Build a fully wired AppContainer backed by PostgreSQL."""
    engine = create_db_engine(database_url=database_url, schema=schema)
    session_factory = create_session_factory(engine)

    def _uow_factory() -> PlatformUnitOfWork:
        return SqlAlchemyPlatformUnitOfWork(session_factory)

    resolved_env = environment or os.environ.get("TRUSTOPS_ENV", "test")
    return AppContainer(
        engine=engine,
        session_factory=session_factory,
        uow_factory=_uow_factory,
        register_application=RegisterApplicationUseCase(_uow_factory),
        ingest_trace=IngestTraceUseCase(_uow_factory, producer_build_ref="trustops-api-v1"),
        get_trace=GetTraceUseCase(_uow_factory),
        list_traces=ListTracesUseCase(_uow_factory),
        environment=resolved_env,
    )
