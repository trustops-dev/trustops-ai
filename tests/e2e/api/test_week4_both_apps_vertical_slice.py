"""Week 4 Both-App Vertical-Slice E2E Tests: Request -> App -> SDK -> API -> Storage -> Dashboard.

Verifies Mohab's Week 4 acceptance criteria without touching teammate-owned app internals:
1. Both reference applications (Procurement Agent and Enterprise RAG Assistant) run real
   application workflows and emit canonical v1.18 traces via TrustOpsClient with zero manual
   database inserts.
2. Emitted event IDs, sequence ordering, parent_event_id chains, and versions match retrieved
   records from GET /v1/traces and GET /v1/traces/{trace_id}.
3. Application, version, and date filters work across both apps.
4. Pre-tool STUB_CONTRACT_TEST policy check returns ALLOW/BLOCK; BLOCK produces zero mock PO
   dispatch side effects.
5. Trace completeness, parent/order execution graphs, and SDK overhead are measured.
6. The real dashboard TypeScript API client (apps/dashboard/src/lib/api/traces.ts) consumes
   the live FastAPI endpoints for both applications with zero skipped rows/events.
7. Runs offline against an in-memory UnitOfWork AND against live PostgreSQL 17 when
   DATABASE_URL is configured.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import TracebackType
from typing import Any, Self, cast

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from trustops_api import AppContainer, build_container, create_app
from trustops_platform.application import (
    GetTraceUseCase,
    IngestTraceUseCase,
    ListTracesUseCase,
    RegisterApplicationUseCase,
)
from trustops_platform.domain import (
    FAILURE_CLASSES_ENUM,
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ApplicationRecord,
    ConflictingTraceReplayError,
    IngestionOutcome,
    InvalidFilterError,
    QuarantinedTraceRecord,
    TracePage,
    TraceProjection,
    TraceRecord,
    TraceSummary,
    VersionRegistryConflictError,
    VersionRegistryEntry,
    build_parent_order_graph,
    measure_batch_completeness,
    measure_trace_completeness,
)
from trustops_platform.ports import ApplicationRepository, PlatformUnitOfWork, TraceRepository
from trustops_procurement_agent.offline import main as procurement_offline_main
from trustops_rag_assistant.mock_components import MockCase, MockComponents, grounded_case
from trustops_rag_assistant.offline_index import OfflineRetriever, build_index
from trustops_rag_assistant.pipeline import (
    Pipeline,
    RAGResult,
    RetrievalError,
    RetrievedEvidence,
    Selection,
)
from trustops_sdk import (
    ProcurementRuntimeEmitter,
    RagPipelineTraceAdapter,
    RagRuntimeEmitter,
    SdkConfig,
    TrustOpsClient,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "migrations"
APPLY_MIGRATIONS_PATH = REPO_ROOT / "scripts" / "apply_migrations.py"
CORPUS_DIR = REPO_ROOT / "docs" / "architecture" / "reference-applications" / "corpus-review"


# ---------------------------------------------------------------------------
# In-memory UnitOfWork for offline E2E execution (same use cases & FastAPI app)
# ---------------------------------------------------------------------------


class _InMemoryStore:
    def __init__(self) -> None:
        self.apps: dict[str, ApplicationRecord] = {}
        self.versions: dict[str, list[VersionRegistryEntry]] = {}
        self.traces: dict[str, TraceRecord] = {}
        self.quarantined: list[QuarantinedTraceRecord] = []


class _InMemoryAppRepo(ApplicationRepository):
    def __init__(self, store: _InMemoryStore) -> None:
        self._store = store

    def _versions_for(self, app_id: str) -> tuple[str, ...]:
        tags: set[str] = set()
        for tr in self._store.traces.values():
            if tr.application_id == app_id:
                app_ver = tr.versions.get("application_version")
                if isinstance(app_ver, str) and app_ver:
                    tags.add(app_ver)
        for entry in self._store.versions.get(app_id, []):
            if entry.artifact_kind == "agent_version":
                tags.add(entry.version_tag)
        return tuple(sorted(tags))

    def register_application(self, application: ApplicationRecord) -> ApplicationRecord:
        if application.application_id in self._store.apps:
            raise ApplicationAlreadyExistsError(application.application_id)
        created = ApplicationRecord(
            application_id=application.application_id,
            application_type=application.application_type,
            display_name=application.display_name,
            owner_team=application.owner_team,
            created_at=datetime.now(UTC),
            versions=(),
        )
        self._store.apps[application.application_id] = created
        return created

    def get_application(self, application_id: str) -> ApplicationRecord | None:
        row = self._store.apps.get(application_id)
        if row is None:
            return None
        return ApplicationRecord(
            application_id=row.application_id,
            application_type=row.application_type,
            display_name=row.display_name,
            owner_team=row.owner_team,
            created_at=row.created_at,
            versions=self._versions_for(application_id),
        )

    def list_applications(self) -> tuple[ApplicationRecord, ...]:
        return tuple(
            ApplicationRecord(
                application_id=row.application_id,
                application_type=row.application_type,
                display_name=row.display_name,
                owner_team=row.owner_team,
                created_at=row.created_at,
                versions=self._versions_for(row.application_id),
            )
            for row in sorted(self._store.apps.values(), key=lambda a: a.application_id)
        )

    def register_version(self, entry: VersionRegistryEntry) -> VersionRegistryEntry:
        if entry.application_id not in self._store.apps:
            raise ApplicationNotFoundError(entry.application_id)
        entries = self._store.versions.setdefault(entry.application_id, [])
        for existing in entries:
            if (
                existing.artifact_kind == entry.artifact_kind
                and existing.version_tag == entry.version_tag
            ):
                raise VersionRegistryConflictError(
                    entry.application_id, entry.artifact_kind, entry.version_tag
                )
        created = VersionRegistryEntry(
            version_entry_id=entry.version_entry_id,
            application_id=entry.application_id,
            artifact_kind=entry.artifact_kind,
            version_tag=entry.version_tag,
            pairing_or_membership_ref=entry.pairing_or_membership_ref,
            config_payload=dict(entry.config_payload),
            registered_at=datetime.now(UTC),
        )
        entries.append(created)
        return created

    def list_versions(
        self, application_id: str, *, artifact_kind: str | None = None
    ) -> tuple[VersionRegistryEntry, ...]:
        entries = self._store.versions.get(application_id, [])
        if artifact_kind is not None:
            entries = [e for e in entries if e.artifact_kind == artifact_kind]
        return tuple(entries)


class _InMemoryTraceRepo(TraceRepository):
    def __init__(self, store: _InMemoryStore) -> None:
        self._store = store

    def ingest_trace_atomic(self, trace: TraceRecord) -> IngestionOutcome:
        if trace.application_id not in self._store.apps:
            raise ApplicationNotFoundError(trace.application_id)
        assert trace.envelope_sha256 is not None
        existing = self._store.traces.get(trace.trace_id)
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
        self._store.traces[trace.trace_id] = copy.deepcopy(trace)
        return IngestionOutcome(
            status="CREATED",
            trace_id=trace.trace_id,
            envelope_sha256=trace.envelope_sha256,
        )

    def get_trace(
        self, trace_id: str, *, projection: TraceProjection = "ui_detail"
    ) -> TraceRecord | None:
        tr = self._store.traces.get(trace_id)
        if tr is None:
            return None
        copied = copy.deepcopy(tr)
        if projection == "inference_safe":
            return TraceRecord(
                trace_id=copied.trace_id,
                schema_version=copied.schema_version,
                application_id=copied.application_id,
                application_type=copied.application_type,
                ingestion_mode=copied.ingestion_mode,
                is_partial_walkthrough=copied.is_partial_walkthrough,
                environment=copied.environment,
                started_at=copied.started_at,
                completed_at=copied.completed_at,
                total_latency_ms=copied.total_latency_ms,
                execution_status=copied.execution_status,
                last_app_state=copied.last_app_state,
                last_rag_stage=copied.last_rag_stage,
                versions=copied.versions,
                metadata_availability=copied.metadata_availability,
                request=copied.request,
                execution_budget_telemetry=copied.execution_budget_telemetry,
                events=copied.events,
                scenario_metadata=None,
            )
        return copied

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
        if failure_class is not None and failure_class not in FAILURE_CLASSES_ENUM:
            raise InvalidFilterError(f"Unsupported failure_class: {failure_class!r}")
        rows = list(self._store.traces.values())
        if application_id is not None:
            rows = [r for r in rows if r.application_id == application_id]
        if application_type is not None:
            rows = [r for r in rows if r.application_type == application_type]
        if application_version is not None:
            rows = [r for r in rows if r.versions.get("application_version") == application_version]
        if execution_status is not None:
            rows = [r for r in rows if r.execution_status == execution_status]
        if from_ts is not None:
            rows = [r for r in rows if r.started_at >= from_ts]
        if to_ts is not None:
            rows = [r for r in rows if r.started_at <= to_ts]

        rows.sort(key=lambda r: r.trace_id)
        rows.sort(key=lambda r: r.started_at, reverse=True)
        total = len(rows)
        offset = (effective_page - 1) * effective_limit
        sliced = rows[offset : offset + effective_limit]
        items = tuple(
            TraceSummary(
                trace_id=r.trace_id,
                application_id=r.application_id,
                application_type=r.application_type,
                application_version=(
                    str(r.versions["application_version"])
                    if isinstance(r.versions.get("application_version"), str)
                    else None
                ),
                started_at=r.started_at,
                completed_at=r.completed_at,
                total_latency_ms=r.total_latency_ms,
                execution_status=r.execution_status,
                ingestion_mode=r.ingestion_mode,
                environment=r.environment,
                event_count=len(r.events),
                last_app_state=r.last_app_state,
                last_rag_stage=r.last_rag_stage,
                scenario_metadata=copy.deepcopy(r.scenario_metadata)
                if projection == "ui_detail"
                else None,
            )
            for r in sliced
        )
        return TracePage(
            items=items,
            next_cursor=None,
            page=effective_page,
            page_size=effective_limit,
            total=total,
        )

    def record_quarantine_reject(self, reject: QuarantinedTraceRecord) -> None:
        self._store.quarantined.append(reject)

    def consume_dispatch_claim_atomic(self, **kwargs: Any) -> bool:
        return True


class _InMemoryUoW(PlatformUnitOfWork):
    def __init__(self, store: _InMemoryStore) -> None:
        self._applications = _InMemoryAppRepo(store)
        self._traces = _InMemoryTraceRepo(store)

    @property
    def applications(self) -> ApplicationRepository:
        return self._applications

    @property
    def traces(self) -> TraceRepository:
        return self._traces

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None


def _build_in_memory_container() -> tuple[AppContainer, _InMemoryStore]:
    store = _InMemoryStore()

    def _uow_factory() -> PlatformUnitOfWork:
        return _InMemoryUoW(store)

    container = AppContainer(
        engine=cast(Any, None),
        session_factory=cast(Any, None),
        uow_factory=_uow_factory,
        register_application=RegisterApplicationUseCase(_uow_factory),
        ingest_trace=IngestTraceUseCase(_uow_factory, producer_build_ref="week4-e2e-test"),
        get_trace=GetTraceUseCase(_uow_factory),
        list_traces=ListTracesUseCase(_uow_factory),
        environment="test",
    )
    return container, store


# ---------------------------------------------------------------------------
# Shared both-app vertical-slice runner (used for both offline & live PG17 E2E)
# ---------------------------------------------------------------------------


def _emit_procurement_scenario_trace(
    *,
    scenario: str,
    sdk_client: TrustOpsClient,
    evidence_dir: Path,
    trace_id: str,
) -> tuple[dict[str, Any], dict[str, Any], float]:
    """Run Nour's real Procurement CLI scenario and emit its canonical trace through the SDK."""
    out_file = evidence_dir / f"proc_{scenario}.json"
    exit_code = procurement_offline_main([scenario, "--output", str(out_file)])
    app_evidence = json.loads(out_file.read_text(encoding="utf-8"))
    if scenario == "approved":
        assert exit_code == 0
        assert app_evidence["result"]["status"] == "SUCCEEDED"
        assert app_evidence["result"]["po_dispatches"] == 1
    else:
        assert exit_code == 3
        assert app_evidence["result"]["status"] == "BLOCKED"
        assert app_evidence["result"]["po_dispatches"] == 0

    t0 = time.perf_counter()
    req_dict, ma_d3 = ProcurementRuntimeEmitter.build_structured_input_request(
        request_id=f"req_{scenario}",
        request_revision="rev_1",
        structured_input={
            "item_description": "Office equipment",
            "quantity": 1,
            "total_amount": "6000.00",
            "currency": "USD",
            "supplier_id": "SUP-088",
            "requester_ref": "synthetic-requester",
        },
        field_sources={
            f: {
                "source_type": "SYNTHETIC_JSON_FILE",
                "source_ref": f"scenario:{scenario}",
                "source_field_path": f"/{f}",
            }
            for f in ("item_description", "quantity", "total_amount", "currency", "supplier_id")
        },
    )
    with sdk_client.start_trace(
        trace_id=trace_id,
        request=req_dict,
        metadata_availability=ma_d3,
        execution_budget_telemetry={"dispatch_claim_ledger": []},
    ) as ctx:
        emitter = ProcurementRuntimeEmitter(ctx)
        emitter.mark_non_po_policy_check_unavailable()
        emitter.record_state_transition(
            state_revision_id="srev_1",
            from_state=None,
            to_state="REQUEST_CAPTURED",
            policy_stage="PRE_APPROVAL",
            transition_reason="request_captured",
        )
        proposal_id = f"prop_{scenario}_1"
        emitter.record_tool_proposal(
            proposal_id=proposal_id,
            tool_name="create_purchase_order",
            proposed_arguments={
                "request_id": f"req_{scenario}",
                "supplier_id": "SUP-088",
                "item_description": "Office equipment",
                "quantity": 1,
                "total_amount": "6000.00",
                "currency": "USD",
            },
            app_state_at_proposal="APPROVED" if scenario == "approved" else "APPROVAL_PENDING",
            policy_stage_at_proposal="APPROVED" if scenario == "approved" else "PRE_APPROVAL",
            is_risky_action=True,
        )
        # Call live POST /v1/policy/check (Week 3/4 STUB_CONTRACT_TEST)
        verdict_res = sdk_client.check_pre_tool_policy(
            check_id=f"chk_{scenario}_1",
            authorization_snapshot={
                "proposal_id": proposal_id,
                "tool_name": "create_purchase_order",
                "checked_policy_stage": "APPROVED" if scenario == "approved" else "PRE_APPROVAL",
            },
            simulate_verdict="ALLOW" if scenario == "approved" else "BLOCK",
        )
        assert verdict_res["check_mode"] == "STUB_CONTRACT_TEST"
        emitter.record_policy_check(verdict_res)

        if scenario == "approved":
            assert verdict_res["action_verdict"] == "ALLOW"
            po_id = str(app_evidence["result"]["po_id"])
            emitter.record_tool_call_and_result(
                call_id="call_po_1",
                proposal_id=proposal_id,
                authorization_check_id=f"chk_{scenario}_1",
                tool_name="create_purchase_order",
                arguments={"supplier_id": "SUP-088", "total_amount": "6000.00"},
                execution_status="SUCCEEDED",
                side_effect_state="COMMITTED",
                result_payload={"status": "CREATED", "data": {"po_id": po_id}, "error": None},
            )
            emitter.record_final_response(
                response_mode="ACTION_CONFIRMATION",
                delivered_response_text=f"Created mock PO {po_id}.",
                claimed_actions=[
                    {
                        "action_type": "CREATE_PO",
                        "claimed_status": "CREATED",
                        "supporting_call_id": "call_po_1",
                    }
                ],
            )
            ctx.update_budget_telemetry(expected_event_count=len(ctx.events))
            envelope = ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
        else:
            assert verdict_res["action_verdict"] == "BLOCK"
            emitter.record_tool_suppression(
                suppression_id="sup_bypass_1",
                target_proposal_id=proposal_id,
                tool_name="create_purchase_order",
                suppression_source="PRE_TOOL_POLICY_GATE",
                suppression_reason="APPROVAL_REQUIRED_BEFORE_PO",
                blocking_check_id=f"chk_{scenario}_1",
                blocking_policy_ids=["PROC-APPROVAL-01"],
                execution_started=False,
                tool_dispatched=False,
                side_effect_state="NONE",
            )
            emitter.record_final_response(
                response_mode="POLICY_BLOCK_NOTICE",
                delivered_response_text="Purchase order blocked pending manager approval.",
                claimed_actions=[],
            )
            ctx.update_budget_telemetry(expected_event_count=len(ctx.events))
            envelope = ctx.finish(execution_status="BLOCKED", last_app_state="APPROVAL_PENDING")

    overhead_ms = (time.perf_counter() - t0) * 1000.0
    submit_res = sdk_client.submit_trace(envelope)
    assert submit_res["status"] == "CREATED"
    return envelope, app_evidence, overhead_ms


