"""FastAPI lifespan handler managing engine startup and disposal."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from .bootstrap import AppContainer, build_container


def make_lifespan(
    *,
    container: AppContainer | None = None,
    database_url: str | None = None,
    schema: str | None = None,
    environment: str | None = None,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Create a FastAPI lifespan context manager for container lifecycle."""

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        owns_engine = container is None
        active_container = container or build_container(
            database_url=database_url,
            schema=schema,
            environment=environment,
        )
        app.state.container = active_container
        app.state.session_factory = active_container.session_factory
        try:
            yield
        finally:
            if owns_engine:
                active_container.engine.dispose()

    return _lifespan
