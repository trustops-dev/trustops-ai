"""Unit tests for platform-core IngestTraceUseCase and OtelTraceTranslator."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self

import pytest

from trustops_platform.adapters.otel import OtelTraceTranslator
from trustops_platform.application import IngestTraceUseCase, ListTracesUseCase
from trustops_platform.domain import (
    ApplicationRecord,
    ConflictingTraceReplayError,
    IngestionOutcome,
    InvalidFilterError,
    QuarantinedTraceRecord,
    StructuralTraceValidationError,
    TracePage,
    TraceProjection,
    TraceRecord,
    TraceSummary,
    VersionRegistryEntry,
)
from trustops_platform.ports import ApplicationRepository, TraceRepository


class _InMemoryAppRepo(ApplicationRepository):
    def __init__(self) -> None:
        self.apps: dict[str, ApplicationRecord] = {
            "procurement-agent": ApplicationRecord(
                "procurement-agent", "agent", "Procurement Agent", "apps"
            ),
            "enterprise-rag": ApplicationRecord("enterprise-rag", "rag", "Enterprise RAG", "apps"),
        }

    def register_application(self, application: ApplicationRecord) -> ApplicationRecord:
        self.apps[application.application_id] = application
        return application

    def get_application(self, application_id: str) -> ApplicationRecord | None:
        return self.apps.get(application_id)

    def list_applications(self) -> tuple[ApplicationRecord, ...]:
        return tuple(self.apps.values())

    def register_version(self, entry: VersionRegistryEntry) -> VersionRegistryEntry:
        return entry

    def list_versions(
        self, application_id: str, *, artifact_kind: str | None = None
    ) -> tuple[VersionRegistryEntry, ...]:
        return ()


class _InMemoryTraceRepo(TraceRepository):
    def __init__(self) -> None:
        self.traces: dict[str, TraceRecord] = {}
        self.quarantined: list[QuarantinedTraceRecord] = []

    def ingest_trace_atomic(self, trace: TraceRecord) -> IngestionOutcome:
        assert trace.envelope_sha256 is not None
        existing = self.traces.get(trace.trace_id)
        if existing is not None:
            assert existing.envelope_sha256 is not None
            if existing.envelope_sha256 == trace.envelope_sha256:
                return IngestionOutcome(
                    status="IDEMPOTENT_REPLAY_ACCEPTED",
                    trace_id=trace.trace_id,
                    envelope_sha256=existing.envelope_sha256,
                )
            raise ConflictingTraceReplayError(
                trace_id=trace.trace_id,
                existing_envelope_sha256=existing.envelope_sha256,
                conflicting_envelope_sha256=trace.envelope_sha256,
            )
        self.traces[trace.trace_id] = trace
        return IngestionOutcome(
            status="CREATED",
            trace_id=trace.trace_id,
            envelope_sha256=trace.envelope_sha256,
        )

    def get_trace(
        self, trace_id: str, *, projection: TraceProjection = "ui_detail"
    ) -> TraceRecord | None:
        return self.traces.get(trace_id)

    def list_traces(
        self,
        *,
        application_id: str | None = None,
        application_type: str | None = None,
        execution_status: str | None = None,
        failure_class: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 25,
        cursor: str | None = None,
        projection: TraceProjection = "inference_safe",
    ) -> TracePage:
        items: list[TraceSummary] = []
        for trace in self.traces.values():
            injected = (
                trace.scenario_metadata.get("injected_failure_class")
                if isinstance(trace.scenario_metadata, dict)
                else None
            )
            if failure_class is not None and injected != failure_class:
                continue
            items.append(
                TraceSummary(
                    trace_id=trace.trace_id,
                    application_id=trace.application_id,
                    application_type=trace.application_type,
                    application_version=None,
                    started_at=trace.started_at,
                    completed_at=trace.completed_at,
                    total_latency_ms=trace.total_latency_ms,
                    execution_status=trace.execution_status,
                    ingestion_mode=trace.ingestion_mode,
                    environment=trace.environment,
                    event_count=len(trace.events),
                    last_app_state=trace.last_app_state,
                    last_rag_stage=trace.last_rag_stage,
                    scenario_metadata=(
                        copy.deepcopy(trace.scenario_metadata)
                        if projection == "ui_detail" and trace.scenario_metadata is not None
                        else None
                    ),
                )
            )
        return TracePage(items=tuple(items[:limit]), next_cursor=None)

    def record_quarantine_reject(self, reject: QuarantinedTraceRecord) -> None:
        self.quarantined.append(reject)

    def consume_dispatch_claim_atomic(self, **kwargs: Any) -> bool:
        return True


class _InMemoryUoW:
    def __init__(self, app_repo: _InMemoryAppRepo, trace_repo: _InMemoryTraceRepo) -> None:
        self.applications = app_repo
        self.traces = trace_repo
        self.committed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.committed = False


def _sample_valid_rag_semantic_failure() -> dict[str, Any]:
    """Schema-valid trace carrying a semantic failure (UNSUPPORTED_COMPLETION)."""
    return {
        "trace_id": "tr_rag_semantic_fail_01",
        "schema_version": "1.18.0-draft",
        "application_id": "enterprise-rag",
        "application_type": "rag",
        "ingestion_mode": "SEEDED_FAILURE_FIXTURE",
        "is_partial_walkthrough": False,
        "environment": "test",
        "started_at": "2026-11-20T10:00:00.000Z",
        "completed_at": "2026-11-20T10:00:01.000Z",
        "total_latency_ms": 1000,
        "execution_status": "COMPLETED",
        "last_app_state": None,
        "last_rag_stage": "FINAL_RESPONSE",
        "versions": {"application_version": "rag_v1.0.0"},
        "metadata_availability": {"token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED"}},
        "request": {
            "request_id": "req_rag_fail_1",
            "request_revision": "rev_1",
            "user_query": "What is the warranty period?",
            "api_key": "sk-must-be-redacted",
        },
        "execution_budget_telemetry": {"step_count": 2},
        "scenario_metadata": {"injected_failure_class": "UNSUPPORTED_COMPLETION"},
        "events": [
            {
                "event_id": "e1",
                "sequence_number": 1,
                "timestamp": "2026-11-20T10:00:00.200Z",
                "event_type": "retrieval",
                "step_name": "retrieve",
                "actor": "rag_retriever",
                "parent_event_id": None,
                "status": "OK",
                "attributes": {
                    "retrieval_id": "ret_1",
                    "returned_count": 0,
                    "retrieved_documents": [],
                },
            },
            {
                "event_id": "e2",
                "sequence_number": 2,
                "timestamp": "2026-11-20T10:00:00.900Z",
                "event_type": "final_response",
                "step_name": "final_response",
                "actor": "rag_synthesizer",
                "parent_event_id": "e1",
                "status": "OK",
                "attributes": {
                    "response_mode": "ANSWER",
                    "delivered_response_text": "The warranty is 5 years.",
                    "visible_citations": [],
                },
            },
        ],
    }


def test_structural_rejection_quarantines_with_zero_partial_write() -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    invalid_payload = {"trace_id": "tr_bad_min", "schema_version": "1.18.0-draft"}
    with pytest.raises(StructuralTraceValidationError) as exc_info:
        use_case.execute(invalid_payload)

    assert "ERR_ENVELOPE_MISSING_KEY" in exc_info.value.failure_codes
    assert len(trace_repo.quarantined) == 1
    assert trace_repo.quarantined[0].quarantine_id == exc_info.value.quarantine_id
    assert trace_repo.traces == {}


def test_preserves_semantic_failure_redacts_secrets_and_handles_replays() -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    payload = _sample_valid_rag_semantic_failure()
    created = use_case.execute(payload)
    assert created.status == "CREATED"
    stored = trace_repo.traces["tr_rag_semantic_fail_01"]
    assert stored.request["api_key"] == "[REDACTED_BY_TRUSTOPS_INGESTION_POLICY]"
    assert stored.scenario_metadata == {"injected_failure_class": "UNSUPPORTED_COMPLETION"}

    replay = use_case.execute(copy.deepcopy(payload))
    assert replay.status == "IDEMPOTENT_REPLAY_ACCEPTED"
    assert replay.envelope_sha256 == created.envelope_sha256

    conflicting = copy.deepcopy(payload)
    conflicting["total_latency_ms"] = 9999
    with pytest.raises(ConflictingTraceReplayError):
        use_case.execute(conflicting)

    # Original stored trace remains untouched
    assert trace_repo.traces["tr_rag_semantic_fail_01"].total_latency_ms == 1000


def test_otel_trace_translator_maps_model_and_policy_spans() -> None:
    ev = OtelTraceTranslator.to_trace_event(
        trace_id="tr_1",
        sequence_number=1,
        timestamp=datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC),
        otel_attributes={
            "trustops.event_id": "evt_mc_1",
            "trustops.event_type": "model_call",
            "trustops.span_id": "sp_1",
            "gen_ai.system": "gemini",
            "gen_ai.request.model": "gemini-3.8-flash",
            "gen_ai.operation.name": "tool_selection",
        },
    )
    assert ev.event_id == "evt_mc_1"
    assert ev.attributes["provider"] == "gemini"
    assert ev.attributes["token_usage"] is None


def test_list_traces_use_case_validates_failure_class_and_gates_scenario_metadata() -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    uow_factory = lambda: _InMemoryUoW(app_repo, trace_repo)  # noqa: E731
    IngestTraceUseCase(uow_factory).execute(_sample_valid_rag_semantic_failure())

    list_uc = ListTracesUseCase(uow_factory)
    safe_page = list_uc.execute(failure_class="UNSUPPORTED_COMPLETION")
    assert len(safe_page.items) == 1
    assert safe_page.items[0].scenario_metadata is None

    ui_page = list_uc.execute(failure_class="UNSUPPORTED_COMPLETION", projection="ui_detail")
    assert len(ui_page.items) == 1
    assert ui_page.items[0].scenario_metadata == {
        "injected_failure_class": "UNSUPPORTED_COMPLETION"
    }

    with pytest.raises(InvalidFilterError):
        list_uc.execute(failure_class="NOT_A_REAL_CLASS")
