"""Pydantic v2 HTTP request and response schemas for TrustOps API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str


class ReadinessResponse(BaseModel):
    status: str
    database: str


class RegisterApplicationRequest(BaseModel):
    application_id: str = Field(min_length=1, max_length=128)
    application_type: Literal["agent", "rag"]
    display_name: str = Field(min_length=1, max_length=255)
    owner_team: str = Field(min_length=1, max_length=128)


class ApplicationResponse(BaseModel):
    application_id: str
    application_type: Literal["agent", "rag"]
    display_name: str
    owner_team: str
    created_at: datetime | None
    versions: list[str] = Field(default_factory=list)


class ApplicationListResponse(BaseModel):
    items: list[ApplicationResponse]


class RegisterVersionRequest(BaseModel):
    version_entry_id: str = Field(min_length=1, max_length=128)
    artifact_kind: str = Field(min_length=1, max_length=64)
    version_tag: str = Field(min_length=1, max_length=128)
    pairing_or_membership_ref: str | None = Field(default=None, max_length=255)
    config_payload: dict[str, Any] = Field(default_factory=dict)


class VersionRegistryResponse(BaseModel):
    version_entry_id: str
    application_id: str
    artifact_kind: str
    version_tag: str
    pairing_or_membership_ref: str | None
    config_payload: dict[str, Any]
    registered_at: datetime | None


class VersionRegistryListResponse(BaseModel):
    items: list[VersionRegistryResponse]


class TraceIngestionResponse(BaseModel):
    status: Literal["CREATED", "IDEMPOTENT_REPLAY_ACCEPTED"]
    trace_id: str
    envelope_sha256: str


class TraceSummaryResponse(BaseModel):
    trace_id: str
    application_id: str
    application_type: Literal["agent", "rag"]
    application_version: str | None
    started_at: datetime
    completed_at: datetime
    total_latency_ms: int
    execution_status: str
    ingestion_mode: str
    environment: str
    event_count: int
    evidence_completeness: Literal["COMPLETE", "INCOMPLETE", "INCONCLUSIVE"] | None = None
    application_outcome: str | None = None
    last_app_state: str | None
    last_rag_stage: str | None
    scenario_metadata: dict[str, Any] | None = None


class TraceListResponse(BaseModel):
    items: list[TraceSummaryResponse]
    page: int
    page_size: int
    total: int


class TraceEventResponse(BaseModel):
    event_id: str
    trace_id: str
    sequence_number: int
    timestamp: datetime
    event_type: str
    step_name: str
    actor: str
    parent_event_id: str | None
    span_id: str | None
    parent_span_id: str | None
    latency_ms: int | None
    status: str
    attributes: dict[str, Any]


class TraceDetailResponse(BaseModel):
    trace_id: str
    schema_version: str
    application_id: str
    application_type: Literal["agent", "rag"]
    application_version: str | None = None
    ingestion_mode: str
    is_partial_walkthrough: bool
    environment: str
    started_at: datetime
    completed_at: datetime
    total_latency_ms: int
    execution_status: str
    event_count: int | None = None
    evidence_completeness: Literal["COMPLETE", "INCOMPLETE", "INCONCLUSIVE"] | None = None
    application_outcome: str | None = None
    last_app_state: str | None
    last_rag_stage: str | None
    root_request_id: str | None
    request_revision: str | None
    business_payload_sha256: str | None
    envelope_sha256: str | None
    versions: dict[str, Any]
    metadata_availability: dict[str, Any]
    request: dict[str, Any]
    execution_budget_telemetry: dict[str, Any]
    scenario_metadata: dict[str, Any] | None
    ingested_at: datetime | None
    events: list[TraceEventResponse]
    missing_events: list[dict[str, Any]] | None = None


class PreToolPolicyCheckRequest(BaseModel):
    check_id: str = Field(min_length=1, max_length=128)
    authorization_snapshot: dict[str, Any]
    environment: str = Field(default="test", max_length=32)
    check_mode: str = Field(default="STUB_CONTRACT_TEST", max_length=32)
    simulate_verdict: Literal["ALLOW", "BLOCK"] = "ALLOW"
    policy_bundle_version: str = Field(default="proc_policies_v1.0", max_length=128)
    policy_kb_version: str = Field(default="kb_v3", max_length=128)


class PreToolPolicyCheckResponse(BaseModel):
    check_id: str
    target_proposal_id: str
    policy_bundle_version: str
    policy_kb_version: str
    check_mode: Literal["STUB_CONTRACT_TEST"]
    evaluated_policies: list[dict[str, Any]]
    authorization_snapshot: dict[str, Any]
    action_verdict: Literal["ALLOW", "BLOCK"]
    verdict_basis: str
    stub_notice: str
