"""FastAPI modular-monolith application factory for TrustOps AI."""

from __future__ import annotations

from fastapi import FastAPI

from .bootstrap import AppContainer
from .exception_handlers import register_exception_handlers
from .lifespan import make_lifespan
from .middleware import (
    CorrelationIdMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from .routers import (
    applications_router,
    decisions_router,
    health_router,
    traces_router,
)


def create_app(
    *,
    container: AppContainer | None = None,
    database_url: str | None = None,
    schema: str | None = None,
    environment: str | None = None,
) -> FastAPI:
    """Create and configure the TrustOps FastAPI modular-monolith application."""
    app = FastAPI(
        title="TrustOps AI Platform API",
        version="0.1.0",
        description=(
            "TrustOps AI ingestion, trace query, application registry, and Week 3 "
            "STUB_CONTRACT_TEST pre-tool policy check API. "
            "Authentication: None enforced in current revision; all endpoints are open."
        ),
        lifespan=make_lifespan(
            container=container,
            database_url=database_url,
            schema=schema,
            environment=environment,
        ),
    )

    if container is not None:
        app.state.container = container
        app.state.session_factory = container.session_factory

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(CorrelationIdMiddleware)

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(applications_router)
    app.include_router(traces_router)
    app.include_router(decisions_router)
    return app