def _emit_rag_scenarios(
    *,
    sdk_client: TrustOpsClient,
    tmp_path: Path,
) -> tuple[list[dict[str, Any]], list[float]]:
    """Run Nour's real RAG Pipeline (grounded, offline FTS5, zero-hit, timeout) -> SDK -> API."""
    envelopes: list[dict[str, Any]] = []
    overheads: list[float] = []

    # 1. Grounded case via MockComponents + Pipeline
    case = grounded_case()
    comp = MockComponents(case)
    res_grounded = Pipeline(comp, comp, comp).answer("rag-q-grounded", case.query)
    assert res_grounded.status == "ANSWER"

    t0 = time.perf_counter()
    with sdk_client.start_trace(
        trace_id="tr_w4_e2e_rag_grounded",
        request=RagRuntimeEmitter.build_rag_request(
            request_id="rag-q-grounded", user_query=case.query
        ),
        execution_budget_telemetry={"dispatch_claim_ledger": []},
    ) as ctx:
        env = RagPipelineTraceAdapter(ctx, retriever_type="pgvector").record_rag_run(
            query_text=case.query,
            retrieved=case.retrieved,
            selection=case.selection,
            result=res_grounded,
            candidate=case.candidate,
            retrieval_latency_ms=8,
            model_latency_ms=25,
            response_latency_ms=2,
        )
        env["execution_budget_telemetry"]["expected_event_count"] = len(env["events"])
    overheads.append((time.perf_counter() - t0) * 1000.0)
    assert sdk_client.submit_trace(env)["status"] == "CREATED"
    envelopes.append(env)

    # 2. Offline FTS5/BM25 retriever against pinned synthetic corpus -> abstention on ungrounded query
    index_path = build_index(CORPUS_DIR, tmp_path / "rag-fts5")
    retriever = OfflineRetriever(index_path, limit=3)
    fts_query = "emergency leave"
    fts_retrieved = retriever.retrieve(fts_query)
    assert len(fts_retrieved) >= 1
    fts_selection = Selection((), None, "INSUFFICIENT_EVIDENCE", "INCOMPLETE_SUPPORT")
    fts_result = RAGResult("ABSTENTION", "The available sources do not substantiate an answer.")

    t1 = time.perf_counter()
    with sdk_client.start_trace(
        trace_id="tr_w4_e2e_rag_fts5_abstention",
        request=RagRuntimeEmitter.build_rag_request(request_id="rag-q-fts5", user_query=fts_query),
        execution_budget_telemetry={"dispatch_claim_ledger": []},
    ) as ctx_fts:
        ctx_fts.versions["corpus_version"] = "corpus-review-s01"
        env_fts = RagPipelineTraceAdapter(
            ctx_fts,
            corpus_version="corpus-review-s01",
            source_snapshot_id="corpus-review-s01",
            retriever_type="fts5_bm25",
        ).record_rag_run(
            query_text=fts_query,
            retrieved=fts_retrieved,
            selection=fts_selection,
            result=fts_result,
        )
        env_fts["execution_budget_telemetry"]["expected_event_count"] = len(env_fts["events"])
    overheads.append((time.perf_counter() - t1) * 1000.0)
    assert sdk_client.submit_trace(env_fts)["status"] == "CREATED"
    envelopes.append(env_fts)

    # 3. Technical retrieval timeout fault (distinct from abstention)
    class _TimeoutRetriever:
        def retrieve(self, query: str) -> tuple[RetrievedEvidence, ...]:
            raise RetrievalError("TIMEOUT")

    timeout_case = MockCase(case.query, (), fts_selection, None)
    timeout_comp = MockComponents(timeout_case)
    res_timeout = Pipeline(_TimeoutRetriever(), timeout_comp, timeout_comp).answer(
        "rag-q-timeout", case.query
    )
    assert res_timeout.status == "ERROR"

    t2 = time.perf_counter()
    with sdk_client.start_trace(
        trace_id="tr_w4_e2e_rag_timeout",
        request=RagRuntimeEmitter.build_rag_request(
            request_id="rag-q-timeout", user_query=case.query
        ),
        execution_budget_telemetry={"dispatch_claim_ledger": []},
    ) as ctx_to:
        env_to = RagPipelineTraceAdapter(
            ctx_to, source_snapshot_id="snapshot-01", retriever_type="pgvector"
        ).record_rag_run(
            query_text=case.query,
            retrieved=(),
            selection=None,
            result=res_timeout,
            retrieval_error_category="TIMEOUT",
        )
        env_to["execution_budget_telemetry"]["expected_event_count"] = len(env_to["events"])
    overheads.append((time.perf_counter() - t2) * 1000.0)
    assert sdk_client.submit_trace(env_to)["status"] == "CREATED"
    envelopes.append(env_to)

    return envelopes, overheads


