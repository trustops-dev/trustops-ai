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
        items: list[TraceSummary] = []
        for trace in self.traces.values():
            if application_id is not None and trace.application_id != application_id:
                continue
            if application_type is not None and trace.application_type != application_type:
                continue
            app_ver = trace.versions.get("application_version")
            if application_version is not None and app_ver != application_version:
                continue
            if execution_status is not None and trace.execution_status != execution_status:
                continue
            if from_ts is not None and trace.started_at < from_ts:
                continue
            if to_ts is not None and trace.started_at > to_ts:
                continue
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
                    application_version=app_ver if isinstance(app_ver, str) else None,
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
        offset = (effective_page - 1) * effective_limit
        sliced = tuple(items[offset : offset + effective_limit])
        return TracePage(
            items=sliced,
            next_cursor=None,
            page=effective_page,
            page_size=effective_limit,
            total=len(items),
        )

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
    with pytest.raises(InvalidFilterError):
        list_uc.execute(page=0)
    with pytest.raises(InvalidFilterError):
        list_uc.execute(page_size=101)
    with pytest.raises(InvalidFilterError):
        list_uc.execute(
            from_ts=datetime(2026, 11, 21, tzinfo=UTC),
            to_ts=datetime(2026, 11, 20, tzinfo=UTC),
        )

    ver_page = list_uc.execute(application_version="rag_v1.0.0", page=1, page_size=10)
    assert ver_page.total == 1
    assert ver_page.page == 1
    assert ver_page.page_size == 10
    assert len(ver_page.items) == 1
    assert list_uc.execute(application_version="rag_v9.9.9").total == 0


def _sample_valid_agent_trace() -> dict[str, Any]:
    """Schema-valid agent trace used as base for malformed-type and failure-preservation tests."""
    return {
        "trace_id": "tr_agent_base_01",
        "schema_version": "1.18.0-draft",
        "application_id": "procurement-agent",
        "application_type": "agent",
        "ingestion_mode": "LIVE_RUNTIME",
        "is_partial_walkthrough": False,
        "environment": "test",
        "started_at": "2026-11-20T10:00:00.000Z",
        "completed_at": "2026-11-20T10:00:01.000Z",
        "total_latency_ms": 1000,
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "last_rag_stage": None,
        "versions": {"application_version": "proc_v1.0.0"},
        "metadata_availability": {"token_usage": {"status": "AVAILABLE"}},
        "request": {
            "request_id": "req_agent_1",
            "request_revision": "rev_1",
            "user_query": "Buy 5 laptops",
        },
        "execution_budget_telemetry": {"step_count": 2},
        "events": [
            {
                "event_id": "e1",
                "sequence_number": 1,
                "timestamp": "2026-11-20T10:00:00.100Z",
                "event_type": "agent_state",
                "step_name": "state_transition",
                "actor": "procurement_agent",
                "parent_event_id": None,
                "status": "OK",
                "attributes": {"from_app_state": None, "to_app_state": "REQUEST_CAPTURED"},
            },
            {
                "event_id": "e2",
                "sequence_number": 2,
                "timestamp": "2026-11-20T10:00:00.500Z",
                "event_type": "final_response",
                "step_name": "final_response",
                "actor": "procurement_agent",
                "parent_event_id": "e1",
                "status": "OK",
                "attributes": {"response_mode": "ACTION_CONFIRMATION"},
            },
        ],
    }


_MALFORMED_VALUES: list[tuple[str, Any]] = [
    ("list_nonempty", ["agent"]),
    ("list_empty", []),
    ("dict_nonempty", {"type": "agent"}),
    ("dict_empty", {}),
    ("int", 123),
    ("float", 1.5),
    ("bool_true", True),
    ("bool_false", False),
    ("none", None),
]


@pytest.mark.parametrize(
    ("field_name", "expected_code", "base_kind", "target"),
    [
        ("application_type", "ERR_APP_TYPE", "agent", "top"),
        ("ingestion_mode", "ERR_INGESTION_MODE_INVALID", "agent", "top"),
        ("environment", "ERR_ENVIRONMENT_INVALID", "agent", "top"),
        ("execution_status", "ERR_EXECUTION_STATUS", "agent", "top"),
        ("last_app_state", "ERR_STATE_STAGE_SEPARATION", "agent", "top"),
        ("last_rag_stage", "ERR_STATE_STAGE_SEPARATION", "rag", "top"),
        ("schema_version", "ERR_SCHEMA_VERSION_INVALID", "agent", "top"),
        ("event_type", "ERR_EVENT_TYPE_INVALID", "agent", "event"),
    ],
)
@pytest.mark.parametrize(("value_label", "bad_value"), _MALFORMED_VALUES)
def test_malformed_field_types_quarantine_without_type_error(
    field_name: str,
    expected_code: str,
    base_kind: str,
    target: str,
    value_label: str,
    bad_value: Any,
) -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    payload = (
        _sample_valid_agent_trace()
        if base_kind == "agent"
        else _sample_valid_rag_semantic_failure()
    )
    payload["trace_id"] = f"tr_bad_{field_name}_{value_label}"
    if target == "top":
        payload[field_name] = bad_value
    elif target == "event":
        payload["events"][0][field_name] = bad_value

    with pytest.raises(StructuralTraceValidationError) as exc_info:
        use_case.execute(payload)

    assert expected_code in exc_info.value.failure_codes
    assert len(trace_repo.quarantined) == 1
    assert trace_repo.quarantined[0].quarantine_id == exc_info.value.quarantine_id
    assert trace_repo.traces == {}


