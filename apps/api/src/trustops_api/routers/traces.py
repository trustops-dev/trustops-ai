"""Trace ingestion and query HTTP routes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse

from trustops_api.dependencies import (
    get_ingest_trace_use_case,
    get_list_traces_use_case,
    get_trace_use_case,
)
from trustops_api.schemas import (
    TraceDetailResponse,
    TraceEventResponse,
    TraceIngestionResponse,
    TraceListResponse,
    TraceSummaryResponse,
)
from trustops_platform.application import (
    GetTraceUseCase,
    IngestTraceUseCase,
    ListTracesUseCase,
)
from trustops_platform.domain import TraceRecord

router = APIRouter(prefix="/api/v1/traces", tags=["traces"])


def _to_trace_detail_response(trace: TraceRecord) -> TraceDetailResponse:
    return TraceDetailResponse(
        trace_id=trace.trace_id,
        schema_version=trace.schema_version,
        application_id=trace.application_id,
        application_type=trace.application_type,
        ingestion_mode=trace.ingestion_mode,
        is_partial_walkthrough=trace.is_partial_walkthrough,
        environment=trace.environment,
        started_at=trace.started_at,
        completed_at=trace.completed_at,
        total_latency_ms=trace.total_latency_ms,
        execution_status=trace.execution_status,
        last_app_state=trace.last_app_state,
        last_rag_stage=trace.last_rag_stage,
        root_request_id=trace.root_request_id,
        request_revision=trace.request_revision,
        business_payload_sha256=trace.business_payload_sha256,
        envelope_sha256=trace.envelope_sha256,
        versions=trace.versions,
        metadata_availability=trace.metadata_availability,
        request=trace.request,
        execution_budget_telemetry=trace.execution_budget_telemetry,
        scenario_metadata=trace.scenario_metadata,
        ingested_at=trace.ingested_at,
        events=[
            TraceEventResponse(
                event_id=ev.event_id,
                trace_id=ev.trace_id,
                sequence_number=ev.sequence_number,
                timestamp=ev.timestamp,
                event_type=ev.event_type,
                step_name=ev.step_name,
                actor=ev.actor,
                parent_event_id=ev.parent_event_id,
                span_id=ev.span_id,
                parent_span_id=ev.parent_span_id,
                latency_ms=ev.latency_ms,
                status=ev.status,
                attributes=ev.attributes,
            )
            for ev in trace.events
        ],
    )


@router.post("", response_model=TraceIngestionResponse)
def ingest_trace(
    payload: Annotated[dict[str, Any], Body(...)],
    use_case: IngestTraceUseCase = Depends(get_ingest_trace_use_case),  # noqa: B008
) -> JSONResponse:
    outcome = use_case.execute(payload)
    http_status = 201 if outcome.status == "CREATED" else 200
    body = TraceIngestionResponse(
        status=outcome.status,
        trace_id=outcome.trace_id,
        envelope_sha256=outcome.envelope_sha256,
    )
    return JSONResponse(status_code=http_status, content=body.model_dump())


@router.get("", response_model=TraceListResponse)
def list_traces(
    application_id: Annotated[str | None, Query()] = None,
    application_type: Annotated[Literal["agent", "rag"] | None, Query()] = None,
    execution_status: Annotated[str | None, Query()] = None,
    failure_class: Annotated[str | None, Query()] = None,
    from_ts: Annotated[datetime | None, Query()] = None,
    to_ts: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query()] = None,
    projection: Literal["inference_safe", "ui_detail"] = Query(default="inference_safe"),
    use_case: ListTracesUseCase = Depends(get_list_traces_use_case),  # noqa: B008
) -> TraceListResponse:
    page = use_case.execute(
        application_id=application_id,
        application_type=application_type,
        execution_status=execution_status,
        failure_class=failure_class,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        cursor=cursor,
        projection=projection,
    )
    return TraceListResponse(
        items=[
            TraceSummaryResponse(
                trace_id=item.trace_id,
                application_id=item.application_id,
                application_type=item.application_type,
                application_version=item.application_version,
                started_at=item.started_at,
                completed_at=item.completed_at,
                total_latency_ms=item.total_latency_ms,
                execution_status=item.execution_status,
                ingestion_mode=item.ingestion_mode,
                environment=item.environment,
                event_count=item.event_count,
                last_app_state=item.last_app_state,
                last_rag_stage=item.last_rag_stage,
                scenario_metadata=item.scenario_metadata,
            )
            for item in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.get("/{trace_id}", response_model=TraceDetailResponse)
def get_trace(
    trace_id: str,
    projection: Literal["ui_detail", "inference_safe"] = Query(default="ui_detail"),
    use_case: GetTraceUseCase = Depends(get_trace_use_case),  # noqa: B008
) -> TraceDetailResponse:
    trace = use_case.execute(trace_id, projection=projection)
    return _to_trace_detail_response(trace)