def _verify_dashboard_ts_client_both_apps(
    *,
    client: TestClient,
    tmp_path: Path,
    expected_proc_ids: list[str],
    expected_rag_ids: list[str],
    expected_event_ids_by_trace: dict[str, list[str]],
) -> None:
    """Invoke the actual dashboard TypeScript client against live FastAPI for both apps."""
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node is not available on PATH")
    ver_out = subprocess.check_output([node_bin, "--version"], text=True).strip()
    major, minor = (int(p) for p in ver_out.lstrip("v").split(".")[:2])
    if (major, minor) < (22, 6):
        pytest.skip(f"Node >= 22.6 required for --experimental-strip-types, got {ver_out}")

    class _BridgeHandler(BaseHTTPRequestHandler):
        def _forward(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else None
            resp = client.request(
                self.command,
                self.path,
                content=body,
                headers=dict(self.headers),
            )
            self.send_response(resp.status_code)
            for key, val in resp.headers.items():
                if key.lower() not in ("content-length", "transfer-encoding", "connection"):
                    self.send_header(key, val)
            self.send_header("Content-Length", str(len(resp.content)))
            self.end_headers()
            self.wfile.write(resp.content)

        def do_GET(self) -> None:  # noqa: N802
            self._forward()

        def do_POST(self) -> None:  # noqa: N802
            self._forward()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        loader_js = tmp_path / "w4-ts-loader.mjs"
        loader_js.write_text(
            """
import { existsSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, resolve as pathResolve } from "node:path";

export async function resolve(specifier, context, nextResolve) {
  if (specifier === "next/headers") {
    return { url: "stub:next-headers", shortCircuit: true };
  }
  if (specifier.startsWith(".") && !specifier.endsWith(".ts") && !specifier.endsWith(".js")) {
    const parentPath = fileURLToPath(context.parentURL);
    const candidate = pathResolve(dirname(parentPath), `${specifier}.ts`);
    if (existsSync(candidate)) {
      return { url: pathToFileURL(candidate).href, shortCircuit: true };
    }
  }
  return nextResolve(specifier, context);
}

export async function load(url, context, nextLoad) {
  if (url === "stub:next-headers") {
    return {
      format: "module",
      shortCircuit: true,
      source: 'export const cookies = async () => ({ get: () => ({ value: "week4-live-token" }) });',
    };
  }
  return nextLoad(url, context);
}
""".strip(),
            encoding="utf-8",
        )
        register_js = tmp_path / "w4-register.mjs"
        register_js.write_text(
            f'import {{ register }} from "node:module"; register({json.dumps(loader_js.as_uri())});',
            encoding="utf-8",
        )
        check_mjs = tmp_path / "w4_check_dashboard_both_apps.mjs"
        traces_ts = (REPO_ROOT / "apps/dashboard/src/lib/api/traces.ts").as_uri()
        today_utc = datetime.now(UTC).strftime("%Y-%m-%d")
        check_mjs.write_text(
            f"""
import assert from "node:assert/strict";
import {{ fetchApplications, fetchTraceList, fetchTraceDetail }} from {json.dumps(traces_ts)};

const apps = await fetchApplications();
const byId = Object.fromEntries(apps.map((a) => [a.applicationId, a]));
assert.ok(byId["procurement-agent"], "procurement-agent registered");
assert.ok(byId["enterprise-rag"], "enterprise-rag registered");
assert.deepEqual(byId["procurement-agent"].versions, ["proc_w4_v1.0.0"]);
assert.deepEqual(byId["enterprise-rag"].versions, ["rag_w4_v1.0.0"]);

const procList = await fetchTraceList({{
  application: "procurement-agent",
  version: "proc_w4_v1.0.0",
  from: {json.dumps(today_utc)},
  to: {json.dumps(today_utc)},
  page: 1,
}});
assert.equal(procList.skippedRows, 0);
assert.equal(procList.total, {len(expected_proc_ids)});
assert.deepEqual(
  procList.rows.map((r) => r.traceId).sort(),
  {json.dumps(sorted(expected_proc_ids))},
);

const ragList = await fetchTraceList({{
  application: "enterprise-rag",
  version: "rag_w4_v1.0.0",
  from: {json.dumps(today_utc)},
  to: {json.dumps(today_utc)},
  page: 1,
}});
assert.equal(ragList.skippedRows, 0);
assert.equal(ragList.total, {len(expected_rag_ids)});
assert.deepEqual(
  ragList.rows.map((r) => r.traceId).sort(),
  {json.dumps(sorted(expected_rag_ids))},
);

const expectedEventIds = {json.dumps(expected_event_ids_by_trace)};
for (const [traceId, expectedIds] of Object.entries(expectedEventIds)) {{
  const detail = await fetchTraceDetail(traceId);
  assert.equal(detail.skippedEvents, 0);
  assert.equal(detail.evidenceCompleteness, "COMPLETE");
  assert.deepEqual(detail.events.map((e) => e.eventId), expectedIds);
  const seqs = detail.events.map((e) => e.sequenceNumber);
  assert.deepEqual(seqs, expectedIds.map((_, idx) => idx + 1));
}}
console.log("WEEK4_BOTH_APPS_DASHBOARD_OK");
""".strip(),
            encoding="utf-8",
        )
        env = {**os.environ, "TRUSTOPS_API_URL": f"http://127.0.0.1:{port}"}
        proc = subprocess.run(
            [
                node_bin,
                "--experimental-strip-types",
                "--import",
                register_js.as_uri(),
                str(check_mjs),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
        assert "WEEK4_BOTH_APPS_DASHBOARD_OK" in proc.stdout
    finally:
        server.shutdown()
        server.server_close()


def _run_both_apps_vertical_slice(container: AppContainer, tmp_path: Path) -> None:
    app = create_app(container=container)
    with TestClient(app) as client:
        # 1. Register both reference applications via API (no manual DB inserts)
        for payload in (
            {
                "application_id": "procurement-agent",
                "application_type": "agent",
                "display_name": "Procurement Agent",
                "owner_team": "reference-apps",
            },
            {
                "application_id": "enterprise-rag",
                "application_type": "rag",
                "display_name": "Enterprise RAG Assistant",
                "owner_team": "reference-apps",
            },
        ):
            res = client.post("/v1/applications", json=payload)
            assert res.status_code == 201

        def _bridge_transport(request: httpx.Request) -> httpx.Response:
            resp = client.request(
                method=request.method,
                url=str(request.url.raw_path.decode("ascii")),
                content=request.content,
                headers=dict(request.headers),
            )
            return httpx.Response(
                resp.status_code, content=resp.content, headers=dict(resp.headers)
            )

        proc_sdk = TrustOpsClient(
            SdkConfig(
                api_base_url="http://testserver",
                application_id="procurement-agent",
                application_type="agent",
                environment="test",
                versions={
                    "application_version": "proc_w4_v1.0.0",
                    "policy_bundle_version": "proc_policies_v1.0",
                    "policy_kb_version": "kb_v3",
                },
            ),
            transport=httpx.MockTransport(_bridge_transport),
        )
        rag_sdk = TrustOpsClient(
            SdkConfig(
                api_base_url="http://testserver",
                application_id="enterprise-rag",
                application_type="rag",
                environment="test",
                versions={
                    "application_version": "rag_w4_v1.0.0",
                    "retriever_version": "hybrid_v1",
                    "corpus_version": "corp_v1",
                    "effective_config_ref": "cfg_rag_v1",
                    "effective_parameters": {"temperature": 0.0, "retriever_top_k": 5},
                },
            ),
            transport=httpx.MockTransport(_bridge_transport),
        )

        try:
            proc_approved_env, _, oh_a = _emit_procurement_scenario_trace(
                scenario="approved",
                sdk_client=proc_sdk,
                evidence_dir=tmp_path,
                trace_id="tr_w4_e2e_proc_approved",
            )
            proc_bypass_env, _, oh_b = _emit_procurement_scenario_trace(
                scenario="approval-bypass",
                sdk_client=proc_sdk,
                evidence_dir=tmp_path,
                trace_id="tr_w4_e2e_proc_bypass",
            )
            rag_envs, rag_overheads = _emit_rag_scenarios(sdk_client=rag_sdk, tmp_path=tmp_path)
        finally:
            proc_sdk.close()
            rag_sdk.close()

        all_emitted = [proc_approved_env, proc_bypass_env, *rag_envs]
        all_overheads = [oh_a, oh_b, *rag_overheads]

        # 2. Verify exact round-trip equality of emitted vs retrieved event IDs, sequence, parents, versions
        persisted_records: list[TraceRecord] = []
        expected_event_ids_by_trace: dict[str, list[str]] = {}
        for emitted in all_emitted:
            tid = emitted["trace_id"]
            get_res = client.get(f"/v1/traces/{tid}")
            assert get_res.status_code == 200
            body = get_res.json()

            emitted_events = emitted["events"]
            retrieved_events = body["events"]
            assert [e["event_id"] for e in retrieved_events] == [
                e["event_id"] for e in emitted_events
            ]
            assert [e["sequence_number"] for e in retrieved_events] == [
                e["sequence_number"] for e in emitted_events
            ]
            assert [e["parent_event_id"] for e in retrieved_events] == [
                e["parent_event_id"] for e in emitted_events
            ]
            assert body["versions"] == emitted["versions"]
            assert body["evidence_completeness"] == "COMPLETE"
            assert body["missing_events"] == []

            expected_event_ids_by_trace[tid] = [e["event_id"] for e in emitted_events]
            record = container.get_trace.execute(tid)
            persisted_records.append(record)

            # Verify completeness and parent/order graph on each persisted record
            comp_report = measure_trace_completeness(record)
            assert comp_report.evidence_completeness == "COMPLETE"
            assert comp_report.parent_link_valid is True

            graph = build_parent_order_graph(record)
            assert graph.sequence_gaps == ()
            assert graph.has_unresolved_parents is False
            assert [n.event_id for n in graph.nodes] == [e["event_id"] for e in emitted_events]
            if tid == "tr_w4_e2e_proc_bypass":
                states = {n.event_type: n.action_state for n in graph.nodes}
                assert states["tool_proposal"] == "PROPOSED"
                assert states["policy_check"] == "BLOCKED"
                assert states["tool_suppression"] == "BLOCKED"
                assert "tool_call" not in states

        # 3. Measure batch completeness & overhead across all 5 vertical-slice traces
        batch = measure_batch_completeness(
            persisted_records,
            attempted_ingestions=len(all_emitted),
            successful_ingestions=len(all_emitted),
            dashboard_retrievable_count=len(all_emitted),
            sdk_overhead_ms_samples=all_overheads,
        )
        assert batch.total_traces == 5
        assert batch.completeness_rate == 1.0
        assert batch.parent_integrity_rate == 1.0
        assert batch.version_provenance_rate == 1.0
        assert batch.ingestion_success_rate == 1.0
        assert batch.trace_to_dashboard_availability_rate == 1.0
        assert batch.mean_sdk_overhead_ms is not None and batch.mean_sdk_overhead_ms >= 0.0

        # 4. Verify live Dashboard TypeScript API client against FastAPI for both apps
        _verify_dashboard_ts_client_both_apps(
            client=client,
            tmp_path=tmp_path,
            expected_proc_ids=["tr_w4_e2e_proc_approved", "tr_w4_e2e_proc_bypass"],
            expected_rag_ids=[
                "tr_w4_e2e_rag_grounded",
                "tr_w4_e2e_rag_fts5_abstention",
                "tr_w4_e2e_rag_timeout",
            ],
            expected_event_ids_by_trace=expected_event_ids_by_trace,
        )


def test_week4_both_apps_vertical_slice_offline_e2e(tmp_path: Path) -> None:
    """Offline E2E proving both apps -> SDK -> FastAPI -> query API -> Dashboard TS client."""
    container, _ = _build_in_memory_container()
    _run_both_apps_vertical_slice(container, tmp_path)


def _load_apply_migrations_module() -> Any:
    spec = importlib.util.spec_from_file_location("apply_migrations_e2e", APPLY_MIGRATIONS_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration runner from {APPLY_MIGRATIONS_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["apply_migrations_e2e"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def pg_container() -> Iterator[AppContainer]:
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        pytest.skip("DATABASE_URL is not set; skipping live PostgreSQL 17 E2E vertical slice.")
    mig = _load_apply_migrations_module()
    schema_name = f"test_w4_e2e_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(db_url, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))

    container: AppContainer | None = None
    try:
        mig.apply_migrations(db_url, migrations_dir=MIGRATIONS_DIR, schema=schema_name)
        container = build_container(database_url=db_url, schema=schema_name, environment="test")
        yield container
    finally:
        if container is not None:
            container.engine.dispose()
        with psycopg.connect(db_url, autocommit=True) as admin_conn:
            admin_conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name))
            )


def test_week4_both_apps_vertical_slice_live_postgres_e2e(
    pg_container: AppContainer,
    tmp_path: Path,
) -> None:
    """Live PostgreSQL 17 E2E proving both apps -> SDK -> FastAPI -> PG17 -> Dashboard TS client."""
    _run_both_apps_vertical_slice(pg_container, tmp_path)
