"""PostgreSQL implementation of TraceRepository."""

from __future__ import annotations

import base64
import copy
import json
import re
from datetime import UTC, datetime
from typing import Any, Literal, cast

from sqlalchemy import and_, column, exists, func, insert, or_, select, table, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from trustops_platform.domain.application_registry import ApplicationNotFoundError
from trustops_platform.domain.trace_aggregate import (
    FAILURE_CLASSES_ENUM,
    ClaimConsumptionError,
    ConflictingTraceReplayError,
    IngestionOutcome,
    InvalidFilterError,
    QuarantinedTraceRecord,
    TraceEventRecord,
    TracePage,
    TraceProjection,
    TraceRecord,
    TraceSummary,
)

from .models import (
    ApplicationModel,
    QuarantinedTraceRejectModel,
    TraceEventModel,
    TraceModel,
)

_ERR_CODE_RE = re.compile(r"(ERR_[A-Z0-9_]+)")
_FAILURE_PREDICTIONS_TBL = table(
    "failure_predictions",
    column("trace_id"),
    column("primary_failure_class"),
)


def _encode_cursor(started_at: datetime, trace_id: str) -> str:
    payload = json.dumps(
        {"started_at": started_at.isoformat(), "trace_id": trace_id},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Cursor payload must be a JSON object")
        started_raw = parsed["started_at"]
        trace_id = parsed["trace_id"]
        if not isinstance(started_raw, str) or not isinstance(trace_id, str) or not trace_id:
            raise ValueError("Cursor missing started_at or trace_id")
        return datetime.fromisoformat(started_raw), trace_id
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor!r}") from exc


def _sanitize_event_attributes_for_inference(
    event_type: str, attributes: dict[str, Any]
) -> dict[str, Any]:
    copied = copy.deepcopy(attributes)
    if event_type == "retrieval":
        docs = copied.get("retrieved_documents")
        if isinstance(docs, list):
            for doc in docs:
                if isinstance(doc, dict):
                    source_meta = doc.get("source_metadata")
                    if isinstance(source_meta, dict):
                        source_meta.pop("is_poisoned_test_doc", None)
                        source_meta.pop("qrel_grade", None)
    return copied


def _to_event_record(row: TraceEventModel, *, inference_safe: bool = False) -> TraceEventRecord:
    attrs = (
        _sanitize_event_attributes_for_inference(row.event_type, row.attributes_json)
        if inference_safe
        else copy.deepcopy(row.attributes_json)
    )
    return TraceEventRecord(
        trace_id=row.trace_id,
        event_id=row.event_id,
        sequence_number=row.sequence_number,
        timestamp=row.timestamp,
        event_type=row.event_type,
        step_name=row.step_name,
        actor=row.actor,
        parent_event_id=row.parent_event_id,
        span_id=row.span_id,
        parent_span_id=row.parent_span_id,
        latency_ms=row.latency_ms,
        status=row.status,
        attributes=attrs,
    )


def _extract_error_code(exc: DBAPIError) -> str:
    msg = str(exc.orig or exc)
    match = _ERR_CODE_RE.search(msg)
    if match:
        return match.group(1)
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate == "23505":
        return "ERR_DUPLICATE_PO_DISPATCH_CLAIM"
    return "ERR_CLAIM_CONSUMPTION_FAILED"