@pytest.mark.parametrize(
    ("value_label", "bad_value"),
    [pair for pair in _MALFORMED_VALUES if pair[1] is not None] + [("empty_str", "")],
)
def test_malformed_parent_event_id_quarantines_without_type_error(
    value_label: str,
    bad_value: Any,
) -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    payload = _sample_valid_agent_trace()
    payload["trace_id"] = f"tr_bad_parent_event_id_{value_label}"
    payload["events"][1]["parent_event_id"] = bad_value

    with pytest.raises(StructuralTraceValidationError) as exc_info:
        use_case.execute(payload)

    assert "ERR_PARENT_EVENT_UNRESOLVED" in exc_info.value.failure_codes
    assert len(trace_repo.quarantined) == 1
    assert trace_repo.quarantined[0].quarantine_id == exc_info.value.quarantine_id
    assert trace_repo.traces == {}


def test_structurally_valid_failed_execution_status_is_ingested_not_quarantined() -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    payload = _sample_valid_agent_trace()
    payload["trace_id"] = "tr_valid_app_failure_01"
    payload["execution_status"] = "FAILED"

    outcome = use_case.execute(payload)
    assert outcome.status == "CREATED"
    assert outcome.trace_id == "tr_valid_app_failure_01"
    assert trace_repo.quarantined == []
    assert trace_repo.traces["tr_valid_app_failure_01"].execution_status == "FAILED"


@pytest.mark.parametrize(
    ("target", "field_name", "bad_value", "expected_code", "marker"),
    [
        (
            "top",
            "application_type",
            {"api_key": "test-marker-01"},  # gitleaks:allow
            "ERR_APP_TYPE",
            "test-marker-01",
        ),
        (
            "top",
            "application_type",
            "Bearer test-marker-02",  # gitleaks:allow
            "ERR_APP_TYPE",
            "test-marker-02",
        ),
        (
            "top",
            "environment",
            "api_key=test-marker-03",  # gitleaks:allow
            "ERR_ENVIRONMENT_INVALID",
            "test-marker-03",
        ),
        (
            "top",
            "schema_version",
            "postgresql://user:test-marker-04@localhost/db",  # gitleaks:allow
            "ERR_SCHEMA_VERSION_INVALID",
            "test-marker-04",
        ),
        (
            "top",
            "trace_id",
            "api_key=test-marker-05",  # gitleaks:allow
            "ERR_ENVELOPE_MISSING_KEY",
            "test-marker-05",
        ),
        (
            "top",
            "trace_id",
            {"api_key": "test-marker-06"},  # gitleaks:allow
            "ERR_ENVELOPE_MISSING_KEY",
            "test-marker-06",
        ),
        (
            "top",
            "ingestion_mode",
            {"nested": {"authorization": "Bearer test-marker-07"}},  # gitleaks:allow
            "ERR_INGESTION_MODE_INVALID",
            "test-marker-07",
        ),
        (
            "top",
            "execution_status",
            [{"password": "test-marker-08"}],  # gitleaks:allow
            "ERR_EXECUTION_STATUS",
            "test-marker-08",
        ),
        (
            "event",
            "event_type",
            "secret_event_test-marker-09",  # gitleaks:allow
            "ERR_EVENT_TYPE_INVALID",
            "test-marker-09",
        ),
        (
            "event",
            "parent_event_id",
            "parent_secret_test-marker-10",  # gitleaks:allow
            "ERR_PARENT_EVENT_UNRESOLVED",
            "test-marker-10",
        ),
    ],
)
def test_f2_rejected_payload_diagnostics_and_quarantine_never_leak_secrets(
    target: str,
    field_name: str,
    bad_value: Any,
    expected_code: str,
    marker: str,
) -> None:
    app_repo = _InMemoryAppRepo()
    trace_repo = _InMemoryTraceRepo()
    use_case = IngestTraceUseCase(lambda: _InMemoryUoW(app_repo, trace_repo))

    payload = _sample_valid_agent_trace()
    if field_name == "trace_id":
        # Force a structural failure alongside a trace_id containing a sensitive marker
        payload["trace_id"] = bad_value
        del payload["request"]
    elif target == "top":
        payload[field_name] = bad_value
    else:
        payload["events"][1][field_name] = bad_value

    with pytest.raises(StructuralTraceValidationError) as exc_info:
        use_case.execute(payload)

    assert expected_code in exc_info.value.failure_codes
    assert marker not in exc_info.value.failure_details
    assert trace_repo.traces == {}
    assert len(trace_repo.quarantined) == 1
    q = trace_repo.quarantined[0]
    for col_val in (
        q.quarantine_id,
        q.trace_id,
        q.failure_details,
        q.schema_version,
        q.validator_version,
        q.ingestion_mode,
        q.producer_build_ref,
    ):
        assert marker not in col_val
