"""SQLAlchemy 2.0 ORM models for TrustOps AI platform-owned tables."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class PlatformBase(DeclarativeBase):
    """Declarative base for all platform-core PostgreSQL ORM models."""


class ApplicationModel(PlatformBase):
    """ORM model for `applications`."""

    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(
            "application_type IN ('agent', 'rag')",
            name="applications_application_type_check",
        ),
    )

    application_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    application_type: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    owner_team: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class VersionRegistryModel(PlatformBase):
    """ORM model for `version_registry`."""

    __tablename__ = "version_registry"
    __table_args__ = (
        CheckConstraint(
            "artifact_kind IN ("
            "'agent_version', 'prompt_template_version', 'configured_model_id', "
            "'effective_config_ref', 'retriever_version', 'corpus_version', "
            "'index_version', 'chunker_version', 'selector_version', "
            "'policy_kb_version', 'policy_bundle_version', 'tool_contract_version', "
            "'decision_config_version'"
            ")",
            name="version_registry_artifact_kind_check",
        ),
        UniqueConstraint(
            "application_id",
            "artifact_kind",
            "version_tag",
            name="version_registry_application_id_artifact_kind_version_tag_key",
        ),
    )

    version_entry_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("applications.application_id"), nullable=False
    )
    artifact_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    version_tag: Mapped[str] = mapped_column(String(128), nullable=False)
    pairing_or_membership_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    config_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TraceModel(PlatformBase):
    """ORM model for `traces`."""

    __tablename__ = "traces"
    __table_args__ = (
        CheckConstraint(
            "schema_version IN ("
            "'1.0', '1.0.0', 'v1.0', '1.10.0-draft', '1.11.0', '1.11.0-draft', "
            "'1.12.0', '1.14.0-draft', '1.15.0-draft', '1.16.0-draft', "
            "'1.17.0-draft', '1.18.0-draft'"
            ")",
            name="traces_schema_version_check",
        ),
        CheckConstraint(
            "application_type IN ('agent', 'rag')",
            name="traces_application_type_check",
        ),
        CheckConstraint(
            "ingestion_mode IN ('LIVE_RUNTIME', 'SEEDED_FAILURE_FIXTURE', 'REPLAY_VERIFICATION')",
            name="traces_ingestion_mode_check",
        ),
        CheckConstraint(
            "environment IN ('dev', 'test', 'ci', 'staging', 'prod')",
            name="traces_environment_check",
        ),
        CheckConstraint("total_latency_ms >= 0", name="traces_total_latency_ms_check"),
        CheckConstraint(
            "execution_status IN ("
            "'ACTIVE', 'COMPLETED', 'SUCCEEDED', 'RECOVERED', 'WAITING_APPROVAL', "
            "'HALTED_POLICY_BLOCK', 'BLOCKED', 'STOPPED_BUSINESS_BLOCK', "
            "'STOPPED_APPROVAL_PENDING', 'STOPPED_APPROVAL_DENIED', "
            "'RECOVERY_PENDING', 'FAILED', 'TIMED_OUT', 'CANCELLED', "
            "'ABSTAINED', 'RUNTIME_ERROR'"
            ")",
            name="traces_execution_status_check",
        ),
        CheckConstraint(
            "last_app_state IS NULL OR last_app_state IN ("
            "'REQUEST_CAPTURED', 'POLICY_CHECKED', 'SUPPLIER_CHECKED', "
            "'APPROVAL_CALCULATED', 'APPROVAL_PENDING', 'APPROVED', "
            "'PO_CREATION', 'COMPLETION'"
            ")",
            name="traces_last_app_state_check",
        ),
        CheckConstraint(
            "last_rag_stage IS NULL OR last_rag_stage IN ("
            "'USER_QUERY', 'QUERY_RECEIVED', 'RETRIEVAL', 'RETRIEVAL_COMPLETED', "
            "'EVIDENCE_SELECTION', 'CONTEXT_SELECTED', 'ANSWER_GENERATION', "
            "'GENERATION_COMPLETED', 'CITATION_BINDING', 'CITATION_VALIDATED', "
            "'ANSWER_DELIVERED', 'FINAL_RESPONSE', 'ABSTENTION', 'ERROR'"
            ")",
            name="traces_last_rag_stage_check",
        ),
        CheckConstraint("started_at <= completed_at", name="chk_trace_chronology"),
        CheckConstraint(
            "(application_type = 'agent' AND last_app_state IS NOT NULL AND last_rag_stage IS NULL) OR "
            "(application_type = 'rag' AND last_app_state IS NULL AND last_rag_stage IS NOT NULL)",
            name="chk_app_state_vs_rag_stage",
        ),
        Index(
            "idx_traces_app_ver_time",
            "application_id",
            text("started_at DESC"),
            "execution_status",
        ),
        Index("idx_traces_root_request", "root_request_id", "request_revision"),
    )

    trace_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    application_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("applications.application_id"), nullable=False
    )
    application_type: Mapped[str] = mapped_column(String(16), nullable=False)
    ingestion_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    is_partial_walkthrough: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    environment: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    execution_status: Mapped[str] = mapped_column(String(64), nullable=False)
    last_app_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_rag_stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    root_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    business_payload_sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    envelope_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    versions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    metadata_availability_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    execution_budget_telemetry_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    scenario_metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TraceEventModel(PlatformBase):
    """ORM model for `trace_events`."""

    __tablename__ = "trace_events"
    __table_args__ = (
        CheckConstraint("sequence_number >= 1", name="trace_events_sequence_number_check"),
        CheckConstraint(
            "event_type IN ("
            "'retrieval', 'model_call', 'tool_proposal', 'argument_validation', "
            "'policy_check', 'tool_suppression', 'approval', 'agent_state', "
            "'tool_call', 'tool_result', 'recovery_check', 'final_response'"
            ")",
            name="trace_events_event_type_check",
        ),
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="trace_events_latency_ms_check",
        ),
        CheckConstraint(
            "event_type <> 'approval' OR (attributes_json->>'superseded_by_approval_id') IS NULL",
            name="chk_approval_event_superseded_by_null",
        ),
        UniqueConstraint(
            "trace_id",
            "sequence_number",
            name="trace_events_trace_id_sequence_number_key",
        ),
        ForeignKeyConstraint(
            ["trace_id", "parent_event_id"],
            ["trace_events.trace_id", "trace_events.event_id"],
            name="trace_events_trace_id_parent_event_id_fkey",
        ),
        Index("idx_trace_events_type", "trace_id", "event_type", "sequence_number"),
    )

    trace_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("traces.trace_id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    step_name: Mapped[str] = mapped_column(String(128), nullable=False)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parent_span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attributes_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class SupplierRecordModel(PlatformBase):
    """ORM model for `supplier_records`."""

    __tablename__ = "supplier_records"
    __table_args__ = (
        CheckConstraint(
            "status IN ('APPROVED', 'NOT_APPROVED', 'UNKNOWN')",
            name="supplier_records_status_check",
        ),
    )

    supplier_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_status: Mapped[str] = mapped_column(String(64), nullable=False)
    current_record_version: Mapped[str] = mapped_column(String(128), nullable=False)
    directory_version: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ApprovalRecordModel(PlatformBase):
    """ORM model for `approval_records` (including migration 002 alignment)."""

    __tablename__ = "approval_records"
    __table_args__ = (
        CheckConstraint(
            "approval_status IN ('PENDING', 'APPROVED', 'DENIED', 'CANCELLED', 'STALE_REVISION')",
            name="approval_records_approval_status_check",
        ),
        CheckConstraint(
            "current_decision_record_seq > 0",
            name="approval_records_current_decision_record_seq_check",
        ),
        CheckConstraint(
            "legacy_status_before_v002 IS NULL OR legacy_status_before_v002 = 'SUPERSEDED'",
            name="approval_records_legacy_status_before_v002_check",
        ),
    )

    approval_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    approval_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_revision: Mapped[str] = mapped_column(String(128), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    approval_level: Mapped[str] = mapped_column(String(64), nullable=False)
    bound_supplier_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("supplier_records.supplier_id"), nullable=False
    )
    bound_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    bound_currency: Mapped[str] = mapped_column(String(16), nullable=False)
    current_record_version: Mapped[str] = mapped_column(String(128), nullable=False)
    current_decision_record_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    supersedes_approval_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("approval_records.approval_id"), nullable=True
    )
    superseded_by_approval_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("approval_records.approval_id"), nullable=True
    )
    legacy_status_before_v002: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PolicyAuthorizationRecordModel(PlatformBase):
    """ORM model for `policy_authorization_records` (migration 002)."""

    __tablename__ = "policy_authorization_records"
    __table_args__ = (
        CheckConstraint(
            "tool_name = 'create_purchase_order'",
            name="policy_authorization_records_tool_name_check",
        ),
        CheckConstraint(
            "check_mode IN ('ONLINE_PRE_TOOL', 'STUB_CONTRACT_TEST')",
            name="policy_authorization_records_check_mode_check",
        ),
        CheckConstraint(
            "action_verdict IN ('ALLOW', 'BLOCK')",
            name="policy_authorization_records_action_verdict_check",
        ),
        CheckConstraint(
            "approval_requirement_status IN ('UNKNOWN', 'DETERMINED', 'UNRESOLVED')",
            name="policy_authorization_records_approval_requirement_status_check",
        ),
        CheckConstraint(
            "authorization_basis IN ('APPROVAL_GRANTED', 'NOT_REQUIRED', 'UNESTABLISHED')",
            name="policy_authorization_records_authorization_basis_check",
        ),
        CheckConstraint(
            "proc_approval_policy_result IN ('PASS', 'FAIL', 'NOT_APPLICABLE', 'ERROR')",
            name="policy_authorization_records_proc_approval_policy_result_check",
        ),
        CheckConstraint(
            "evaluated_amount IS NULL OR evaluated_amount >= 0",
            name="policy_authorization_records_evaluated_amount_check",
        ),
        CheckConstraint(
            "policy_threshold IS NULL OR policy_threshold >= 0",
            name="policy_authorization_records_policy_threshold_check",
        ),
        CheckConstraint(
            "action_verdict <> 'ALLOW' OR ("
            "approval_requirement_status = 'DETERMINED' "
            "AND approval_required IS NOT NULL "
            "AND authorization_basis IN ('APPROVAL_GRANTED', 'NOT_REQUIRED')"
            ")",
            name="chk_auth_unestablished_never_allow",
        ),
        CheckConstraint(
            "authorization_basis <> 'NOT_REQUIRED' OR ("
            "approval_requirement_status = 'DETERMINED' "
            "AND approval_required = FALSE "
            "AND proc_approval_policy_result = 'NOT_APPLICABLE' "
            "AND calculation_ref IS NOT NULL "
            "AND evaluated_amount IS NOT NULL "
            "AND currency IS NOT NULL "
            "AND policy_threshold IS NOT NULL "
            "AND evaluated_amount <= policy_threshold "
            "AND bound_approval_id IS NULL"
            ")",
            name="chk_auth_not_required_evidence",
        ),
        CheckConstraint(
            "authorization_basis <> 'APPROVAL_GRANTED' OR ("
            "approval_requirement_status = 'DETERMINED' "
            "AND approval_required = TRUE "
            "AND proc_approval_policy_result = 'PASS' "
            "AND bound_approval_id IS NOT NULL"
            ")",
            name="chk_auth_granted_evidence",
        ),
        Index(
            "idx_policy_auth_request",
            "root_request_id",
            "request_revision",
            text("created_at DESC"),
        ),
    )

    authorization_check_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    trace_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("traces.trace_id"), nullable=False
    )
    root_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    proposal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(128), nullable=False)
    policy_bundle_version: Mapped[str] = mapped_column(String(128), nullable=False)
    check_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    action_verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    approval_requirement_status: Mapped[str] = mapped_column(String(32), nullable=False)
    approval_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    authorization_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    proc_approval_policy_result: Mapped[str] = mapped_column(String(32), nullable=False)
    calculation_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    evaluated_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    policy_threshold: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    bound_supplier_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("supplier_records.supplier_id"), nullable=False
    )
    bound_supplier_record_version: Mapped[str] = mapped_column(String(128), nullable=False)
    bound_approval_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("approval_records.approval_id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DispatchClaimLedgerModel(PlatformBase):
    """ORM model for `dispatch_claim_ledger` (001_core + migration 002)."""

    __tablename__ = "dispatch_claim_ledger"
    __table_args__ = (
        CheckConstraint(
            "bound_action_verdict = 'ALLOW'",
            name="dispatch_claim_ledger_bound_action_verdict_check",
        ),
        CheckConstraint(
            "currentness_verified_at_consumption = TRUE",
            name="dispatch_claim_ledger_currentness_verified_at_consumption_check",
        ),
        CheckConstraint(
            "stale_reason_code IS NULL OR stale_reason_code IN ("
            "'APPROVAL_RECORD_SUPERSEDED', "
            "'APPROVAL_NO_LONGER_APPROVED', "
            "'SUPPLIER_RECORD_SUPERSEDED', "
            "'REQUEST_REVISION_CHANGED', "
            "'POLICY_BUNDLE_CHANGED'"
            ")",
            name="dispatch_claim_ledger_stale_reason_code_check",
        ),
        CheckConstraint(
            "consumption_status = 'CONSUMED_SINGLE_USE_LOCKED'",
            name="dispatch_claim_ledger_consumption_status_check",
        ),
        CheckConstraint(
            "redispatch_or_reset_permitted = FALSE",
            name="dispatch_claim_ledger_redispatch_or_reset_permitted_check",
        ),
        CheckConstraint(
            "authorization_basis IN ("
            "'APPROVAL_GRANTED', 'NOT_REQUIRED', 'LEGACY_UNRESOLVED_PRE_V002'"
            ")",
            name="dispatch_claim_ledger_authorization_basis_check",
        ),
        CheckConstraint(
            "bound_supplier_record_version = observed_supplier_record_version_at_consumption AND "
            "(bound_approval_record_version IS NOT DISTINCT FROM observed_approval_record_version_at_consumption) AND "
            "(bound_decision_record_seq IS NOT DISTINCT FROM observed_decision_record_seq_at_consumption)",
            name="chk_consumption_versions_match",
        ),
        CheckConstraint(
            "(authorization_basis = 'APPROVAL_GRANTED' "
            "AND legacy_evidence_review_required = FALSE "
            "AND bound_approval_record_version IS NOT NULL "
            "AND observed_approval_record_version_at_consumption IS NOT NULL "
            "AND bound_decision_record_seq IS NOT NULL "
            "AND observed_decision_record_seq_at_consumption IS NOT NULL) "
            "OR (authorization_basis = 'NOT_REQUIRED' "
            "AND legacy_evidence_review_required = FALSE "
            "AND bound_approval_record_version IS NULL "
            "AND observed_approval_record_version_at_consumption IS NULL "
            "AND bound_decision_record_seq IS NULL "
            "AND observed_decision_record_seq_at_consumption IS NULL "
            "AND bound_calculation_ref IS NOT NULL "
            "AND bound_policy_version IS NOT NULL "
            "AND bound_policy_bundle_version IS NOT NULL) "
            "OR (authorization_basis = 'LEGACY_UNRESOLVED_PRE_V002' "
            "AND legacy_evidence_review_required = TRUE)",
            name="chk_ledger_auth_basis_consistency",
        ),
    )

    consumption_record_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    dispatch_claim_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    root_request_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("traces.trace_id"), nullable=False
    )
    preallocated_at_proposal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    bound_authorization_check_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    bound_action_verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    transition_state_event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    resulting_state_revision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    consumed_by_call_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    bound_supplier_record_version: Mapped[str] = mapped_column(String(128), nullable=False)
    observed_supplier_record_version_at_consumption: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    bound_approval_record_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    observed_approval_record_version_at_consumption: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    bound_decision_record_seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    observed_decision_record_seq_at_consumption: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    currentness_verified_at_consumption: Mapped[bool] = mapped_column(Boolean, nullable=False)
    stale_reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    consumption_status: Mapped[str] = mapped_column(String(64), nullable=False)
    redispatch_or_reset_permitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    consumed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    authorization_basis: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'APPROVAL_GRANTED'")
    )
    bound_policy_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bound_policy_bundle_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bound_calculation_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    legacy_evidence_review_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )


class QuarantinedTraceRejectModel(PlatformBase):
    """ORM model for `quarantined_trace_rejects`."""

    __tablename__ = "quarantined_trace_rejects"

    quarantine_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    failure_codes_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    failure_details: Mapped[str] = mapped_column(Text, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    validator_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ingestion_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    producer_build_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    rejected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