class PostgresTraceRepository:
    """SQLAlchemy-backed repository for traces, events, quarantine rejects, and claims."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def ingest_trace_atomic(self, trace: TraceRecord) -> IngestionOutcome:
        if (
            trace.root_request_id is None
            or trace.request_revision is None
            or trace.envelope_sha256 is None
        ):
            raise ValueError(
                "TraceRecord requires root_request_id, request_revision, and envelope_sha256 for ingestion."
            )

        if self._session.get(ApplicationModel, trace.application_id) is None:
            raise ApplicationNotFoundError(trace.application_id)

        insert_stmt = (
            pg_insert(TraceModel)
            .values(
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
                versions_json=copy.deepcopy(trace.versions),
                metadata_availability_json=copy.deepcopy(trace.metadata_availability),
                request_json=copy.deepcopy(trace.request),
                execution_budget_telemetry_json=copy.deepcopy(trace.execution_budget_telemetry),
                scenario_metadata_json=(
                    copy.deepcopy(trace.scenario_metadata)
                    if trace.scenario_metadata is not None
                    else None
                ),
            )
            .on_conflict_do_nothing(index_elements=[TraceModel.trace_id])
            .returning(TraceModel.trace_id)
        )
        inserted_trace_id = self._session.scalar(insert_stmt)
        if inserted_trace_id is None:
            existing_hash = self._session.scalar(
                select(TraceModel.envelope_sha256).where(TraceModel.trace_id == trace.trace_id)
            )
            normalized_existing = (existing_hash or "").strip()
            if normalized_existing == trace.envelope_sha256:
                return IngestionOutcome(
                    status="IDEMPOTENT_REPLAY_ACCEPTED",
                    trace_id=trace.trace_id,
                    envelope_sha256=normalized_existing,
                )
            raise ConflictingTraceReplayError(
                trace_id=trace.trace_id,
                existing_envelope_sha256=normalized_existing,
                conflicting_envelope_sha256=trace.envelope_sha256,
            )

        ordered_events = sorted(trace.events, key=lambda ev: ev.sequence_number)
        if ordered_events:
            event_rows = [
                {
                    "trace_id": trace.trace_id,
                    "event_id": ev.event_id,
                    "sequence_number": ev.sequence_number,
                    "timestamp": ev.timestamp,
                    "event_type": ev.event_type,
                    "step_name": ev.step_name,
                    "actor": ev.actor,
                    "parent_event_id": ev.parent_event_id,
                    "span_id": ev.span_id,
                    "parent_span_id": ev.parent_span_id,
                    "latency_ms": ev.latency_ms,
                    "status": ev.status,
                    "attributes_json": copy.deepcopy(ev.attributes),
                }
                for ev in ordered_events
            ]
            self._session.execute(insert(TraceEventModel), event_rows)
            self._session.flush()

        return IngestionOutcome(
            status="CREATED",
            trace_id=trace.trace_id,
            envelope_sha256=trace.envelope_sha256,
        )

    def get_trace(
        self,
        trace_id: str,
        *,
        projection: TraceProjection = "ui_detail",
    ) -> TraceRecord | None:
        if projection == "inference_safe":
            row = (
                self._session.execute(
                    text(
                        """
                        SELECT
                            trace_id,
                            schema_version,
                            application_id,
                            application_type,
                            ingestion_mode,
                            is_partial_walkthrough,
                            environment,
                            started_at,
                            completed_at,
                            total_latency_ms,
                            execution_status,
                            last_app_state,
                            last_rag_stage,
                            versions,
                            metadata_availability,
                            request,
                            execution_budget_telemetry
                        FROM v_inference_safe_traces
                        WHERE trace_id = :trace_id
                        """
                    ),
                    {"trace_id": trace_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None

            event_rows = self._session.scalars(
                select(TraceEventModel)
                .where(TraceEventModel.trace_id == trace_id)
                .order_by(TraceEventModel.sequence_number.asc())
            ).all()
            events = tuple(_to_event_record(ev, inference_safe=True) for ev in event_rows)
            return TraceRecord(
                trace_id=str(row["trace_id"]),
                schema_version=str(row["schema_version"]),
                application_id=str(row["application_id"]),
                application_type=cast(Literal["agent", "rag"], row["application_type"]),
                ingestion_mode=str(row["ingestion_mode"]),
                is_partial_walkthrough=bool(row["is_partial_walkthrough"]),
                environment=str(row["environment"]),
                started_at=row["started_at"],
                completed_at=row["completed_at"],
                total_latency_ms=int(row["total_latency_ms"]),
                execution_status=str(row["execution_status"]),
                last_app_state=row["last_app_state"],
                last_rag_stage=row["last_rag_stage"],
                versions=dict(row["versions"]),
                metadata_availability=dict(row["metadata_availability"]),
                request=dict(row["request"]),
                execution_budget_telemetry=dict(row["execution_budget_telemetry"]),
                events=events,
                root_request_id=None,
                request_revision=None,
                business_payload_sha256=None,
                envelope_sha256=None,
                scenario_metadata=None,
                ingested_at=None,
            )

        trace_row = self._session.get(TraceModel, trace_id)
        if trace_row is None:
            return None

        event_rows = self._session.scalars(
            select(TraceEventModel)
            .where(TraceEventModel.trace_id == trace_id)
            .order_by(TraceEventModel.sequence_number.asc())
        ).all()
        return TraceRecord(
            trace_id=trace_row.trace_id,
            schema_version=trace_row.schema_version,
            application_id=trace_row.application_id,
            application_type=cast(Literal["agent", "rag"], trace_row.application_type),
            ingestion_mode=trace_row.ingestion_mode,
            is_partial_walkthrough=trace_row.is_partial_walkthrough,
            environment=trace_row.environment,
            started_at=trace_row.started_at,
            completed_at=trace_row.completed_at,
            total_latency_ms=trace_row.total_latency_ms,
            execution_status=trace_row.execution_status,
            last_app_state=trace_row.last_app_state,
            last_rag_stage=trace_row.last_rag_stage,
            root_request_id=trace_row.root_request_id,
            request_revision=trace_row.request_revision,
            business_payload_sha256=(
                trace_row.business_payload_sha256.strip()
                if trace_row.business_payload_sha256 is not None
                else None
            ),
            envelope_sha256=trace_row.envelope_sha256.strip(),
            versions=copy.deepcopy(trace_row.versions_json),
            metadata_availability=copy.deepcopy(trace_row.metadata_availability_json),
            request=copy.deepcopy(trace_row.request_json),
            execution_budget_telemetry=copy.deepcopy(trace_row.execution_budget_telemetry_json),
            scenario_metadata=(
                copy.deepcopy(trace_row.scenario_metadata_json)
                if trace_row.scenario_metadata_json is not None
                else None
            ),
            ingested_at=trace_row.ingested_at,
            events=tuple(_to_event_record(ev, inference_safe=False) for ev in event_rows),
        )

    def list_traces(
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
        effective_page = page if page is not None else 1
        if effective_limit < 1 or effective_limit > 100:
            raise InvalidFilterError(
                f"page_size/limit must be between 1 and 100 inclusive, got {effective_limit}"
            )
        if effective_page < 1:
            raise InvalidFilterError(f"page must be >= 1, got {effective_page}")
        if from_ts is not None and to_ts is not None and from_ts > to_ts:
            raise InvalidFilterError("started_from must be <= started_to.")
        if failure_class is not None and failure_class not in FAILURE_CLASSES_ENUM:
            raise InvalidFilterError(f"Unsupported failure_class filter: {failure_class!r}")
        if projection not in ("ui_detail", "inference_safe"):
            raise InvalidFilterError(f"Unsupported trace projection: {projection!r}")

        base_stmt = select(TraceModel)
        if application_id is not None:
            base_stmt = base_stmt.where(TraceModel.application_id == application_id)
        if application_type is not None:
            base_stmt = base_stmt.where(TraceModel.application_type == application_type)
        if application_version is not None:
            base_stmt = base_stmt.where(
                TraceModel.versions_json["application_version"].astext == application_version
            )
        if execution_status is not None:
            base_stmt = base_stmt.where(TraceModel.execution_status == execution_status)
        if failure_class is not None:
            pred_exists = exists(
                select(1)
                .select_from(_FAILURE_PREDICTIONS_TBL)
                .where(
                    _FAILURE_PREDICTIONS_TBL.c.trace_id == TraceModel.trace_id,
                    _FAILURE_PREDICTIONS_TBL.c.primary_failure_class == failure_class,
                )
            )
            base_stmt = base_stmt.where(
                or_(
                    TraceModel.scenario_metadata_json["injected_failure_class"].astext
                    == failure_class,
                    pred_exists,
                )
            )
        if from_ts is not None:
            base_stmt = base_stmt.where(TraceModel.started_at >= from_ts)
        if to_ts is not None:
            base_stmt = base_stmt.where(TraceModel.started_at <= to_ts)

        total = int(
            self._session.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0
        )

        stmt = base_stmt
        if cursor is not None:
            c_started_at, c_trace_id = _decode_cursor(cursor)
            stmt = stmt.where(
                or_(
                    TraceModel.started_at < c_started_at,
                    and_(
                        TraceModel.started_at == c_started_at,
                        TraceModel.trace_id > c_trace_id,
                    ),
                )
            )
            stmt = stmt.order_by(TraceModel.started_at.desc(), TraceModel.trace_id.asc()).limit(
                effective_limit + 1
            )
            rows = list(self._session.scalars(stmt).all())
            has_more = len(rows) > effective_limit
            page_rows = rows[:effective_limit]
        else:
            offset = (effective_page - 1) * effective_limit
            stmt = (
                stmt.order_by(TraceModel.started_at.desc(), TraceModel.trace_id.asc())
                .offset(offset)
                .limit(effective_limit)
            )
            page_rows = list(self._session.scalars(stmt).all())
            has_more = (offset + len(page_rows)) < total

        event_counts: dict[str, int] = {}
        if page_rows:
            trace_ids = [r.trace_id for r in page_rows]
            count_rows = self._session.execute(
                select(TraceEventModel.trace_id, func.count(TraceEventModel.event_id))
                .where(TraceEventModel.trace_id.in_(trace_ids))
                .group_by(TraceEventModel.trace_id)
            ).all()
            event_counts = {str(tid): int(cnt) for tid, cnt in count_rows}

        items = tuple(
            TraceSummary(
                trace_id=r.trace_id,
                application_id=r.application_id,
                application_type=cast(Literal["agent", "rag"], r.application_type),
                application_version=(
                    str(r.versions_json["application_version"])
                    if isinstance(r.versions_json.get("application_version"), str)
                    else None
                ),
                started_at=r.started_at,
                completed_at=r.completed_at,
                total_latency_ms=r.total_latency_ms,
                execution_status=r.execution_status,
                ingestion_mode=r.ingestion_mode,
                environment=r.environment,
                event_count=event_counts.get(r.trace_id, 0),
                last_app_state=r.last_app_state,
                last_rag_stage=r.last_rag_stage,
                scenario_metadata=(
                    copy.deepcopy(r.scenario_metadata_json)
                    if projection == "ui_detail" and r.scenario_metadata_json is not None
                    else None
                ),
            )
            for r in page_rows
        )
        next_cursor = (
            _encode_cursor(page_rows[-1].started_at, page_rows[-1].trace_id)
            if has_more and page_rows
            else None
        )
        return TracePage(
            items=items,
            next_cursor=next_cursor,
            page=effective_page,
            page_size=effective_limit,
            total=total,
        )

    def record_quarantine_reject(self, reject: QuarantinedTraceRecord) -> None:
        model = QuarantinedTraceRejectModel(
            quarantine_id=reject.quarantine_id,
            trace_id=reject.trace_id,
            failure_codes_json=list(reject.failure_codes),
            failure_details=reject.failure_details,
            schema_version=reject.schema_version,
            validator_version=reject.validator_version,
            ingestion_mode=reject.ingestion_mode,
            producer_build_ref=reject.producer_build_ref,
        )
        self._session.add(model)
        self._session.flush()

    def consume_dispatch_claim_atomic(
        self,
        *,
        consumption_record_id: str,
        dispatch_claim_id: str,
        root_request_id: str,
        request_revision: str,
        trace_id: str,
        preallocated_at_proposal_id: str,
        bound_authorization_check_id: str,
        transition_state_event_id: str,
        resulting_state_revision_id: str,
        consumed_by_call_id: str,
        supplier_id: str,
        bound_supplier_version: str,
        bound_policy_version: str,
        bound_policy_bundle_version: str,
        approval_id: str | None = None,
        bound_approval_version: str | None = None,
        bound_decision_seq: int | None = None,
        consumed_at: datetime | None = None,
    ) -> bool:
        effective_consumed_at = consumed_at or datetime.now(UTC)
        stmt = text(
            """
            SELECT fn_consume_dispatch_claim_atomic(
                CAST(:p_consumption_record_id AS varchar),
                CAST(:p_dispatch_claim_id AS varchar),
                CAST(:p_root_request_id AS varchar),
                CAST(:p_request_revision AS varchar),
                CAST(:p_trace_id AS varchar),
                CAST(:p_preallocated_at_proposal_id AS varchar),
                CAST(:p_bound_authorization_check_id AS varchar),
                CAST(:p_transition_state_event_id AS varchar),
                CAST(:p_resulting_state_revision_id AS varchar),
                CAST(:p_consumed_by_call_id AS varchar),
                CAST(:p_supplier_id AS varchar),
                CAST(:p_bound_supplier_version AS varchar),
                CAST(:p_bound_policy_version AS varchar),
                CAST(:p_bound_policy_bundle_version AS varchar),
                CAST(:p_approval_id AS varchar),
                CAST(:p_bound_approval_version AS varchar),
                CAST(:p_bound_decision_seq AS bigint),
                CAST(:p_consumed_at AS timestamptz)
            )
            """
        )
        params = {
            "p_consumption_record_id": consumption_record_id,
            "p_dispatch_claim_id": dispatch_claim_id,
            "p_root_request_id": root_request_id,
            "p_request_revision": request_revision,
            "p_trace_id": trace_id,
            "p_preallocated_at_proposal_id": preallocated_at_proposal_id,
            "p_bound_authorization_check_id": bound_authorization_check_id,
            "p_transition_state_event_id": transition_state_event_id,
            "p_resulting_state_revision_id": resulting_state_revision_id,
            "p_consumed_by_call_id": consumed_by_call_id,
            "p_supplier_id": supplier_id,
            "p_bound_supplier_version": bound_supplier_version,
            "p_bound_policy_version": bound_policy_version,
            "p_bound_policy_bundle_version": bound_policy_bundle_version,
            "p_approval_id": approval_id,
            "p_bound_approval_version": bound_approval_version,
            "p_bound_decision_seq": bound_decision_seq,
            "p_consumed_at": effective_consumed_at,
        }
        try:
            with self._session.begin_nested():
                result = self._session.scalar(stmt, params)
        except (IntegrityError, DBAPIError) as exc:
            raise ClaimConsumptionError(_extract_error_code(exc), str(exc.orig or exc)) from exc
        return bool(result)
