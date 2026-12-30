"""Liveness and PostgreSQL readiness probe routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from trustops_api.db import get_db_session
from trustops_api.schemas import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Process liveness check."""
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse)
def ready(session: Session = Depends(get_db_session)) -> ReadinessResponse | JSONResponse:  # noqa: B008
    """Database readiness probe executing SELECT 1 against PostgreSQL."""
    try:
        session.execute(text("SELECT 1")).scalar_one()
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "unavailable"},
        )
    return ReadinessResponse(status="ready", database="ok")
