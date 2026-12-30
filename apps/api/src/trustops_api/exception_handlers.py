"""Centralized HTTP exception handlers mapping domain errors to JSON responses."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from trustops_platform.domain import (
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    InvalidFilterError,
    StructuralTraceValidationError,
    TraceNotFoundError,
    VersionRegistryConflictError,
)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach deterministic JSON exception handlers to the FastAPI app."""

    @app.exception_handler(StructuralTraceValidationError)
    async def _handle_structural_validation(
        _request: Request, exc: StructuralTraceValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "code": "ERR_STRUCTURAL_VALIDATION_FAILED",
                "trace_id": exc.trace_id,
                "quarantine_id": exc.quarantine_id,
                "failure_codes": list(exc.failure_codes),
                "detail": exc.failure_details,
            },
        )

    @app.exception_handler(ConflictingTraceReplayError)
    async def _handle_conflicting_replay(
        _request: Request, exc: ConflictingTraceReplayError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "code": "ERR_CONFLICTING_TRACE_REPLAY",
                "trace_id": exc.trace_id,
                "existing_envelope_sha256": exc.existing_envelope_sha256,
                "conflicting_envelope_sha256": exc.conflicting_envelope_sha256,
            },
        )

    @app.exception_handler(TraceNotFoundError)
    async def _handle_trace_not_found(_request: Request, exc: TraceNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"code": "ERR_TRACE_NOT_FOUND", "trace_id": exc.trace_id},
        )

    @app.exception_handler(ApplicationAlreadyExistsError)
    async def _handle_app_exists(
        _request: Request, exc: ApplicationAlreadyExistsError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "code": "ERR_APPLICATION_ALREADY_EXISTS",
                "application_id": exc.application_id,
            },
        )

    @app.exception_handler(ApplicationNotFoundError)
    async def _handle_app_not_found(
        _request: Request, exc: ApplicationNotFoundError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={
                "code": "ERR_APPLICATION_NOT_FOUND",
                "application_id": exc.application_id,
            },
        )

    @app.exception_handler(VersionRegistryConflictError)
    async def _handle_version_conflict(
        _request: Request, exc: VersionRegistryConflictError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "code": "ERR_VERSION_REGISTRY_CONFLICT",
                "application_id": exc.application_id,
                "artifact_kind": exc.artifact_kind,
                "version_tag": exc.version_tag,
            },
        )

    @app.exception_handler(ClaimConsumptionError)
    async def _handle_claim_error(_request: Request, exc: ClaimConsumptionError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"code": exc.error_code, "detail": exc.message},
        )

    @app.exception_handler(InvalidFilterError)
    async def _handle_invalid_filter(_request: Request, exc: InvalidFilterError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"code": "ERR_INVALID_QUERY_FILTER", "detail": str(exc)},
        )

    @app.exception_handler(ValueError)
    async def _handle_value_error(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"code": "ERR_INVALID_REQUEST", "detail": str(exc)},
        )
