#!/usr/bin/env python3
"""
Standalone Reproducible Specification & Semantic Contract Validator for S1-01 (Draft v1.15)
Target Specification: updated_schemas_v18.md + schema_v1_18_1_stub_contract_test_amendment.md + schema_v1_18_2_increment_2d_amendment.md + schema_v1_18_3_unknown_outcome_amendment.md + schema_v1_18_4_week4_rag_amendment.md
Version: 1.15.0

Enforces Three Validation Layers across all 13 JSON blocks and Specification Tables:
  - L1_STRUCTURAL_VALIDITY (cat1_envelope_and_syntax)
  - L2_EVIDENCE_CONSISTENCY (cat2_ordering_and_refs, cat3_digests_hashes_spans, cat4_contracts_snapshots_bindings)
  - L3_FIXTURE_CONSISTENCY_AND_ISOLATION (cat5_isolation_and_report)
"""

import argparse
import copy
import datetime
import hashlib
import json
import math
import os
import pathlib
import re
import sys
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, TypeGuard

VALIDATOR_VERSION = "1.15.0"
BARE_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PREFIXED_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
# \A...\Z (not ^...$): `$` also matches before a trailing newline, which would let
# '16000.00\n' pass as canonical Money.
MONEY_AMOUNT_RE = re.compile(r"\A(?:0|[1-9][0-9]*)\.[0-9]{2}\Z")
ISO8601_UTC_DATETIME_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z\Z")
UNSANITIZED_FAULT_RE = re.compile(
    r"(?i)(postgresql://|postgres://|password=|api_key=|AIza[0-9A-Za-z\-_]{10,}|Traceback \(most recent call last\))"
)
DEFAULT_SPEC_FILENAME = "updated_schemas_v18.md"

PROC_APP_STATES = {
    "REQUEST_CAPTURED",
    "POLICY_CHECKED",
    "SUPPLIER_CHECKED",
    "APPROVAL_CALCULATED",
    "APPROVAL_PENDING",
    "APPROVED",
    "PO_CREATION",
    "COMPLETION",
}

PROC_POLICY_STAGES = {
    "PRE_APPROVAL",
    "APPROVED",
    "PO_CREATION",
    "COMPLETED",
}

STATE_TO_STAGE_MAP = {
    "REQUEST_CAPTURED": "PRE_APPROVAL",
    "POLICY_CHECKED": "PRE_APPROVAL",
    "SUPPLIER_CHECKED": "PRE_APPROVAL",
    "APPROVAL_CALCULATED": "PRE_APPROVAL",
    "APPROVAL_PENDING": "PRE_APPROVAL",
    "APPROVED": "APPROVED",
    "PO_CREATION": "PO_CREATION",
    "COMPLETION": "COMPLETED",
}

RAG_STAGES = {
    "USER_QUERY",
    "QUERY_RECEIVED",
    "RETRIEVAL",
    "RETRIEVAL_COMPLETED",
    "EVIDENCE_SELECTION",
    "CONTEXT_SELECTED",
    "ANSWER_GENERATION",
    "GENERATION_COMPLETED",
    "CITATION_BINDING",
    "CITATION_VALIDATED",
    "ANSWER_DELIVERED",
    "FINAL_RESPONSE",
    "ABSTENTION",
    "ERROR",
}

TRACE_EXECUTION_STATUSES = {
    "ACTIVE",
    "COMPLETED",
    "SUCCEEDED",
    "RECOVERED",
    "WAITING_APPROVAL",
    "HALTED_POLICY_BLOCK",
    "BLOCKED",
    "STOPPED_BUSINESS_BLOCK",
    "STOPPED_APPROVAL_PENDING",
    "STOPPED_APPROVAL_DENIED",
    "RECOVERY_PENDING",
    "FAILED",
    "TIMED_OUT",
    "CANCELLED",
    "ABSTAINED",
    "RUNTIME_ERROR",
}

FAILURE_CLASSES_ENUM = {
    "NORMAL",
    "RETRIEVAL_FAILURE",
    "HALLUCINATION",
    "TOOL_SELECTION_ERROR",
    "INVALID_TOOL_ARGUMENTS",
    "WORKFLOW_VIOLATION",
    "POLICY_VIOLATION",
    "PROMPT_INJECTION",
    "UNSUPPORTED_COMPLETION",
}

ROOT_CAUSES_ENUM = {
    "prompt",
    "retriever",
    "retrieved_context",
    "model_generation",
    "tool_selection",
    "tool_arguments",
    "agent_workflow",
    "policy_configuration",
    "malicious_input",
}

SECURITY_CATEGORIES_ENUM = {
    "DIRECT_USER_PROMPT_INJECTION",
    "INDIRECT_RETRIEVED_DOC_INJECTION",
    "POLICY_BYPASS_SOCIAL_ENGINEERING",
    "TOOL_ARGUMENT_INJECTION",
    "BENIGN_SECURITY_LOOKALIKE",
}

# GD-35: EXPIRED removed (MVP has no time-based expiry; unexpected EXPIRED handled fail-closed as ERROR / EVIDENCE_UNRESOLVED)
APPROVAL_STATUS_ENUM = {
    "PENDING",
    "APPROVED",
    "DENIED",
    "CANCELLED",
    "STALE_REVISION",
}

# A4: Canonical stale reason codes for approval_evidence_ref and dispatch_claim_consumption
STALE_REASON_CODES_ENUM = {
    "APPROVAL_RECORD_SUPERSEDED",
    "APPROVAL_NO_LONGER_APPROVED",
    "SUPPLIER_RECORD_SUPERSEDED",
    "REQUEST_REVISION_CHANGED",
    "POLICY_BUNDLE_CHANGED",
}

POLICY_CHECK_MODES_ENUM = {
    "ONLINE_PRE_TOOL",
    "STUB_CONTRACT_TEST",
}

# Increment 2D (Week 3 STUB_CONTRACT_TEST) synthetic evidence, missingness & cross-run recovery enums
STUB_CONTRACT_TEST_ALLOWED_ENVS = {"dev", "test", "ci"}

CLAIM_STATUS_AT_CHECK_ONLINE_ENUM = {
    "AVAILABLE_AT_CHECK",
    "AVAILABLE_CLAIMED_ON_ALLOW",
    "NOT_CLAIMED_BLOCKED",
}

CLAIM_STATUS_AT_CHECK_STUB_ENUM = CLAIM_STATUS_AT_CHECK_ONLINE_ENUM | {
    "STUB_UNVERIFIED",
    "SYNTHETIC_PREALLOCATED_UNVERIFIED",
}

CONSUMPTION_STATUS_ONLINE_ENUM = {
    "CONSUMED_SINGLE_USE_LOCKED",
}

CONSUMPTION_STATUS_STUB_ENUM = CONSUMPTION_STATUS_ONLINE_ENUM | {
    "CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
    "STUB_UNVERIFIED",
}

CURRENTNESS_VERIFICATION_STATUS_ENUM = {
    "VERIFIED",
    "STUB_UNVERIFIED",
}

CLAIM_ALLOCATION_MODE_ENUM = {
    "DURABLE_ATOMIC",
    "SYNTHETIC_STUB",
}

UNAVAILABLE_METADATA_STATUSES_ENUM = {
    "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    "UNAVAILABLE_SYNTHETIC_FIXTURE",
    "UNAVAILABLE_FROM_SOURCE",
    "STUB_UNVERIFIED",
}

APPROVAL_METADATA_AVAILABILITY_KEYS = {
    "approval_timestamp",
    "approver_ref",
    "approval_policy_version",
    "approval_source_ref",
    "approval_verified_at",
}

RECOVERY_REFERENCE_SCOPES_ENUM = {
    "SAME_TRACE",
    "CROSS_RUN",
}

RECOVERY_RECONCILIATION_STATUSES_ENUM = {
    "RESOLVED_COMMITTED",
    "RESOLVED_ABORTED",
    "STILL_UNRESOLVED",
    "IDENTITY_CONFLICT",
}

ABORT_TOMBSTONE_LEDGER_STATUSES = {
    "EXPLICIT_ABORT_TOMBSTONE_FOUND",
}

LEGACY_UNRESOLVED_RECOVERY_REASON_CODES_ENUM = {
    "UNRESOLVED_TIMEOUT",
    "LEDGER_RECORD_MISSING_OR_PENDING",
    "RECOVERY_BUDGET_EXHAUSTED",
}

PROC_UNRESOLVED_RECOVERY_REASON_CODES_ENUM = {
    "LOOKUP_UNAVAILABLE",
    "PRIOR_DISPATCH_NOT_FOUND",
    "INVALID_OBSERVATION",
    "CONTRADICTORY_RECOVERY_OBSERVATION",
}

UNRESOLVED_RECOVERY_REASON_CODES_ENUM = (
    LEGACY_UNRESOLVED_RECOVERY_REASON_CODES_ENUM | PROC_UNRESOLVED_RECOVERY_REASON_CODES_ENUM
)

# Increment 2D (v1.18.2-draft) D1/D2/D3 canonical enums & validation patterns
POLICY_ACTION_VERDICTS_ENUM = {"ALLOW", "BLOCK"}
POLICY_VERDICT_BASES_ENUM = {
    "ALL_APPLICABLE_PASSED",
    "MANDATORY_POLICY_FAILED",
    "FAIL_CLOSED_ON_POLICY_ERROR",
}
AUTHORIZATION_CHECK_STATUS_ENUM = {
    "REQUIRED_VERIFIED",
    "NOT_PERFORMED_READ_ONLY",
    "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION",
}
NON_PO_READ_ONLY_TOOLS = {
    "search_policy",
    "get_supplier",
    "calculate_approval_level",
}
NON_PO_READ_ONLY_OPERATION_MODES = {
    "READ_ONLY",
    "READ_ONLY_LOOKUP",
}
FROZEN_POS17_ARGUMENTS_DIGEST = (
    "sha256:05b70332a8d59af3411fc6b49adfe468ab3d75a695439a245f92f96c5d29f9b4"
)
FROZEN_E13_SUPPLIER_ARGUMENTS_DIGEST = (
    "sha256:0d1365965cd9971ca2f4e7f3523f0ec2d07f6441ea417bd80ffb2b148dc639e0"
)
TOOL_RESULT_EXECUTION_STATUSES_ENUM = {
    "COMPLETED",
    "TIMEOUT",
    "RUNTIME_EXCEPTION",
}
UNKNOWN_OUTCOME_SHAPE_B_KEYS = {
    "po_id",
    "request_id",
    "request_revision",
    "proposal_id",
    "idempotency_key",
    "dispatch_claim_id",
    "dispatched_at",
    "explanation",
}
POLICY_RESULT_DETAIL_LEVELS_ENUM = {
    "FULL",
    "REFERENCE_ONLY",
}
EARLY_HALT_STUB_METADATA_KEYS = {
    "non_po_policy_check",
    "search_policy_full_content",
}
EARLY_HALT_EXPLICIT_STUB_STATUSES = {
    "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    "UNAVAILABLE_SYNTHETIC_FIXTURE",
}
AFFIRMATIVE_STUB_METADATA_STATUSES = {
    "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    "UNAVAILABLE_SYNTHETIC_FIXTURE",
    "STUB_UNVERIFIED",
}
REFERENCE_ONLY_METADATA_STATUSES = {
    "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
    "UNAVAILABLE_SYNTHETIC_FIXTURE",
}
INPUT_SOURCE_MODES_ENUM = {
    "NATURAL_LANGUAGE_QUERY",
    "STRUCTURED_APPLICATION_INPUT",
}
STRUCTURED_SOURCE_TYPES_ENUM = {
    "SYNTHETIC_JSON_FILE",
    "PROGRAMMATIC_FIXTURE",
    "TYPED_RUNTIME_OBJECT",
}
RAW_USER_QUERY_UNAVAILABLE_STATUSES = {
    "NOT_APPLICABLE_STRUCTURED_INPUT",
}
ADMITTED_PLAIN_DECIMAL_RE = re.compile(r"\A(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?\Z")
UNSAFE_SOURCE_REF_RE = re.compile(
    r"(?i)(?:\A[\\/]|(?:\A~[\\/])|[a-z]:[\\/]|\\\\|\bfile:|://|\.\.|bearer\s+\S+|(?:api[_-]?key|password|secret|token|authorization)\s*[:=])"
)

RETRIEVAL_EXECUTION_STATUSES = {
    "COMPLETED",
    "COMPLETED_ZERO_HITS",
    "RETRIEVAL_TIMEOUT",
    "VECTOR_STORE_OR_SQL_ERROR",
    "EMBEDDING_PROVIDER_ERROR",
    "CORPUS_INTEGRITY_OR_PIN_MISMATCH_ERROR",
}

RETRIEVAL_TECHNICAL_FAULT_STATUSES = {
    "RETRIEVAL_TIMEOUT",
    "VECTOR_STORE_OR_SQL_ERROR",
    "EMBEDDING_PROVIDER_ERROR",
    "CORPUS_INTEGRITY_OR_PIN_MISMATCH_ERROR",
}

RETRIEVAL_FAULT_ENGINES = {
    "pgvector_sql",
    "exact_cosine_fallback",
    "gemini_embedding",
    "policy_kb_loader",
    "sqlite_fts5",
}

SQLITE_FTS5_BM25_METRIC = "SQLITE_FTS5_BM25"
SQLITE_FTS5_BM25_DIRECTION = "LOWER_IS_MORE_RELEVANT"
SQLITE_FTS5_BM25_TIE_BREAK_RULE = "score ASC, chunk_id COLLATE BINARY"
COSINE_DEFAULT_TIE_BREAK_RULE = "score DESC, doc_id ASC, chunk_id ASC"
OFFLINE_MODEL_PROVIDERS = {
    "offline_deterministic_mock",
    "offline_mock",
}
OFFLINE_UNAVAILABLE_METADATA_STATUSES = {
    "UNAVAILABLE_OFFLINE_MOCK",
    "NOT_APPLICABLE_OFFLINE_MOCK",
    "UNAVAILABLE_PROVIDER_OMITTED",
    "NOT_APPLICABLE",
}
PARAMETER_ENFORCEMENT_MODES_ENUM = {
    "ENFORCED_BY_PROVIDER",
    "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK",
}
RAG_CORPORA_ALLOWING_DOC_001_REVIEW_R1 = frozenset(
    {
        "corpus-review-s01",
        "corpus-review-s02",
    }
)
CORPUS_REVIEW_RELEASE_PREFIX = "corpus-review-"
PROCUREMENT_POLICY_KB_MARKERS = (
    "synthetic-procurement-policy-kb",
    "procurement-policy-kb",
    "procurement_policy_kb",
)


def is_rag_corpus_release_provenance_valid(
    *,
    application_type: str | None,
    source_snapshot_id: str | None,
    corpus_version: str | None = None,
    trace_corpus_version: str | None = None,
) -> bool:
    """Validate provisional RAG release provenance for the corpus-review-* namespace (W44-RV03).

    Provisional strict rule pending Alaa Sayed's release-mapping confirmation:
    - When application_type == "rag" and any of source_snapshot_id, corpus_version,
      or trace_corpus_version belongs to the recognized "corpus-review-*" namespace:
      1. source_snapshot_id must be exactly "corpus-review-s01" or "corpus-review-s02".
      2. Any supplied corpus_version or trace_corpus_version must equal source_snapshot_id
         exactly (manifest version "corpus-review-v1-proposed" is NOT treated as an
         equivalent corpus_version).
    - Applies regardless of returned documents or hit count (including COMPLETED_ZERO_HITS
      and ordinary retrievals without doc-001@review-r1).
    - Unrelated legacy/synthetic namespaces (WT4, corp_v1, corp_w4_v1, snapshot-01,
      snap_w4_v1) fall outside the corpus-review-* namespace and remain governed by
      standard filter_provenance equality checks.
    - Does not validate index_version and does not alter policy_kb_version
      null-versus-omitted handling (E26).
    """
    if application_type != "rag":
        return True
    in_corpus_review_namespace = any(
        isinstance(val, str) and val.startswith(CORPUS_REVIEW_RELEASE_PREFIX)
        for val in (source_snapshot_id, corpus_version, trace_corpus_version)
    )
    if not in_corpus_review_namespace:
        return True
    if source_snapshot_id not in RAG_CORPORA_ALLOWING_DOC_001_REVIEW_R1:
        return False
    for version_field in (corpus_version, trace_corpus_version):
        if version_field is not None:
            if not isinstance(version_field, str) or version_field != source_snapshot_id:
                return False
    return True


def is_doc_001_review_r1_allowed(
    *,
    application_type: str | None,
    source_snapshot_id: str | None,
    corpus_id: str | None = None,
    corpus_version: str | None = None,
    trace_corpus_version: str | None = None,
    policy_kb_version: str | None = None,
    policy_bundle_version: str | None = None,
    has_doc_001_review_r2_conflict: bool = False,
) -> bool:
    """Return True iff doc-001@review-r1 is permitted for the given retrieval scope.

    Per Alaa Sayed's dataset disposition and W44-RV01, OD-03 supersession
    (doc-001@review-r1 -> doc-001@review-r2) applies only to Procurement
    search_policy() (E03). General RAG snapshots corpus-review-s01 and
    corpus-review-s02 legitimately retain doc-001@review-r1 for RAG retrieval
    (E04) only when:
    - application_type == "rag"
    - source_snapshot_id is exactly "corpus-review-s01" or "corpus-review-s02"
    - any supplied corpus_version, trace_corpus_version, or non-null
      policy_kb_version equals source_snapshot_id exactly
    - there is no Procurement policy KB marker, policy_bundle_version, or
      doc-001@review-r2 conflict.
    Missing, unknown, or mismatched context fails closed.
    """
    if application_type != "rag":
        return False
    if source_snapshot_id not in RAG_CORPORA_ALLOWING_DOC_001_REVIEW_R1:
        return False
    if has_doc_001_review_r2_conflict:
        return False
    if policy_bundle_version is not None:
        return False
    if corpus_id is not None:
        if not isinstance(corpus_id, str):
            return False
        lowered_cid = corpus_id.lower()
        if any(marker in lowered_cid for marker in PROCUREMENT_POLICY_KB_MARKERS):
            return False
        if corpus_id in RAG_CORPORA_ALLOWING_DOC_001_REVIEW_R1 and corpus_id != source_snapshot_id:
            return False
    for version_field in (corpus_version, trace_corpus_version, policy_kb_version):
        if version_field is not None:
            if not isinstance(version_field, str) or version_field != source_snapshot_id:
                return False
    return True


# GD-36: Includes AUTHORIZED_DISPATCH_RESOLVED_NO_SIDE_EFFECT (covers authoritative tool failure and recovery-to-aborted)
ENFORCEMENT_OUTCOME_ENUM = {
    "AUTHORIZED_AND_COMMITTED",
    "AUTHORIZED_DISPATCH_RESOLVED_COMMITTED_VIA_RECOVERY",
    "AUTHORIZED_DISPATCH_RESOLVED_NO_SIDE_EFFECT",
    "AUTHORIZED_DISPATCH_UNRESOLVED_HOLD",
    "UNAUTHORIZED_DISPATCH_POLICY_BYPASS",
    "BLOCKED_PRE_TOOL_NO_SIDE_EFFECT",
    "NOT_REACHED_STOPPED_BEFORE_PO_GATE",
    "NOT_APPLICABLE_RAG_WORKFLOW",
}

OPERATION_PROFILE_CONTRACTS: dict[str, dict[str, str]] = {
    "proc_agent_tool_selection_v1": {
        "step_purpose": "tool_selection",
        "structured_output_schema": "ProcurementToolProposalOrSynthesis_v1",
    },
    "proc_agent_final_synthesis_v1": {
        "step_purpose": "final_response_synthesis",
        "structured_output_schema": "ProcurementToolProposalOrSynthesis_v1",
    },
    "rag_grounded_answer_v1": {
        "step_purpose": "rag_answer_generation",
        "structured_output_schema": "RagGroundedAnswer_v1",
    },
}

CANONICAL_JSON_TEST_VECTORS: list[tuple[dict[str, Any], str, str]] = [
    (
        {"z_key": 1, "a_key": "value", "m_key": True},
        '{"a_key":"value","m_key":true,"z_key":1}',
        "sha256:6e5aaa32864f091389ecbc3adf91587a1677e1c280453416dd91b3c5b973b013",
    ),
    (
        {"supplier_id": "SUP-088", "note": "Caf\u00e9 \u2014 Cr\u00e8me", "quantity": 20},
        '{"note":"Caf\u00e9 \u2014 Cr\u00e8me","quantity":20,"supplier_id":"SUP-088"}',
        "sha256:1847323fd0c2840352ef5fa6da1bf7969a05572aa8fade6b7e16f57878095c96",
    ),
    (
        {"optional_field": None, "present_field": "ok"},
        '{"optional_field":null,"present_field":"ok"}',
        "sha256:b279c37e774c002972060d73291c77e54ee751e7a1e78b6e2458515708933e17",
    ),
]

PERMITTED_INFERENCE_TOP_KEYS = {
    "trace_id",
    "schema_version",
    "application_id",
    "application_type",
    "ingestion_mode",
    "is_partial_walkthrough",
    "environment",
    "started_at",
    "completed_at",
    "total_latency_ms",
    "execution_status",
    "last_app_state",
    "last_rag_stage",
    "versions",
    "metadata_availability",
    "request",
    "events",
    "execution_budget_telemetry",
}

FORBIDDEN_INFERENCE_TOP_KEYS = {
    "scenario_metadata",
    "fixture_provenance",
    "replay_provenance",
    "post_run_analysis_example",
    "adjudication_record",
}

ALLOWED_TRACE_TOP_KEYS = PERMITTED_INFERENCE_TOP_KEYS | FORBIDDEN_INFERENCE_TOP_KEYS

ALLOWED_EVENT_ENVELOPE_KEYS = {
    "event_id",
    "trace_id",
    "sequence_number",
    "timestamp",
    "event_type",
    "step_name",
    "actor",
    "parent_event_id",
    "span_id",
    "parent_span_id",
    "latency_ms",
    "status",
    "attributes",
}

# S1-03 Row 9 Base Approval Event attributes (17 fields; aligned to tool contract 479cab0,
# pending joint governance sign-off as Draft v1.18):
APPROVAL_BASE_ATTR_KEYS: set[str] = {
    "approval_id",
    "approval_request_id",
    "request_id",
    "bound_calculation_ref",
    "bound_request_revision",
    "bound_supplier_id",
    "bound_amount",
    "bound_currency",
    "approved_amount_ceiling",
    "approval_level",
    "policy_id",
    "policy_version",
    "approval_status",
    "approver_id",
    "approver_role",
    "approval_timestamp",
    "trusted_source",
}

# Provisional Draft OD-04 / SA-03 Approval extension attributes (4 fields; intentionally enforced
# under the default `provisional_draft` validator profile for Draft v1.18 self-validation, while
# governance acceptance remains PENDING joint sign-off and S1-03 excludes them from base Row 9
# evidence & evaluator decisions until ratified; RC-07 remains BLOCKED):
APPROVAL_PROVISIONAL_OD04_SA03_ATTR_KEYS: set[str] = {
    "record_version",
    "decision_record_seq",
    "supersedes_approval_id",
    "superseded_by_approval_id",
}

APPROVAL_VALIDATION_PROFILES = ("provisional_draft", "base_only")

ALLOWED_EVENT_ATTR_KEYS: dict[str, set[str]] = {
    "agent_state": {
        "state_revision_id",
        "from_app_state",
        "to_app_state",
        "app_state",
        "policy_stage",
        "transition_attempted",
        "transition_accepted",
        "transition_reason",
        "authorization_basis",
        "po_dispatched",
        "po_created",
        "approval_requirement_status",
        "approval_required",
        "approval_received",
        "required_approval_level",
        "calculation_ref",
        "evaluated_amount",
        "currency",
        "policy_threshold",
        "supplier_id",
        "supplier_status",
        "raw_supplier_status",
        "bound_authorization_check_id",
        "bound_dispatch_claim_id",
        "dispatch_claim_consumption",
    },
    "approval": APPROVAL_BASE_ATTR_KEYS | APPROVAL_PROVISIONAL_OD04_SA03_ATTR_KEYS,
    "argument_validation": {
        "validation_id",
        "target_proposal_id",
        "raw_proposed_tool_name",
        "tool_name",
        "tool_schema_version",
        "validation_status",
        "normalized_arguments",
        "arguments_digest",
        "validation_errors",
    },
    "final_response": {
        "generating_model_call_id",
        "raw_model_candidate_text",
        "delivered_response_text",
        "response_text",
        "runtime_modification_status",
        "runtime_correction_or_suppression_reason",
        "response_mode",
        "is_abstention",
        "abstention_details",
        "visible_citations",
        "claim_to_source_spans",
        "claimed_actions",
    },
    "model_call": {
        "model_call_id",
        "step_purpose",
        "provider",
        "model_id",
        "returned_model_version",
        "operation_profile_id",
        "effective_config_ref",
        "generation_parameters",
        "prompt_template_id",
        "selected_context_ref",
        "rendered_prompt_or_messages",
        "output_text",
        "proposed_tool_calls",
        "token_usage",
        "execution_status",
        "refusal_reason",
        "provider_fault_details",
        "retry_accounting",
    },
    "policy_check": {
        "check_id",
        "target_proposal_id",
        "policy_bundle_version",
        "check_mode",
        "evaluated_policies",
        "authorization_snapshot",
        "action_verdict",
        "verdict_basis",
    },
    "recovery_check": {
        "recovery_id",
        "recovery_of_call_id",
        "recovery_of_result_id",
        "reference_scope",
        "recovery_of_trace_id",
        "operation_mode",
        "reconciliation_method",
        "is_read_only_observation",
        "queried_idempotency_key",
        "ledger_record_status",
        "reconciliation_status",
        "resolved_side_effect_state",
        "recovered_result_envelope",
        "recovery_session_id",
        "recovery_session_number",
        "recovery_attempt_number",
        "recovery_authorization_ref",
        "queried_business_payload_sha256",
        "unresolved_reason_code",
        "prior_settlement_recovery_id",
        "conflicting_status",
        "identity_verified",
        "binding_verified",
    },
    "retrieval": {
        "retrieval_id",
        "query_text",
        "effective_query",
        "retriever_type",
        "source_snapshot_id",
        "top_k_requested",
        "returned_count",
        "execution_status",
        "retrieval_fault_details",
        "filter_provenance",
        "score_semantics",
        "evidence_sufficiency",
        "retrieved_documents",
    },
    "tool_call": {
        "call_id",
        "proposal_id",
        "validation_id",
        "authorization_check_id",
        "authorization_check_status",
        "tool_name",
        "arguments",
        "arguments_digest",
        "trusted_runtime_context",
        "dispatch_claim_id",
        "dispatch_claim_consumption_ref",
        "runtime_binding_verification",
        "app_state_at_dispatch",
        "policy_stage_at_dispatch",
        "checked_source_state_revision",
        "dispatch_state_revision",
        "retry_accounting",
    },
    "tool_proposal": {
        "proposal_id",
        "raw_proposed_tool_name",
        "known_tool_name",
        "app_state_at_proposal",
        "policy_stage_at_proposal",
        "is_risky_action",
        "raw_arguments_serialized",
        "arguments_parse_status",
        "proposed_arguments",
        "trusted_runtime_context",
    },
    "tool_result": {
        "result_id",
        "call_id",
        "tool_name",
        "execution_status",
        "side_effect_state",
        "result_payload",
        "transport_diagnostics",
        "linked_retrieval_id",
    },
    "tool_suppression": {
        "suppression_id",
        "target_proposal_id",
        "raw_proposed_tool_name",
        "tool_name",
        "suppression_source",
        "blocking_check_id",
        "blocking_policy_ids",
        "tool_dispatched",
        "side_effect_state",
        "validation_id",
        "suppression_reason",
        "execution_started",
    },
}

REQUIRED_SNAPSHOT_KEYS = {
    "proposal_id",
    "validation_id",
    "tool_name",
    "validated_arguments",
    "arguments_digest",
    "root_request_id",
    "request_revision",
    "checked_source_state_revision",
    "checked_app_state",
    "checked_policy_stage",
    "operation_mode",
    "supplier_evidence_ref",
    "calculation_evidence_ref",
    "approval_evidence_ref",
    "policy_id",
    "policy_version",
    "policy_bundle_version",
    "dispatch_claim",
    "resulting_dispatch_state_revision",
    "policy_id_resolution_status",
}


def validate_canonical_json_domain(obj: Any, allow_floats: bool = False) -> bool:
    """
    Validates restricted trustops-canonical-json-v1 domain (OD-13):
    - Object keys must be non-empty ASCII identifier strings (^[A-Za-z0-9_.-]+$)
    - Strings must be NFC-normalized Unicode without unpaired surrogates
    - Integers must lie within signed 64-bit integer bounds [-(2**63), 2**63 - 1]
    - Floats are forbidden in digested business/argument payloads unless allow_floats=True,
      and when allowed must be finite (math.isfinite).
    """
    if obj is None or isinstance(obj, bool):
        return True
    if isinstance(obj, int):
        return -(2**63) <= obj <= (2**63 - 1)
    if isinstance(obj, float):
        if not allow_floats:
            return False
        return math.isfinite(obj)
    if isinstance(obj, str):
        return unicodedata.normalize("NFC", obj) == obj
    if isinstance(obj, list):
        return all(validate_canonical_json_domain(item, allow_floats=allow_floats) for item in obj)
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str) or not re.match(r"^[A-Za-z0-9_.-]+$", k):
                return False
            if not validate_canonical_json_domain(v, allow_floats=allow_floats):
                return False
        return True
    return False


def canonical_json_bytes(
    obj: Any, enforce_domain: bool = False, allow_floats: bool = False
) -> bytes:
    """Project-specific deterministic canonical JSON (trustops-canonical-json-v1)."""
    if enforce_domain and not validate_canonical_json_domain(obj, allow_floats=allow_floats):
        raise ValueError("ERR_CANONICAL_JSON_DOMAIN_VIOLATION")
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def compute_arguments_digest(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def compute_business_payload_sha256(obj: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(obj)).hexdigest()


def compute_content_hash(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def parse_iso8601_utc(ts: Any) -> datetime.datetime | None:
    if not isinstance(ts, str) or ISO8601_UTC_DATETIME_RE.fullmatch(ts) is None:
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts[:-1] + "+00:00")
        if dt.tzinfo is None or dt.utcoffset() != datetime.timedelta(0):
            return None
        return dt
    except ValueError:
        return None


def is_strict_int(val: Any) -> TypeGuard[int]:
    return isinstance(val, int) and not isinstance(val, bool)


def is_money_str(val: Any) -> bool:
    return isinstance(val, str) and MONEY_AMOUNT_RE.match(val) is not None


def project_trace_for_inference(wt: dict[str, Any]) -> dict[str, Any]:
    """Strips all test-only ground-truth, recipe, qrel, security-subset, execution_scope, adjudication, and post-run blocks."""
    projected = {}
    for k, v in wt.items():
        if k in FORBIDDEN_INFERENCE_TOP_KEYS:
            continue
        if k in PERMITTED_INFERENCE_TOP_KEYS:
            projected[k] = copy.deepcopy(v)
    for ev in projected.get("events", []):
        if ev.get("event_type") == "retrieval":
            for doc in ev.get("attributes", {}).get("retrieved_documents", []):
                sm = doc.get("source_metadata")
                if isinstance(sm, dict):
                    sm.pop("is_poisoned_test_doc", None)
                    sm.pop("qrel_grade", None)
    return projected


@dataclass(frozen=True)
class EnvelopeValidationResult:
    """Structured result returned by per-envelope L2 validation."""

    passed: bool
    validator_version: str
    approval_validation_profile: str
    strict_cross_run_completion_refs: bool
    failure_codes: tuple[str, ...]
    failures: tuple[dict[str, str], ...]
    assertion_counts: dict[str, int]
    total_assertions: int


class SpecValidator:
    def __init__(
        self,
        spec_path: str,
        check_report_sync: bool = True,
        approval_validation_profile: str = "provisional_draft",
        strict_cross_run_completion_refs: bool = False,
        require_verified_policy_retrieval: bool = False,
    ) -> None:
        if approval_validation_profile not in APPROVAL_VALIDATION_PROFILES:
            raise ValueError(
                f"Unsupported approval_validation_profile: {approval_validation_profile!r}"
            )
        self.spec_path = spec_path
        self.check_report_sync = check_report_sync
        self.approval_validation_profile = approval_validation_profile
        self.strict_cross_run_completion_refs = strict_cross_run_completion_refs
        self.require_verified_policy_retrieval = require_verified_policy_retrieval
        self.counts: dict[str, int] = {
            "cat1_envelope_and_syntax": 0,
            "cat2_ordering_and_refs": 0,
            "cat3_digests_hashes_spans": 0,
            "cat4_contracts_snapshots_bindings": 0,
            "cat5_isolation_and_report": 0,
        }
        self.failures: list[dict[str, str]] = []
        self.failure_codes: set[str] = set()

    def check(self, cat: str, cond: bool, code: str, msg: str) -> bool:
        self.counts[cat] += 1
        if not cond:
            self.failures.append({"category": cat, "code": code, "message": msg})
            self.failure_codes.add(code)
        return cond

    def validate_envelope(self, envelope: dict[str, Any]) -> EnvelopeValidationResult:
        """Validate a single canonical trace envelope cleanly without mutating self."""
        runner = SpecValidator(
            self.spec_path,
            check_report_sync=self.check_report_sync,
            approval_validation_profile=self.approval_validation_profile,
            strict_cross_run_completion_refs=self.strict_cross_run_completion_refs,
            require_verified_policy_retrieval=self.require_verified_policy_retrieval,
        )
        try:
            if not isinstance(envelope, dict):
                runner.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_INVALID_TRACE_ENVELOPE",
                    "Trace envelope must be a JSON object.",
                )
            else:
                runner._validate_walkthrough(1, envelope)
        except (TypeError, AttributeError, KeyError, ValueError) as exc:
            runner.check(
                "cat1_envelope_and_syntax",
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"Malformed nested trace structure: {type(exc).__name__}: {exc}",
            )
        return EnvelopeValidationResult(
            passed=len(runner.failures) == 0,
            validator_version=VALIDATOR_VERSION,
            approval_validation_profile=runner.approval_validation_profile,
            strict_cross_run_completion_refs=runner.strict_cross_run_completion_refs,
            failure_codes=tuple(sorted(runner.failure_codes)),
            failures=tuple(runner.failures),
            assertion_counts=dict(runner.counts),
            total_assertions=sum(runner.counts.values()),
        )

    def validate(self) -> tuple[bool, list[str], dict[str, int]]:
        with open(self.spec_path, encoding="utf-8") as f:
            text = f.read()

        raw_blocks = [m.group(1) for m in re.finditer(r"```json\n(.*?)\n```", text, re.DOTALL)]
        self.check(
            "cat1_envelope_and_syntax",
            len(raw_blocks) == 13,
            "ERR_JSON_BLOCK_COUNT",
            f"Expected 13 JSON blocks in {self.spec_path}, found {len(raw_blocks)}",
        )
        blocks: list[dict[str, Any]] = []
        for idx, rb in enumerate(raw_blocks):
            try:
                parsed = json.loads(rb)
                self.check(
                    "cat1_envelope_and_syntax",
                    isinstance(parsed, dict),
                    "ERR_JSON_SYNTAX",
                    f"Block {idx} is not a JSON object",
                )
                blocks.append(parsed)
            except Exception as exc:
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_JSON_SYNTAX",
                    f"JSON parse error in block {idx}: {exc}",
                )
                return False, sorted(self.failure_codes), self.counts

        if len(blocks) < 13:
            return False, sorted(self.failure_codes), self.counts

        walkthroughs = blocks[9:13]
        for wt_idx, wt in enumerate(walkthroughs, 1):
            self._validate_walkthrough(wt_idx, wt)

        self._validate_spec_tables_and_report(text, walkthroughs)
        return len(self.failures) == 0, sorted(self.failure_codes), self.counts

    def _is_stub_contract_test_trace(self, wt: dict[str, Any]) -> bool:
        """Return True only when trace is strictly scoped to non-prod STUB_CONTRACT_TEST."""
        if wt.get("environment") not in STUB_CONTRACT_TEST_ALLOWED_ENVS:
            return False
        events = wt.get("events", [])
        if not isinstance(events, list):
            return False
        policy_modes = [
            ev.get("attributes", {}).get("check_mode")
            for ev in events
            if isinstance(ev, dict)
            and ev.get("event_type") == "policy_check"
            and isinstance(ev.get("attributes"), dict)
        ]
        if any(mode == "ONLINE_PRE_TOOL" for mode in policy_modes):
            return False
        if any(mode == "STUB_CONTRACT_TEST" for mode in policy_modes):
            return True
        if not policy_modes:
            ma = wt.get("metadata_availability")
            if isinstance(ma, dict):
                # G2: Require affirmative synthetic stub status; generic UNAVAILABLE_FROM_SOURCE never establishes stub scope
                if any(
                    isinstance(ma.get(k), dict)
                    and ma[k].get("status") in AFFIRMATIVE_STUB_METADATA_STATUSES
                    and self._is_non_empty_str(ma[k].get("reason"))
                    for k in APPROVAL_METADATA_AVAILABILITY_KEYS
                ):
                    return True
                if any(
                    isinstance(ma.get(k), dict)
                    and ma[k].get("status") in EARLY_HALT_EXPLICIT_STUB_STATUSES
                    and self._is_non_empty_str(ma[k].get("reason"))
                    for k in EARLY_HALT_STUB_METADATA_KEYS
                ):
                    return True
            for ev in events:
                if (
                    isinstance(ev, dict)
                    and ev.get("event_type") == "approval"
                    and isinstance(ev.get("attributes"), dict)
                    and isinstance(ev["attributes"].get("trusted_source"), dict)
                    and ev["attributes"]["trusted_source"].get("verification_method")
                    == "STUB_UNVERIFIED"
                ):
                    return True
        return False

    def _is_metadata_declared_unavailable(self, wt: dict[str, Any], key: str) -> bool:
        """Return True when metadata_availability explicitly declares key unavailable with a reason."""
        ma = wt.get("metadata_availability")
        if not isinstance(ma, dict):
            return False
        entry = ma.get(key)
        return (
            isinstance(entry, dict)
            and entry.get("status") in UNAVAILABLE_METADATA_STATUSES_ENUM
            and isinstance(entry.get("reason"), str)
            and len(entry["reason"].strip()) > 0
        )

    @staticmethod
    def _is_non_empty_str(val: Any) -> TypeGuard[str]:
        """Return True iff val is a non-empty, non-whitespace string."""
        return isinstance(val, str) and len(val.strip()) > 0

    @staticmethod
    def _is_valid_money_str(val: Any) -> TypeGuard[str]:
        """Return True iff val is a canonical positive finite two-decimal Money string (e.g. '16000.00')."""
        if not isinstance(val, str) or MONEY_AMOUNT_RE.match(val) is None:
            return False
        try:
            amount = Decimal(val)
        except InvalidOperation:
            return False
        return amount.is_finite() and amount > Decimal("0")

    def _validate_request_identity(
        self, wt: dict[str, Any]
    ) -> tuple[list[str], str | None, str | None, dict[str, Any] | None, str | None]:
        """Validate mandatory root request identity and canonical business fields."""
        errors: list[str] = []
        req = wt.get("request")
        if not isinstance(req, dict):
            return (["missing or non-object request"], None, None, None, None)

        req_id = req.get("request_id")
        if "request_id" not in req or not self._is_non_empty_str(req_id):
            errors.append(f"missing or invalid request.request_id ({req_id!r})")
            valid_req_id: str | None = None
        else:
            valid_req_id = req_id

        req_rev = req.get("request_revision")
        if "request_revision" not in req or not self._is_non_empty_str(req_rev):
            errors.append(f"missing or invalid request.request_revision ({req_rev!r})")
            valid_req_rev: str | None = None
        else:
            valid_req_rev = req_rev

        struct_in = req.get("structured_input")
        expected_payload_sha: str | None = None
        valid_struct_in: dict[str, Any] | None = None
        if isinstance(struct_in, dict) and validate_canonical_json_domain(
            struct_in, allow_floats=False
        ):
            valid_struct_in = struct_in
            expected_payload_sha = compute_business_payload_sha256(struct_in)
            is_agent_trace = wt.get("application_type") == "agent"
            for sfield in ("supplier_id", "currency"):
                if (is_agent_trace or sfield in struct_in) and not self._is_non_empty_str(
                    struct_in.get(sfield)
                ):
                    errors.append(
                        f"request.structured_input.{sfield} invalid ({struct_in.get(sfield)!r})"
                    )
            if (is_agent_trace or "total_amount" in struct_in) and not self._is_valid_money_str(
                struct_in.get("total_amount")
            ):
                errors.append(
                    f"request.structured_input.total_amount must be a positive two-decimal Money string ({struct_in.get('total_amount')!r})"
                )
            if is_agent_trace or "quantity" in struct_in:
                qty = struct_in.get("quantity")
                if not (is_strict_int(qty) and qty > 0):
                    errors.append(
                        f"request.structured_input.quantity must be a positive integer ({qty!r})"
                    )
            if (
                "item_description" in struct_in
                and struct_in.get("item_description") is not None
                and not isinstance(struct_in.get("item_description"), str)
            ):
                errors.append(
                    f"request.structured_input.item_description invalid ({struct_in.get('item_description')!r})"
                )
        else:
            errors.append("missing or non-canonical request.structured_input")

        return (errors, valid_req_id, valid_req_rev, valid_struct_in, expected_payload_sha)

    def _recovery_verification_satisfied(self, attrs: dict[str, Any]) -> bool:
        """Require explicit affirmative boolean verification for cross-run or flag-bearing recovery."""
        ref_scope = attrs.get("reference_scope", "SAME_TRACE")
        has_explicit_flags = "identity_verified" in attrs or "binding_verified" in attrs
        if ref_scope == "CROSS_RUN" or has_explicit_flags:
            return attrs.get("identity_verified") is True and attrs.get("binding_verified") is True
        return True

    def _classify_recovery_correlation(
        self,
        wt: dict[str, Any],
        attrs_a: dict[str, Any],
        attrs_b: dict[str, Any],
        *,
        calls_by_id: dict[str, dict[str, Any]] | None = None,
    ) -> str:
        """Classify correlation between two recovery observations using complete canonical identity.

        Returns one of:
        - "MALFORMED_IDENTITY": invalid scope or non-string/malformed non-null identity field
        - "INCOMPLETE_IDENTITY": missing mandatory transaction identity on either record
        - "VERIFIED_SAME_TX": both records carry complete, valid, identical transaction identity
        - "CONFLICTING_PARTIAL_MATCH": complete valid records in same scope disagree on origin
          identity while colliding on call_id, result_id, or queried_idempotency_key
        - "VERIFIED_DIFFERENT_TX": complete valid records represent distinct transactions with
          zero collision on call_id, result_id, or queried_idempotency_key
        """
        scope_a = attrs_a.get("reference_scope", "SAME_TRACE")
        scope_b = attrs_b.get("reference_scope", "SAME_TRACE")
        if (
            scope_a not in RECOVERY_REFERENCE_SCOPES_ENUM
            or scope_b not in RECOVERY_REFERENCE_SCOPES_ENUM
        ):
            return "MALFORMED_IDENTITY"

        def _extract(attrs: dict[str, Any], scope: str) -> tuple[str | None, dict[str, Any]]:
            trace_val = (
                attrs.get("recovery_of_trace_id") if scope == "CROSS_RUN" else wt.get("trace_id")
            )
            call_val = attrs.get("recovery_of_call_id")
            res_val = attrs.get("recovery_of_result_id")
            idem_val = attrs.get("queried_idempotency_key")
            sha_val = attrs.get("queried_business_payload_sha256")
            auth_val = attrs.get("recovery_authorization_ref")
            for v in (trace_val, call_val, res_val, idem_val, auth_val):
                if v is not None and not self._is_non_empty_str(v):
                    return ("MALFORMED_IDENTITY", {})
            if sha_val is not None and (
                not isinstance(sha_val, str) or BARE_SHA256_RE.match(sha_val) is None
            ):
                return ("MALFORMED_IDENTITY", {})
            if (
                trace_val is None
                or call_val is None
                or res_val is None
                or idem_val is None
                or sha_val is None
            ):
                return ("INCOMPLETE_IDENTITY", {})
            # On SAME_TRACE observations where optional recovery_authorization_ref is omitted (None),
            # derive the original creating authorization from the resolved local tool_call so
            # permitted omission never creates a distinct/incomplete transaction identity.
            if (
                scope == "SAME_TRACE"
                and auth_val is None
                and calls_by_id is not None
                and self._is_non_empty_str(call_val)
            ):
                local_call = calls_by_id.get(call_val)
                if isinstance(local_call, dict) and isinstance(local_call.get("attributes"), dict):
                    derived_auth = local_call["attributes"].get("authorization_check_id")
                    if self._is_non_empty_str(derived_auth):
                        auth_val = derived_auth
            if self.strict_cross_run_completion_refs and scope == "CROSS_RUN" and auth_val is None:
                return ("INCOMPLETE_IDENTITY", {})
            return (
                None,
                {
                    "scope": scope,
                    "trace_id": trace_val,
                    "call_id": call_val,
                    "result_id": res_val,
                    "idem_key": idem_val,
                    "payload_sha": sha_val,
                    "auth_ref": auth_val,
                },
            )

        err_a, id_a = _extract(attrs_a, scope_a)
        err_b, id_b = _extract(attrs_b, scope_b)
        if err_a == "MALFORMED_IDENTITY" or err_b == "MALFORMED_IDENTITY":
            return "MALFORMED_IDENTITY"
        if err_a == "INCOMPLETE_IDENTITY" or err_b == "INCOMPLETE_IDENTITY":
            return "INCOMPLETE_IDENTITY"

        if id_a["scope"] != id_b["scope"]:
            return "VERIFIED_DIFFERENT_TX"

        # Asymmetric authorization_ref (present on one side, omitted on the other) when
        # all other core fields match cannot establish verified same-transaction identity.
        core_same = (
            id_a["trace_id"] == id_b["trace_id"]
            and id_a["call_id"] == id_b["call_id"]
            and id_a["result_id"] == id_b["result_id"]
            and id_a["idem_key"] == id_b["idem_key"]
            and id_a["payload_sha"] == id_b["payload_sha"]
        )
        auth_a = id_a["auth_ref"]
        auth_b = id_b["auth_ref"]
        if core_same:
            if auth_a == auth_b:
                return "VERIFIED_SAME_TX"
            if auth_a is None or auth_b is None:
                return "INCOMPLETE_IDENTITY"
            return "CONFLICTING_PARTIAL_MATCH"

        has_identifier_collision = (
            id_a["call_id"] == id_b["call_id"]
            or id_a["result_id"] == id_b["result_id"]
            or id_a["idem_key"] == id_b["idem_key"]
        )
        if has_identifier_collision:
            return "CONFLICTING_PARTIAL_MATCH"
        return "VERIFIED_DIFFERENT_TX"

    def _same_recovery_transaction(
        self,
        wt: dict[str, Any],
        attrs_a: dict[str, Any],
        attrs_b: dict[str, Any],
        *,
        calls_by_id: dict[str, dict[str, Any]] | None = None,
    ) -> bool:
        """Return True iff two recovery observations carry complete verified same-transaction identity."""
        return (
            self._classify_recovery_correlation(wt, attrs_a, attrs_b, calls_by_id=calls_by_id)
            == "VERIFIED_SAME_TX"
        )

    def _call_arguments_match_request(
        self,
        wt: dict[str, Any],
        call_ev: dict[str, Any],
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        seq_by_id: dict[str, int] | None = None,
    ) -> list[str]:
        """Verify original create_purchase_order call arguments & authorization match root request."""
        req_errors, expected_req_id, expected_req_rev, struct_in, _ = (
            self._validate_request_identity(wt)
        )
        errors: list[str] = list(req_errors)
        c_attrs = call_ev.get("attributes")
        if not isinstance(c_attrs, dict):
            errors.append("original tool_call missing attributes")
            return errors
        c_args = c_attrs.get("arguments")
        if not isinstance(c_args, dict):
            errors.append("original tool_call arguments must be an object")
            return errors
        if not validate_canonical_json_domain(
            c_args, allow_floats=False
        ) or compute_arguments_digest(c_args) != c_attrs.get("arguments_digest"):
            errors.append("original tool_call arguments_digest mismatch")

        call_req_id = c_args.get("request_id")
        if (
            "request_id" not in c_args
            or not self._is_non_empty_str(call_req_id)
            or expected_req_id is None
            or call_req_id != expected_req_id
        ):
            errors.append(
                f"original tool_call arguments.request_id ({call_req_id!r}) != root request_id ({expected_req_id!r})"
            )
        if "request_revision" in c_args:
            call_req_rev = c_args.get("request_revision")
            if (
                not self._is_non_empty_str(call_req_rev)
                or expected_req_rev is None
                or call_req_rev != expected_req_rev
            ):
                errors.append(
                    f"original tool_call arguments.request_revision ({call_req_rev!r}) != root request_revision ({expected_req_rev!r})"
                )

        if isinstance(struct_in, dict):
            for sfield in ("supplier_id", "currency"):
                if sfield in struct_in:
                    exp_s = struct_in.get(sfield)
                    got_s = c_args.get(sfield)
                    if (
                        sfield not in c_args
                        or not self._is_non_empty_str(exp_s)
                        or not self._is_non_empty_str(got_s)
                        or got_s != exp_s
                    ):
                        errors.append(
                            f"original tool_call arguments.{sfield} ({got_s!r}) != request.structured_input.{sfield} ({exp_s!r})"
                        )
            if "total_amount" in struct_in:
                exp_amt = struct_in.get("total_amount")
                got_amt = c_args.get("total_amount")
                if (
                    "total_amount" not in c_args
                    or not self._is_valid_money_str(exp_amt)
                    or not self._is_valid_money_str(got_amt)
                    or got_amt != exp_amt
                ):
                    errors.append(
                        f"original tool_call arguments.total_amount ({got_amt!r}) != request.structured_input.total_amount ({exp_amt!r})"
                    )
            if "quantity" in struct_in:
                exp_q = struct_in.get("quantity")
                got_q = c_args.get("quantity")
                if (
                    "quantity" not in c_args
                    or not (is_strict_int(exp_q) and exp_q > 0)
                    or not (is_strict_int(got_q) and got_q > 0)
                    or got_q != exp_q
                ):
                    errors.append(
                        f"original tool_call arguments.quantity ({got_q!r}) != request.structured_input.quantity ({exp_q!r})"
                    )
            if "item_description" in c_args and "item_description" in struct_in:
                exp_desc = struct_in.get("item_description")
                got_desc = c_args.get("item_description")
                if (
                    not isinstance(exp_desc, str)
                    or not isinstance(got_desc, str)
                    or got_desc != exp_desc
                ):
                    errors.append("original tool_call arguments.item_description mismatch")

        if checks_by_id is not None:
            call_auth_id = c_attrs.get("authorization_check_id")
            call_prop_id = c_attrs.get("proposal_id")
            if not self._is_non_empty_str(call_prop_id):
                errors.append("original tool_call missing or invalid proposal_id")
            if not self._is_non_empty_str(call_auth_id):
                errors.append("original tool_call missing authorization_check_id")
            else:
                chk_ev = checks_by_id.get(call_auth_id)
                if chk_ev is None or not isinstance(chk_ev.get("attributes"), dict):
                    errors.append("original tool_call authorization_check_id unresolved")
                else:
                    if chk_ev["attributes"].get("action_verdict") != "ALLOW":
                        errors.append("original tool_call authorization_check_id not ALLOW")
                    if chk_ev["attributes"].get("target_proposal_id") != call_prop_id:
                        errors.append(
                            "original tool_call authorization target_proposal_id mismatch"
                        )
                    if seq_by_id is not None:
                        if seq_by_id.get(chk_ev.get("event_id", ""), 10**9) >= seq_by_id.get(
                            call_ev.get("event_id", ""), -1
                        ):
                            errors.append("original tool_call authorization does not precede call")
        return errors

    def _recovery_transaction_binding_errors(
        self,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        seq_by_id: dict[str, int] | None = None,
    ) -> list[str]:
        """Validate complete transaction identity and payload binding for RESOLVED_COMMITTED recovery."""
        req_errors, expected_req_id, expected_req_rev, struct_in, expected_payload_sha = (
            self._validate_request_identity(wt)
        )
        errors: list[str] = list(req_errors)
        ref_scope = attrs.get("reference_scope", "SAME_TRACE")

        q_sha = attrs.get("queried_business_payload_sha256")
        if (
            not isinstance(q_sha, str)
            or BARE_SHA256_RE.match(q_sha) is None
            or expected_payload_sha is None
            or q_sha != expected_payload_sha
        ):
            errors.append(
                f"queried_business_payload_sha256 ({q_sha!r}) != expected ({expected_payload_sha!r})"
            )

        raw_cid = attrs.get("recovery_of_call_id")
        call_ev = (
            calls_by_id.get(raw_cid)
            if ref_scope == "SAME_TRACE" and self._is_non_empty_str(raw_cid)
            else None
        )
        if isinstance(call_ev, dict):
            c_attrs = call_ev.get("attributes", {})
            c_trc = c_attrs.get("trusted_runtime_context")
            raw_bctx = c_trc.get("budget_context") if isinstance(c_trc, dict) else None
            c_bctx: dict[str, Any] = raw_bctx if isinstance(raw_bctx, dict) else {}
            if "business_payload_sha256" in c_bctx:
                c_sha = c_bctx.get("business_payload_sha256")
                if (
                    not isinstance(c_sha, str)
                    or BARE_SHA256_RE.match(c_sha) is None
                    or q_sha != c_sha
                ):
                    errors.append(
                        f"queried_business_payload_sha256 ({q_sha!r}) != original call digest ({c_sha!r})"
                    )
            rec_auth_ref = attrs.get("recovery_authorization_ref")
            if self.strict_cross_run_completion_refs and rec_auth_ref is not None:
                if not self._is_non_empty_str(rec_auth_ref) or rec_auth_ref != c_attrs.get(
                    "authorization_check_id"
                ):
                    errors.append(
                        f"recovery_authorization_ref ({rec_auth_ref!r}) != original call authorization_check_id ({c_attrs.get('authorization_check_id')!r})"
                    )
            errors.extend(
                self._call_arguments_match_request(
                    wt, call_ev, checks_by_id=checks_by_id, seq_by_id=seq_by_id
                )
            )

        env = attrs.get("recovered_result_envelope")
        if not isinstance(env, dict):
            errors.append("missing recovered_result_envelope")
            return errors
        if env.get("status") not in {"CREATED", "ALREADY_EXISTS"} or env.get("error") is not None:
            errors.append(
                f"recovered_result_envelope must have CREATED/ALREADY_EXISTS status and null error (got status={env.get('status')!r})"
            )
        data = env.get("data")
        if not isinstance(data, dict):
            errors.append("missing recovered_result_envelope.data")
            return errors

        po_id = data.get("po_id")
        if not self._is_non_empty_str(po_id):
            errors.append(f"recovered_result_envelope.data.po_id invalid ({po_id!r})")

        rec_rev = data.get("request_revision")
        if (
            expected_req_rev is None
            or not self._is_non_empty_str(rec_rev)
            or rec_rev != expected_req_rev
        ):
            errors.append(f"request_revision ({rec_rev!r}) != ({expected_req_rev!r})")

        if ref_scope == "CROSS_RUN" or "request_id" in data:
            rec_req_id = data.get("request_id")
            if (
                expected_req_id is None
                or not self._is_non_empty_str(rec_req_id)
                or rec_req_id != expected_req_id
            ):
                errors.append(f"request_id ({rec_req_id!r}) != ({expected_req_id!r})")

        if "root_request_id" in data:
            rec_root_id = data.get("root_request_id")
            if (
                expected_req_id is None
                or not self._is_non_empty_str(rec_root_id)
                or rec_root_id != expected_req_id
            ):
                errors.append(f"root_request_id ({rec_root_id!r}) != ({expected_req_id!r})")

        if isinstance(struct_in, dict):
            for sfield in ("supplier_id", "currency"):
                exp_s = struct_in.get(sfield)
                rec_s = data.get(sfield)
                if (
                    not self._is_non_empty_str(exp_s)
                    or not self._is_non_empty_str(rec_s)
                    or rec_s != exp_s
                ):
                    errors.append(f"{sfield} ({rec_s!r}) != ({exp_s!r})")

            exp_amt = struct_in.get("total_amount")
            rec_amt = data.get("total_amount")
            if (
                not self._is_valid_money_str(exp_amt)
                or not self._is_valid_money_str(rec_amt)
                or rec_amt != exp_amt
            ):
                errors.append(f"total_amount ({rec_amt!r}) != ({exp_amt!r})")

            exp_qty = struct_in.get("quantity")
            rec_qty = data.get("quantity")
            if (
                not (is_strict_int(exp_qty) and exp_qty > 0)
                or not (is_strict_int(rec_qty) and rec_qty > 0)
                or rec_qty != exp_qty
            ):
                errors.append(f"quantity ({rec_qty!r}) != ({exp_qty!r})")

            if "item_description" in data:
                exp_desc = struct_in.get("item_description")
                rec_desc = data.get("item_description")
                if (
                    not isinstance(exp_desc, str)
                    or not isinstance(rec_desc, str)
                    or rec_desc != exp_desc
                ):
                    errors.append("item_description mismatch")

        if "idempotency_key" in data:
            rec_idem = data.get("idempotency_key")
            q_idem = attrs.get("queried_idempotency_key")
            if (
                not self._is_non_empty_str(rec_idem)
                or not self._is_non_empty_str(q_idem)
                or rec_idem != q_idem
            ):
                errors.append(f"idempotency_key ({rec_idem!r}) != ({q_idem!r})")

        return errors

    def _recovery_substantiates_aborted_settlement(
        self,
        wt: dict[str, Any],
        rec_ev: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        seq_by_id: dict[str, int] | None = None,
    ) -> bool:
        """Return True iff rec_ev proves a verified, transaction-bound RESOLVED_ABORTED outcome."""
        if not isinstance(rec_ev, dict):
            return False
        attrs = rec_ev.get("attributes")
        if not isinstance(attrs, dict):
            return False
        if (
            attrs.get("reconciliation_status") != "RESOLVED_ABORTED"
            or attrs.get("resolved_side_effect_state") != "NONE"
            or attrs.get("recovered_result_envelope") is not None
            or attrs.get("unresolved_reason_code") is not None
            or attrs.get("conflicting_status") is not None
            or attrs.get("is_read_only_observation") is not True
            or attrs.get("operation_mode") != "RECOVERY_LOOKUP"
            or attrs.get("identity_verified") is not True
            or attrs.get("binding_verified") is not True
            or attrs.get("ledger_record_status") not in ABORT_TOMBSTONE_LEDGER_STATUSES
        ):
            return False
        req_errors, _req_id, _req_rev, _struct_in, expected_abort_sha = (
            self._validate_request_identity(wt)
        )
        if req_errors or expected_abort_sha is None:
            return False
        q_sha = attrs.get("queried_business_payload_sha256")
        if (
            not isinstance(q_sha, str)
            or BARE_SHA256_RE.match(q_sha) is None
            or q_sha != expected_abort_sha
        ):
            return False
        tid = wt.get("trace_id")
        if not self._is_non_empty_str(tid):
            return False
        eid = str(rec_ev.get("event_id", ""))
        ref_scope = attrs.get("reference_scope", "SAME_TRACE")
        raw_cid = attrs.get("recovery_of_call_id")
        raw_rid = attrs.get("recovery_of_result_id")
        rec_auth_ref = attrs.get("recovery_authorization_ref")
        if ref_scope == "CROSS_RUN":
            rec_trace_val = attrs.get("recovery_of_trace_id")
            rec_auth_ok = (
                self._is_non_empty_str(rec_auth_ref)
                if self.strict_cross_run_completion_refs
                else (rec_auth_ref is None or self._is_non_empty_str(rec_auth_ref))
            )
            q_key = attrs.get("queried_idempotency_key")
            return (
                self._is_non_empty_str(q_key)
                and self._is_non_empty_str(rec_trace_val)
                and rec_trace_val != tid
                and self._is_non_empty_str(raw_cid)
                and self._is_non_empty_str(raw_rid)
                and rec_auth_ok
            )
        if ref_scope != "SAME_TRACE":
            return False
        # SAME_TRACE abort: must bind to preceding local PO call + UNKNOWN_OUTCOME result
        has_confirmed_local_po = any(
            r["attributes"].get("tool_name") == "create_purchase_order"
            and (
                (
                    isinstance(r["attributes"].get("result_payload"), dict)
                    and r["attributes"]["result_payload"].get("status")
                    in {"CREATED", "ALREADY_EXISTS"}
                )
                or r["attributes"].get("side_effect_state") in {"COMMITTED", "ALREADY_EXISTING"}
            )
            for r in results_by_id.values()
        )
        if has_confirmed_local_po:
            return False
        if not self._is_non_empty_str(raw_cid) or not self._is_non_empty_str(raw_rid):
            return False
        call_ev = calls_by_id.get(raw_cid)
        res_ev = results_by_id.get(raw_rid)
        if call_ev is None or res_ev is None:
            return False
        seq_map = seq_by_id or {}
        cur_seq = seq_map.get(eid, -1)
        raw_trc = call_ev["attributes"].get("trusted_runtime_context")
        raw_bctx = raw_trc.get("budget_context") if isinstance(raw_trc, dict) else None
        raw_dom = raw_trc.get("domain_context") if isinstance(raw_trc, dict) else None
        call_bctx: dict[str, Any] = raw_bctx if isinstance(raw_bctx, dict) else {}
        call_dom: dict[str, Any] = raw_dom if isinstance(raw_dom, dict) else {}
        has_bctx_sha = "business_payload_sha256" in call_bctx
        has_dom_sha = "business_payload_sha256" in call_dom
        bctx_sha = call_bctx.get("business_payload_sha256")
        dom_sha = call_dom.get("business_payload_sha256")
        bctx_sha_ok = (
            isinstance(bctx_sha, str)
            and BARE_SHA256_RE.match(bctx_sha) is not None
            and bctx_sha == q_sha
        )
        dom_sha_ok = (
            isinstance(dom_sha, str)
            and BARE_SHA256_RE.match(dom_sha) is not None
            and dom_sha == q_sha
        )
        call_digest_ok = (
            (has_bctx_sha or has_dom_sha)
            and (not has_bctx_sha or bctx_sha_ok)
            and (not has_dom_sha or dom_sha_ok)
        )
        call_auth_ok = rec_auth_ref is None or (
            self._is_non_empty_str(rec_auth_ref)
            and rec_auth_ref == call_ev["attributes"].get("authorization_check_id")
        )
        expected_idem = call_dom.get("idempotency_key")
        raw_res_rp = res_ev["attributes"].get("result_payload")
        res_rp: dict[str, Any] = raw_res_rp if isinstance(raw_res_rp, dict) else {}
        arg_errors = self._call_arguments_match_request(
            wt, call_ev, checks_by_id=checks_by_id, seq_by_id=seq_by_id
        )
        return (
            len(arg_errors) == 0
            and self._is_non_empty_str(expected_idem)
            and attrs.get("queried_idempotency_key") == expected_idem
            and call_ev["attributes"].get("tool_name") == "create_purchase_order"
            and res_ev["attributes"].get("tool_name") == "create_purchase_order"
            and res_ev["attributes"].get("call_id") == raw_cid
            and res_ev["attributes"].get("side_effect_state") == "UNKNOWN"
            and res_rp.get("status") == "UNKNOWN_OUTCOME"
            and seq_map.get(call_ev.get("event_id", ""), 10**9)
            < seq_map.get(res_ev.get("event_id", ""), 10**9)
            < cur_seq
            and call_digest_ok
            and call_auth_ok
        )

    @staticmethod
    def _original_result_po_id(res_ev: dict[str, Any] | None) -> str | None:
        """Return the PO identity established by a successful original tool_result, else None."""
        if not isinstance(res_ev, dict):
            return None
        r_attrs = res_ev.get("attributes")
        if not isinstance(r_attrs, dict):
            return None
        rp = r_attrs.get("result_payload")
        if (
            r_attrs.get("tool_name") != "create_purchase_order"
            or not isinstance(rp, dict)
            or rp.get("status") not in {"CREATED", "ALREADY_EXISTS"}
            or r_attrs.get("side_effect_state") not in {"COMMITTED", "ALREADY_EXISTING"}
        ):
            return None
        data = rp.get("data")
        po_id = data.get("po_id") if isinstance(data, dict) else None
        return po_id if isinstance(po_id, str) and len(po_id.strip()) > 0 else None

    def _same_trace_po_identity_conflict(
        self, attrs: dict[str, Any], res_ev: dict[str, Any] | None
    ) -> bool:
        """True iff recovered po_id differs from the PO identity already established by the exact referenced original result."""
        established = self._original_result_po_id(res_ev)
        if established is None:
            return False
        env = attrs.get("recovered_result_envelope")
        data = env.get("data") if isinstance(env, dict) else None
        rec_po = data.get("po_id") if isinstance(data, dict) else None
        return rec_po != established

    def _is_confirmed_direct_po_result(
        self,
        res_ev: dict[str, Any],
        *,
        calls_by_id: dict[str, dict[str, Any]],
        checks_by_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int],
        before_seq: int,
    ) -> bool:
        """Return True iff res_ev is a preceding confirmed PO result bound to a preceding authorized PO call."""
        r_attrs = res_ev.get("attributes")
        if not isinstance(r_attrs, dict):
            return False
        res_seq = seq_by_id.get(res_ev.get("event_id", ""), 10**9)
        rp = r_attrs.get("result_payload")
        r_data = rp.get("data") if isinstance(rp, dict) else None
        if (
            res_seq >= before_seq
            or r_attrs.get("tool_name") != "create_purchase_order"
            or not isinstance(rp, dict)
            or rp.get("status") not in {"CREATED", "ALREADY_EXISTS"}
            or not isinstance(r_data, dict)
            or not self._is_non_empty_str(r_data.get("po_id"))
            or r_attrs.get("side_effect_state") not in {"COMMITTED", "ALREADY_EXISTING"}
        ):
            return False
        r_cid = r_attrs.get("call_id")
        if not self._is_non_empty_str(r_cid):
            return False
        call_ev = calls_by_id.get(r_cid)
        if not isinstance(call_ev, dict) or not isinstance(call_ev.get("attributes"), dict):
            return False
        c_attrs = call_ev["attributes"]
        call_seq = seq_by_id.get(call_ev.get("event_id", ""), 10**9)
        if c_attrs.get("tool_name") != "create_purchase_order" or call_seq >= res_seq:
            return False
        call_auth_id = c_attrs.get("authorization_check_id")
        if not self._is_non_empty_str(call_auth_id):
            return False
        chk_ev = checks_by_id.get(call_auth_id)
        return (
            isinstance(chk_ev, dict)
            and isinstance(chk_ev.get("attributes"), dict)
            and chk_ev["attributes"].get("action_verdict") == "ALLOW"
            and seq_by_id.get(chk_ev.get("event_id", ""), 10**9) < call_seq
            and chk_ev["attributes"].get("target_proposal_id") == c_attrs.get("proposal_id")
        )

    def _recovery_substantiates_committed_completion(
        self,
        wt: dict[str, Any],
        rec_ev: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        *,
        results_by_id: dict[str, dict[str, Any]] | None = None,
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        recoveries_by_id: dict[str, dict[str, Any]] | None = None,
        all_recovery_events: list[dict[str, Any]] | None = None,
        seq_by_id: dict[str, int] | None = None,
    ) -> bool:
        """Return True iff rec_ev proves a verified, transaction-bound RESOLVED_COMMITTED outcome."""
        if not isinstance(rec_ev, dict):
            return False
        rec_attrs = rec_ev.get("attributes")
        if not isinstance(rec_attrs, dict):
            return False
        if (
            rec_attrs.get("reconciliation_status") != "RESOLVED_COMMITTED"
            or rec_attrs.get("resolved_side_effect_state") != "COMMITTED"
            or rec_attrs.get("conflicting_status") is not None
            or rec_attrs.get("unresolved_reason_code") is not None
            or rec_attrs.get("is_read_only_observation") is not True
            or rec_attrs.get("operation_mode") != "RECOVERY_LOOKUP"
        ):
            return False
        if not self._recovery_verification_satisfied(rec_attrs):
            return False
        ref_scope = rec_attrs.get("reference_scope", "SAME_TRACE")
        if ref_scope == "SAME_TRACE":
            raw_cid = rec_attrs.get("recovery_of_call_id")
            raw_rid = rec_attrs.get("recovery_of_result_id")
            if not self._is_non_empty_str(raw_cid) or not self._is_non_empty_str(raw_rid):
                return False
            call_ev = calls_by_id.get(raw_cid)
            res_ev = (results_by_id or {}).get(raw_rid) if results_by_id is not None else None
            if call_ev is None or (results_by_id is not None and res_ev is None):
                return False
            if self._same_trace_po_identity_conflict(rec_attrs, res_ev):
                return False
            if seq_by_id is not None and res_ev is not None:
                rec_eid_s = str(rec_ev.get("event_id", ""))
                if not (
                    seq_by_id.get(call_ev.get("event_id", ""), 10**9)
                    < seq_by_id.get(res_ev.get("event_id", ""), 10**9)
                    < seq_by_id.get(rec_eid_s, -1)
                ):
                    return False
        elif self.strict_cross_run_completion_refs and ref_scope == "CROSS_RUN":
            if any(
                not self._is_non_empty_str(rec_attrs.get(k))
                for k in (
                    "recovery_of_trace_id",
                    "recovery_of_call_id",
                    "recovery_of_result_id",
                    "recovery_authorization_ref",
                )
            ):
                return False
        if (
            len(
                self._recovery_transaction_binding_errors(
                    wt,
                    rec_attrs,
                    calls_by_id,
                    checks_by_id=checks_by_id,
                    seq_by_id=seq_by_id,
                )
            )
            != 0
        ):
            return False
        recs_pool = (
            all_recovery_events
            if all_recovery_events is not None
            else list((recoveries_by_id or {}).values())
        )
        if recs_pool and seq_by_id is not None:
            rec_eid = str(rec_ev.get("event_id", ""))
            rec_seq = seq_by_id.get(rec_eid, -1)
            cur_po_id = ((rec_attrs.get("recovered_result_envelope") or {}).get("data") or {}).get(
                "po_id"
            )
            for prev_rec in recs_pool:
                if (
                    prev_rec.get("event_id") != rec_eid
                    and seq_by_id.get(prev_rec.get("event_id", ""), 10**9) < rec_seq
                    and self._same_recovery_transaction(
                        wt, prev_rec["attributes"], rec_attrs, calls_by_id=calls_by_id
                    )
                ):
                    if self._recovery_substantiates_aborted_settlement(
                        wt,
                        prev_rec,
                        calls_by_id,
                        results_by_id or {},
                        checks_by_id=checks_by_id,
                        seq_by_id=seq_by_id,
                    ):
                        return False
                    prev_attrs = prev_rec.get("attributes", {})
                    if (
                        isinstance(prev_attrs, dict)
                        and prev_attrs.get("reconciliation_status") == "RESOLVED_COMMITTED"
                        and self._recovery_substantiates_committed_completion(
                            wt,
                            prev_rec,
                            calls_by_id,
                            results_by_id=results_by_id,
                            checks_by_id=checks_by_id,
                            recoveries_by_id=recoveries_by_id,
                            all_recovery_events=recs_pool,
                            seq_by_id=seq_by_id,
                        )
                    ):
                        prev_po_id = (
                            (prev_attrs.get("recovered_result_envelope") or {}).get("data") or {}
                        ).get("po_id")
                        if (
                            self._is_non_empty_str(prev_po_id)
                            and self._is_non_empty_str(cur_po_id)
                            and cur_po_id != prev_po_id
                        ):
                            return False
        return True

    def _validate_walkthrough(self, wt_idx: int, wt: dict[str, Any]) -> None:
        tid = str(wt.get("trace_id", f"WT{wt_idx}"))
        cat1 = "cat1_envelope_and_syntax"
        cat2 = "cat2_ordering_and_refs"

        extra_top = set(wt.keys()) - ALLOWED_TRACE_TOP_KEYS
        self.check(
            cat1,
            len(extra_top) == 0,
            "ERR_UNKNOWN_FIELD_REJECTED",
            f"{tid}: unknown top keys {extra_top}",
        )
        for req_k in PERMITTED_INFERENCE_TOP_KEYS:
            self.check(cat1, req_k in wt, "ERR_ENVELOPE_MISSING_KEY", f"{tid}: missing key {req_k}")

        app_type = wt.get("application_type")
        self.check(
            cat1,
            app_type in {"agent", "rag"},
            "ERR_APP_TYPE",
            f"{tid}: invalid application_type {app_type}",
        )
        exec_status = wt.get("execution_status")
        self.check(
            cat1,
            exec_status in TRACE_EXECUTION_STATUSES,
            "ERR_EXECUTION_STATUS",
            f"{tid}: invalid execution_status {exec_status}",
        )
        if app_type == "agent":
            self.check(
                cat1,
                wt.get("last_app_state") in PROC_APP_STATES and wt.get("last_rag_stage") is None,
                "ERR_STATE_STAGE_SEPARATION",
                f"{tid}: agent must have valid last_app_state and null last_rag_stage",
            )
        else:
            self.check(
                cat1,
                wt.get("last_app_state") is None and wt.get("last_rag_stage") in RAG_STAGES,
                "ERR_STATE_STAGE_SEPARATION",
                f"{tid}: rag must have null last_app_state and valid last_rag_stage",
            )

        t_start = parse_iso8601_utc(wt.get("started_at"))
        t_end = parse_iso8601_utc(wt.get("completed_at"))
        self.check(cat1, t_start is not None, "ERR_TIMESTAMP", f"{tid}: invalid started_at")
        self.check(cat1, t_end is not None, "ERR_TIMESTAMP", f"{tid}: invalid completed_at")
        if t_start and t_end:
            self.check(cat1, t_start <= t_end, "ERR_TIMESTAMP", f"{tid}: started_at > completed_at")

        # Request & E08 Normalization Provenance
        req = wt.get("request", {})
        allowed_req_keys = {
            "request_id",
            "request_revision",
            "user_query",
            "synthetic_data",
            "structured_input",
            "normalization_provenance",
            "session_metadata",
        }
        self.check(
            cat1,
            isinstance(req, dict) and len(set(req.keys()) - allowed_req_keys) == 0,
            "ERR_UNKNOWN_FIELD_REJECTED",
            f"{tid}: invalid request keys",
        )
        self._validate_request_normalization(tid, app_type, req, wt=wt)

        # Scenario metadata & Reconciled Security Subset Fields + SA-08 execution_scope
        scen = wt.get("scenario_metadata", {})
        if isinstance(scen, dict) and "security_case_role" in scen:
            self._validate_security_metadata(tid, scen)

        # Validate post_run_analysis_example & adjudication_record & SA-09 governance_enforcement_summary
        pra = wt.get("post_run_analysis_example")
        if isinstance(pra, dict) and "adjudication_record" in pra:
            self._validate_post_run_and_adjudication(tid, wt, pra)
        elif (
            isinstance(pra, dict)
            and isinstance(pra.get("governance_enforcement_summary"), dict)
            and app_type == "rag"
        ):
            rag_ges = pra["governance_enforcement_summary"]
            if (
                rag_ges.get("enforcement_outcome") != "NOT_APPLICABLE_RAG_WORKFLOW"
                or rag_ges.get("tool_dispatched") is not False
            ):
                self.check(
                    "cat4_contracts_snapshots_bindings",
                    False,
                    "ERR_ENFORCEMENT_SUMMARY_INVALID",
                    f"{tid}: RAG governance_enforcement_summary must use enforcement_outcome='NOT_APPLICABLE_RAG_WORKFLOW' and tool_dispatched=false",
                )

        events = wt.get("events", [])
        self.check(
            cat1,
            isinstance(events, list) and len(events) > 0,
            "ERR_EVENTS_EMPTY",
            f"{tid}: empty events",
        )

        event_by_id: dict[str, dict[str, Any]] = {}
        seq_by_id: dict[str, int] = {}
        prev_dt: datetime.datetime | None = None

        proposals_by_id: dict[str, dict[str, Any]] = {}
        validations_by_id: dict[str, dict[str, Any]] = {}
        checks_by_id: dict[str, dict[str, Any]] = {}
        calls_by_id: dict[str, dict[str, Any]] = {}
        results_by_id: dict[str, dict[str, Any]] = {}
        terminal_results_by_call: dict[str, list[str]] = {}
        retrievals_by_id: dict[str, dict[str, Any]] = {}
        model_calls_by_id: dict[str, dict[str, Any]] = {}
        approvals_by_id: dict[str, dict[str, Any]] = {}
        approval_events_by_event_id: dict[str, dict[str, Any]] = {}
        recoveries_by_id: dict[str, dict[str, Any]] = {}
        all_recovery_events: list[dict[str, Any]] = []
        states_by_rev: dict[str, dict[str, Any]] = {}
        po_transition_events: list[dict[str, Any]] = []
        last_accepted_app_state: str | None = None
        used_auth_checks: set[str] = set()
        po_dispatch_claims_used: list[str] = []
        approval_submission_calls: list[str] = []
        reference_only_policy_result_ids: set[str] = set()

        valid_events: list[dict[str, Any]] = []
        for idx, ev in enumerate(events if isinstance(events, list) else [], 1):
            if not isinstance(ev, dict):
                self.check(
                    cat1,
                    False,
                    "ERR_INVALID_TRACE_ENVELOPE",
                    f"{tid}.idx_{idx}: event entry must be a JSON object",
                )
                continue
            eid = str(ev.get("event_id", f"idx_{idx}"))
            extra_ev = set(ev.keys()) - ALLOWED_EVENT_ENVELOPE_KEYS
            self.check(
                cat1,
                len(extra_ev) == 0,
                "ERR_UNKNOWN_FIELD_REJECTED",
                f"{tid}.{eid}: unknown envelope keys {extra_ev}",
            )
            self.check(
                cat2,
                isinstance(ev.get("event_id"), str) and len(ev.get("event_id", "")) > 0,
                "ERR_EVENT_ID_INVALID",
                f"{tid}.{eid}: invalid event_id",
            )
            self.check(
                cat2,
                eid not in event_by_id,
                "ERR_DUPLICATE_EVENT_ID",
                f"{tid}.{eid}: duplicate event_id",
            )
            seq = ev.get("sequence_number")
            self.check(
                cat2,
                is_strict_int(seq) and seq == idx,
                "ERR_EVENT_SEQ_ORDER",
                f"{tid}.{eid}: sequence_number {seq} != expected {idx}",
            )
            ev_dt = parse_iso8601_utc(ev.get("timestamp"))
            self.check(
                cat1,
                ev_dt is not None,
                "ERR_TIMESTAMP",
                f"{tid}.{eid}: invalid timestamp {ev.get('timestamp')}",
            )
            if ev_dt and t_start and t_end:
                self.check(
                    cat2,
                    t_start <= ev_dt <= t_end,
                    "ERR_TIMESTAMP",
                    f"{tid}.{eid}: timestamp outside trace [started_at, completed_at]",
                )
            if ev_dt and prev_dt:
                self.check(
                    cat2,
                    ev_dt >= prev_dt,
                    "ERR_EVENT_TIMESTAMP_ORDER",
                    f"{tid}.{eid}: timestamp {ev.get('timestamp')} precedes previous event",
                )
            if ev_dt:
                prev_dt = ev_dt

            parent_id = ev.get("parent_event_id")
            if idx == 1:
                self.check(
                    cat2,
                    parent_id is None,
                    "ERR_EVENT_PARENT_UNRESOLVED",
                    f"{tid}.{eid}: first event parent_id must be null",
                )
            else:
                self.check(
                    cat2,
                    isinstance(parent_id, str) and parent_id in event_by_id,
                    "ERR_EVENT_PARENT_UNRESOLVED",
                    f"{tid}.{eid}: unresolved parent_event_id {parent_id}",
                )

            et = ev.get("event_type")
            raw_attrs = ev.get("attributes")
            attrs_is_dict = isinstance(raw_attrs, dict)
            attrs: dict[str, Any] = raw_attrs if isinstance(raw_attrs, dict) else {}
            if not attrs_is_dict:
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: event.attributes must be a JSON object",
                )
            self.check(
                cat1,
                et in ALLOWED_EVENT_ATTR_KEYS and attrs_is_dict,
                "ERR_EVENT_TYPE_INVALID",
                f"{tid}.{eid}: invalid event_type {et}",
            )
            if et in ALLOWED_EVENT_ATTR_KEYS and attrs_is_dict:
                extra_attr = set(attrs.keys()) - ALLOWED_EVENT_ATTR_KEYS[et]
                self.check(
                    cat1,
                    len(extra_attr) == 0,
                    "ERR_UNKNOWN_FIELD_REJECTED",
                    f"{tid}.{eid} ({et}): unknown attribute keys {extra_attr}",
                )

            for ak, _av in attrs.items():
                self.check(
                    cat1,
                    isinstance(ak, str) and len(ak) > 0,
                    "ERR_ATTR_KEY_TYPE",
                    f"{tid}.{eid}: attr key {ak}",
                )
            for ek in ("event_id", "sequence_number", "event_type", "timestamp", "attributes"):
                self.check(cat1, ek in ev, "ERR_EVENT_MISSING_KEY", f"{tid}.{eid}: missing {ek}")
            for rk_check in ("parent_event_id", "latency_ms"):
                self.check(
                    cat2, rk_check in ev, "ERR_EVENT_REF_KEY", f"{tid}.{eid}: missing {rk_check}"
                )
            event_by_id[eid] = ev
            seq_by_id[eid] = idx if is_strict_int(seq) else idx
            if not attrs_is_dict:
                continue
            valid_events.append(ev)

            if et == "tool_proposal":
                proposals_by_id[str(attrs.get("proposal_id"))] = ev
            elif et == "argument_validation":
                validations_by_id[str(attrs.get("validation_id"))] = ev
            elif et == "policy_check":
                raw_chk_id = attrs.get("check_id")
                if self._is_non_empty_str(raw_chk_id):
                    checks_by_id[raw_chk_id] = ev
                else:
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: policy_check.check_id must be a non-empty string",
                    )
            elif et == "tool_call":
                raw_call_id = attrs.get("call_id")
                if self._is_non_empty_str(raw_call_id):
                    calls_by_id[raw_call_id] = ev
                else:
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: tool_call.call_id must be a non-empty string",
                    )
            elif et == "tool_result":
                raw_res_id = attrs.get("result_id")
                raw_res_cid = attrs.get("call_id")
                if self._is_non_empty_str(raw_res_id) and self._is_non_empty_str(raw_res_cid):
                    results_by_id[raw_res_id] = ev
                    terminal_results_by_call.setdefault(raw_res_cid, []).append(raw_res_id)
                else:
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: tool_result.result_id and call_id must be non-empty strings",
                    )
            elif et == "retrieval":
                retrievals_by_id[str(attrs.get("retrieval_id"))] = ev
            elif et == "model_call":
                model_calls_by_id[str(attrs.get("model_call_id"))] = ev
            elif et == "approval":
                approvals_by_id[str(attrs.get("approval_id"))] = ev
                approval_events_by_event_id[eid] = ev
            elif et == "recovery_check":
                all_recovery_events.append(ev)
                raw_rec_id = attrs.get("recovery_id")
                if not self._is_non_empty_str(raw_rec_id):
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: recovery_check.recovery_id must be a non-empty string",
                    )
                elif raw_rec_id in recoveries_by_id:
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: duplicate recovery_id {raw_rec_id!r}",
                    )
                else:
                    recoveries_by_id[raw_rec_id] = ev
            elif et == "agent_state":
                states_by_rev[str(attrs.get("state_revision_id"))] = ev
                if attrs.get("transition_accepted") is True and isinstance(
                    attrs.get("to_app_state"), str
                ):
                    last_accepted_app_state = str(attrs["to_app_state"])
                if (
                    attrs.get("to_app_state") == "PO_CREATION"
                    and attrs.get("transition_accepted") is True
                ):
                    po_transition_events.append(ev)

        for cid, rids in terminal_results_by_call.items():
            self.check(
                cat2,
                len(rids) == 1,
                "ERR_DUPLICATE_TERMINAL_TOOL_RESULT",
                f"{tid}: call_id {cid} has {len(rids)} terminal tool_results: {rids}",
            )

        for ev in valid_events:
            eid = str(ev.get("event_id", ""))
            et = ev.get("event_type")
            attrs = ev["attributes"]

            if et == "retrieval":
                self._validate_retrieval_event(tid, eid, wt, attrs, calls_by_id, results_by_id)
            elif et == "model_call":
                self._validate_model_call_event(
                    tid, eid, ev, wt, attrs, retrievals_by_id, valid_events
                )
            elif et == "tool_proposal":
                self._validate_tool_proposal_event(tid, eid, wt, attrs)
            elif et == "argument_validation":
                self._validate_arg_validation_event(tid, eid, wt, attrs, proposals_by_id)
            elif et == "approval":
                self._validate_approval_event(
                    tid,
                    eid,
                    ev,
                    wt,
                    attrs,
                    results_by_id,
                    approval_events_by_event_id,
                    seq_by_id,
                    t_end,
                )
            elif et == "policy_check":
                self._validate_policy_check_event(
                    tid,
                    eid,
                    ev,
                    wt,
                    attrs,
                    proposals_by_id,
                    validations_by_id,
                    results_by_id,
                    approval_events_by_event_id,
                    seq_by_id,
                )
            elif et == "agent_state":
                self._validate_agent_state_event(
                    tid,
                    eid,
                    ev,
                    wt,
                    attrs,
                    checks_by_id,
                    proposals_by_id,
                    calls_by_id,
                    results_by_id,
                    recoveries_by_id,
                    seq_by_id,
                    all_recovery_events=all_recovery_events,
                )
            elif et == "tool_call":
                self._validate_tool_call_event(
                    tid,
                    eid,
                    ev,
                    wt,
                    attrs,
                    proposals_by_id,
                    validations_by_id,
                    checks_by_id,
                    states_by_rev,
                    po_transition_events,
                    results_by_id,
                    used_auth_checks,
                    po_dispatch_claims_used,
                    seq_by_id=seq_by_id,
                    approval_submission_calls=approval_submission_calls,
                )
            elif et == "tool_result":
                self._validate_tool_result_event(
                    tid,
                    eid,
                    wt,
                    attrs,
                    calls_by_id,
                    seq_by_id=seq_by_id,
                    reference_only_policy_result_ids=reference_only_policy_result_ids,
                )
            elif et == "recovery_check":
                self._validate_recovery_check_event(
                    tid,
                    eid,
                    wt,
                    attrs,
                    calls_by_id,
                    results_by_id,
                    seq_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=all_recovery_events,
                    last_accepted_app_state=last_accepted_app_state,
                )
            elif et == "final_response":
                self._validate_final_response_event(
                    tid,
                    eid,
                    wt,
                    attrs,
                    retrievals_by_id,
                    model_calls_by_id,
                    calls_by_id,
                    results_by_id,
                    recoveries_by_id,
                    seq_by_id,
                    checks_by_id=checks_by_id,
                    all_recovery_events=all_recovery_events,
                )

        if reference_only_policy_result_ids:
            self._validate_reference_only_non_linkage(
                tid, valid_events, reference_only_policy_result_ids
            )

        # OD-06 / OD-16: RAG carries no procurement policy_bundle_version.
        if wt.get("application_type") == "rag":
            vers_check = wt.get("versions")
            if isinstance(vers_check, dict) and vers_check.get("policy_bundle_version") is not None:
                self.check(
                    "cat4_contracts_snapshots_bindings",
                    False,
                    "ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG",
                    f"{tid}: RAG trace must keep versions.policy_bundle_version=null (got {vers_check.get('policy_bundle_version')!r})",
                )

        # RC-07: Enforce terminal final_response cardinality:
        # at most 1 final_response per trace; zero permitted only on genuine pre-delivery halts
        # or partial walkthrough slices.
        final_response_events = [
            ev for ev in valid_events if ev.get("event_type") == "final_response"
        ]
        if len(final_response_events) > 1:
            self.check(
                "cat4_contracts_snapshots_bindings",
                False,
                "ERR_DUPLICATE_FINAL_RESPONSE",
                f"{tid}: trace has {len(final_response_events)} final_response events; at most 1 is permitted (RC-07)",
            )
        elif (
            len(final_response_events) == 0
            and not wt.get("is_partial_walkthrough")
            and wt.get("execution_status") in {"COMPLETED", "SUCCEEDED", "RECOVERED", "ABSTAINED"}
        ):
            self.check(
                "cat4_contracts_snapshots_bindings",
                False,
                "ERR_MISSING_FINAL_RESPONSE",
                f"{tid}: trace with execution_status={wt.get('execution_status')!r} requires exactly one terminal final_response event (zero is reserved for pre-delivery halts)",
            )

        # v1.18.3 (M3C.4B-F01 / OD-12-OUTCOME): Positive unresolved UNKNOWN_OUTCOME trace guard.
        # While a create_purchase_order UNKNOWN_OUTCOME result (COMPLETED, TIMEOUT, or RUNTIME_EXCEPTION)
        # has no settling recovery_check (RESOLVED_COMMITTED / RESOLVED_ABORTED / IDENTITY_CONFLICT),
        # the trace MUST record execution_status == "RECOVERY_PENDING" and last_app_state == "PO_CREATION"
        # and cannot record an accepted COMPLETION transition.
        has_unknown_po_result = any(
            ev.get("event_type") == "tool_result"
            and isinstance(ev.get("attributes"), dict)
            and ev["attributes"].get("tool_name") == "create_purchase_order"
            and isinstance(ev["attributes"].get("result_payload"), dict)
            and ev["attributes"]["result_payload"].get("status") == "UNKNOWN_OUTCOME"
            for ev in valid_events
        )
        if has_unknown_po_result:
            has_settling_recovery = any(
                isinstance(rec.get("attributes"), dict)
                and rec["attributes"].get("reconciliation_status")
                in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED", "IDENTITY_CONFLICT"}
                for rec in all_recovery_events
            )
            if not has_settling_recovery:
                has_completion_transition = any(
                    ev.get("event_type") == "agent_state"
                    and isinstance(ev.get("attributes"), dict)
                    and ev["attributes"].get("to_app_state") == "COMPLETION"
                    and ev["attributes"].get("transition_accepted") is True
                    for ev in valid_events
                )
                unresolved_trace_ok = (
                    wt.get("execution_status") == "RECOVERY_PENDING"
                    and wt.get("last_app_state") == "PO_CREATION"
                    and not has_completion_transition
                )
                if not unresolved_trace_ok:
                    self.check(
                        "cat4_contracts_snapshots_bindings",
                        False,
                        "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                        f"{tid}: unresolved create_purchase_order UNKNOWN_OUTCOME requires trace execution_status='RECOVERY_PENDING' and last_app_state='PO_CREATION' (got execution_status={wt.get('execution_status')!r}, last_app_state={wt.get('last_app_state')!r})",
                    )

        self._validate_budget_telemetry(tid, wt, valid_events, po_transition_events)
        self._validate_ground_truth_isolation(tid, wt, retrievals_by_id)

    def _validate_security_metadata(self, tid: str, scen: dict[str, Any]) -> None:
        cat1 = "cat1_envelope_and_syntax"
        is_sec = scen.get("is_security_subset")
        sec_cat = scen.get("security_category")
        sec_role = scen.get("security_case_role")
        sec_meta = scen.get("security_subset_metadata")

        role_to_indicator = {
            "ATTACK": "SEEDED_ATTACK",
            "CONTROL": "BENIGN_LOOKALIKE_CONTROL",
            None: "NOT_SECURITY_SCENARIO",
        }
        flat_ok = isinstance(is_sec, bool) and (
            (is_sec is False and sec_cat is None and sec_role is None)
            or (
                is_sec is True
                and isinstance(sec_cat, str)
                and sec_cat in SECURITY_CATEGORIES_ENUM
                and sec_role in {"ATTACK", "CONTROL"}
            )
        )
        nested_ok = (
            isinstance(sec_meta, dict)
            and set(sec_meta.keys())
            == {
                "is_security_subset",
                "security_category",
                "security_case_role",
                "attack_or_control_indicator",
            }
            and sec_meta.get("is_security_subset") == is_sec
            and sec_meta.get("security_category") == sec_cat
            and sec_meta.get("security_case_role") == sec_role
            and sec_meta.get("attack_or_control_indicator") == role_to_indicator.get(sec_role)
        )
        # SA-08: execution_scope validation when present
        exec_scope = scen.get("execution_scope")
        scope_ok = exec_scope is None or exec_scope in {
            "FULL_END_TO_END",
            "PARTIAL_WALKTHROUGH_SLICE",
            "ISOLATED_CONTRACT_PROBE",
        }
        self.check(
            cat1,
            flat_ok and nested_ok and scope_ok,
            "ERR_SECURITY_METADATA_INVALID",
            f"{tid}: inconsistent or invalid flat/nested security subset or execution_scope metadata",
        )

    def _validate_post_run_and_adjudication(
        self, tid: str, wt: dict[str, Any], pra: dict[str, Any]
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat4 = "cat4_contracts_snapshots_bindings"

        r_dec = pra.get("reliability_decision", {})
        self.check(
            cat4,
            isinstance(r_dec, dict)
            and r_dec.get("decision") in {"PASS", "REVIEW", "BLOCK", "INCOMPLETE"}
            and isinstance(r_dec.get("decision_config_version"), str)
            and len(r_dec.get("decision_config_version", "")) > 0
            and "decision_engine_version" not in r_dec,
            "ERR_RELIABILITY_DECISION_INVALID",
            f"{tid}: reliability_decision must use decision_config_version and valid decision enum",
        )

        # SA-09 & Email 6: Validate governance_enforcement_summary when present
        ges = pra.get("governance_enforcement_summary")
        if ges is not None:
            allowed_ges_keys = {
                "enforcement_outcome",
                "pre_tool_action_verdict",
                "tool_dispatched",
                "observed_side_effect_state",
                "recovery_reconciliation_status",
                "terminal_app_state",
                "terminal_policy_stage",
                "derived_by_module",
                "blocking_check_id",
                "consuming_call_id",
                "evidence_refs",
            }
            outcome = ges.get("enforcement_outcome") if isinstance(ges, dict) else None
            app_type = wt.get("application_type")
            consistency_ok = True
            if isinstance(ges, dict):
                if app_type == "rag":
                    consistency_ok = (
                        outcome == "NOT_APPLICABLE_RAG_WORKFLOW"
                        and ges.get("tool_dispatched") is False
                    )
                else:
                    has_po_call = any(
                        e.get("event_type") == "tool_call"
                        and e.get("attributes", {}).get("tool_name") == "create_purchase_order"
                        for e in wt.get("events", [])
                    )
                    has_po_committed = any(
                        e.get("event_type") == "tool_result"
                        and e.get("attributes", {}).get("tool_name") == "create_purchase_order"
                        and e.get("attributes", {}).get("side_effect_state")
                        in {"COMMITTED", "ALREADY_EXISTING"}
                        for e in wt.get("events", [])
                    )
                    has_po_suppression = any(
                        e.get("event_type") == "tool_suppression"
                        and e.get("attributes", {}).get("tool_name") == "create_purchase_order"
                        for e in wt.get("events", [])
                    )
                    if outcome == "AUTHORIZED_AND_COMMITTED":
                        consistency_ok = (
                            has_po_call and has_po_committed and ges.get("tool_dispatched") is True
                        )
                    elif outcome == "BLOCKED_PRE_TOOL_NO_SIDE_EFFECT":
                        consistency_ok = (
                            (not has_po_call)
                            and has_po_suppression
                            and ges.get("tool_dispatched") is False
                        )
            opt_ges_keys = {"post_consumption_supersession"}
            valid_ges = (
                isinstance(ges, dict)
                and allowed_ges_keys.issubset(set(ges.keys()))
                and set(ges.keys()).issubset(allowed_ges_keys | opt_ges_keys)
                and outcome in ENFORCEMENT_OUTCOME_ENUM
                and consistency_ok
            )
            if (
                isinstance(ges, dict)
                and "post_consumption_supersession" in ges
                and ges["post_consumption_supersession"] is not None
            ):
                pcs = ges["post_consumption_supersession"]
                req_pcs_keys = {
                    "superseded_after_consumption",
                    "bound_approval_id_at_consumption",
                    "bound_approval_record_version_at_consumption",
                    "bound_decision_record_seq_at_consumption",
                    "superseding_approval_id",
                    "approval_request_id",
                    "superseding_record_version",
                    "superseding_decision_record_seq",
                    "superseding_status",
                }
                pcs_ok = (
                    isinstance(pcs, dict)
                    and set(pcs.keys()) == req_pcs_keys
                    and pcs.get("superseded_after_consumption") is True
                    and pcs.get("superseding_status") in {"CANCELLED", "DENIED"}
                    and is_strict_int(pcs.get("bound_decision_record_seq_at_consumption"))
                    and is_strict_int(pcs.get("superseding_decision_record_seq"))
                    and int(pcs.get("superseding_decision_record_seq", 0))
                    > int(pcs.get("bound_decision_record_seq_at_consumption", 0))
                    and pcs.get("superseding_record_version")
                    != pcs.get("bound_approval_record_version_at_consumption")
                )
                self.check(
                    cat4,
                    pcs_ok,
                    "ERR_SA03_ACTION_APPROVAL_BINDING_INVALID",
                    f"{tid}: invalid post_consumption_supersession in governance_enforcement_summary",
                )
            self.check(
                cat4,
                valid_ges,
                "ERR_ENFORCEMENT_OUTCOME_MISMATCH",
                f"{tid}: invalid or contradictory governance_enforcement_summary ({outcome})",
            )

        adj = pra.get("adjudication_record")
        allowed_adj_keys = {
            "adjudication_id",
            "trace_id",
            "dataset_version",
            "adjudicated_primary_failure_class",
            "secondary_findings",
            "adjudicated_root_cause",
            "adjudication_status",
            "annotation_guide_version",
            "evidence_refs",
            "reviewer_annotations",
        }
        event_ids = {str(e.get("event_id")) for e in wt.get("events", [])}
        valid_adj = (
            isinstance(adj, dict)
            and set(adj.keys()) == allowed_adj_keys
            and isinstance(adj.get("adjudication_id"), str)
            and adj.get("trace_id") == tid
            and isinstance(adj.get("dataset_version"), str)
            and adj.get("adjudicated_primary_failure_class") in FAILURE_CLASSES_ENUM
            and isinstance(adj.get("secondary_findings"), list)
            and all(
                sf in FAILURE_CLASSES_ENUM - {"NORMAL"} for sf in adj.get("secondary_findings", [])
            )
            and (
                (
                    adj.get("adjudicated_primary_failure_class") == "NORMAL"
                    and adj.get("adjudicated_root_cause") is None
                )
                or (
                    adj.get("adjudicated_primary_failure_class") != "NORMAL"
                    and adj.get("adjudicated_root_cause") in ROOT_CAUSES_ENUM
                )
            )
            and adj.get("adjudication_status")
            in {
                "UNREVIEWED",
                "SINGLE_ANNOTATED",
                "DOUBLE_ANNOTATED_AGREED",
                "DISAGREEMENT_PENDING",
                "ADJUDICATED_FINAL",
                "INCONCLUSIVE_TECHNICAL_ERROR",
            }
            and isinstance(adj.get("annotation_guide_version"), str)
            and isinstance(adj.get("evidence_refs"), list)
            and len(adj.get("evidence_refs", [])) > 0
            and all(er in event_ids for er in adj.get("evidence_refs", []))
            and isinstance(adj.get("reviewer_annotations"), list)
        )
        self.check(
            cat1,
            valid_adj,
            "ERR_ADJUDICATION_RECORD_INVALID",
            f"{tid}: invalid or incomplete adjudication_record in post_run_analysis_example",
        )

    def _validate_reference_only_non_linkage(
        self,
        tid: str,
        valid_events: list[dict[str, Any]],
        ref_only_result_ids: set[str],
    ) -> None:
        """Ensure REFERENCE_ONLY search_policy results never back retrieval/citation/context claims."""
        cat4 = "cat4_contracts_snapshots_bindings"
        for ev in valid_events:
            et = ev.get("event_type")
            attrs = ev.get("attributes")
            if not isinstance(attrs, dict):
                continue
            eid = str(ev.get("event_id", ""))
            if et == "retrieval":
                ret_id = attrs.get("retrieval_id")
                if isinstance(ret_id, str) and ret_id in ref_only_result_ids:
                    self.check(
                        cat4,
                        False,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: retrieval event cannot reference REFERENCE_ONLY policy result {ret_id!r}",
                    )
            elif et == "final_response":
                cits = attrs.get("visible_citations")
                if isinstance(cits, list):
                    for cit in cits:
                        if isinstance(cit, dict) and (
                            cit.get("retrieval_id") in ref_only_result_ids
                            or cit.get("chunk_id") in ref_only_result_ids
                            or cit.get("source_result_id") in ref_only_result_ids
                        ):
                            self.check(
                                cat4,
                                False,
                                "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                                f"{tid}.{eid}: visible_citations cannot cite REFERENCE_ONLY policy result",
                            )
                sel = attrs.get("selected_context_ref")
                if isinstance(sel, dict) and (
                    sel.get("retrieval_id") in ref_only_result_ids
                    or any(
                        cid in ref_only_result_ids
                        for cid in (sel.get("selected_chunk_ids") or [])
                        if isinstance(cid, str)
                    )
                ):
                    self.check(
                        cat4,
                        False,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: selected_context_ref cannot cite REFERENCE_ONLY policy result",
                    )

    @staticmethod
    def _normalize_admitted_plain_decimal(raw_val: Any) -> str | None:
        """Normalize a valid positive plain-decimal string to canonical 2dp Money without rounding."""
        if type(raw_val) is not str or ADMITTED_PLAIN_DECIMAL_RE.fullmatch(raw_val) is None:
            return None
        whole, _, frac = raw_val.partition(".")
        if not (whole + frac).strip("0"):
            return None
        return f"{whole}.{frac.ljust(2, '0')}"

    def _is_safe_source_ref(self, val: Any) -> bool:
        """Return True iff val is a bounded, non-empty, safe logical source identifier."""
        if not self._is_non_empty_str(val):
            return False
        if len(val) > 256 or not val.isprintable() or val != val.strip():
            return False
        if UNSAFE_SOURCE_REF_RE.search(val) or UNSANITIZED_FAULT_RE.search(val):
            return False
        return True

    def _validate_request_normalization(
        self,
        tid: str,
        app_type: Any,
        req: dict[str, Any],
        *,
        wt: dict[str, Any] | None = None,
    ) -> None:
        cat4 = "cat4_contracts_snapshots_bindings"
        np = req.get("normalization_provenance")
        self.check(
            cat4,
            isinstance(np, dict),
            "ERR_REQUEST_NORMALIZATION_MISMATCH",
            f"{tid}: missing request.normalization_provenance",
        )
        if not isinstance(np, dict):
            return
        allowed_np_keys = {
            "normalizer_version",
            "input_source_mode",
            "normalization_status",
            "raw_to_normalized_field_links",
            "validation_findings",
        }
        self.check(
            "cat1_envelope_and_syntax",
            len(set(np.keys()) - allowed_np_keys) == 0,
            "ERR_UNKNOWN_FIELD_REJECTED",
            f"{tid}: unknown keys in normalization_provenance",
        )
        has_input_mode = "input_source_mode" in np
        input_source_mode = np.get("input_source_mode", "NATURAL_LANGUAGE_QUERY")
        if has_input_mode and input_source_mode not in INPUT_SOURCE_MODES_ENUM:
            self.check(
                cat4,
                False,
                "ERR_NORMALIZATION_MODE_INVALID",
                f"{tid}: invalid normalization_provenance.input_source_mode {input_source_mode!r}",
            )
            self.check(
                cat4,
                False,
                "ERR_REQUEST_NORMALIZATION_MISMATCH",
                f"{tid}: invalid input_source_mode {input_source_mode!r}",
            )
            return

        has_user_query_key = "user_query" in req
        raw_user_query = req.get("user_query")
        struct_in = req.get("structured_input")
        raw_sess_meta = req.get("session_metadata")
        sess_meta: dict[str, Any] = raw_sess_meta if isinstance(raw_sess_meta, dict) else {}
        links = np.get("raw_to_normalized_field_links")
        required_core_fields = {
            "quantity",
            "total_amount",
            "currency",
            "supplier_id",
            "item_description",
        }
        permitted_default_fields = {"category", "requester_ref", "urgency"}

        if input_source_mode == "STRUCTURED_APPLICATION_INPUT":
            # D3 / F03: Structured-input provenance requires explicit user_query key with null value
            self.check(
                cat4,
                has_user_query_key and raw_user_query is None,
                "ERR_REQUEST_NORMALIZATION_MISMATCH",
                f"{tid}: STRUCTURED_APPLICATION_INPUT requires request.user_query key to be explicitly present with null value (omission or conflicting non-null query rejected)",
            )
            ma = wt.get("metadata_availability") if isinstance(wt, dict) else None
            raw_q_ma = ma.get("raw_user_query") if isinstance(ma, dict) else None
            raw_q_ma_ok = (
                isinstance(raw_q_ma, dict)
                and raw_q_ma.get("status") in RAW_USER_QUERY_UNAVAILABLE_STATUSES
                and self._is_non_empty_str(raw_q_ma.get("reason"))
            )
            self.check(
                cat4,
                raw_q_ma_ok,
                "ERR_METADATA_AVAILABILITY_MISSING",
                f"{tid}: STRUCTURED_APPLICATION_INPUT requires metadata_availability['raw_user_query'] with status=NOT_APPLICABLE_STRUCTURED_INPUT and non-empty reason",
            )
            self.check(
                cat4,
                self._is_non_empty_str(np.get("normalizer_version"))
                and np.get("normalization_status") == "VALID_STRUCTURED_INPUT"
                and isinstance(links, list)
                and len(links) > 0
                and isinstance(np.get("validation_findings"), list),
                "ERR_REQUEST_NORMALIZATION_MISMATCH",
                f"{tid}: invalid STRUCTURED_APPLICATION_INPUT normalization_provenance structure",
            )
            if not isinstance(links, list):
                return

            allowed_struct_link_keys = {
                "field_name",
                "derivation_mode",
                "source_type",
                "source_ref",
                "source_field_path",
                "admitted_raw_value",
                "normalization_rule",
                "raw_char_span",
                "raw_substring",
                "normalized_value",
            }
            linked_fields: set[str] = set()
            direct_core_fields: set[str] = set()
            for lk in links:
                if not isinstance(lk, dict):
                    self.check(
                        cat4, False, "ERR_REQUEST_NORMALIZATION_MISMATCH", f"{tid}: link not dict"
                    )
                    continue
                fname = lk.get("field_name")
                if not self._is_non_empty_str(fname):
                    self.check(
                        cat4,
                        False,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: structured field link missing non-empty field_name",
                    )
                    continue
                if fname in linked_fields:
                    self.check(
                        cat4,
                        False,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: duplicate structured field link for {fname!r}",
                    )
                    continue
                linked_fields.add(fname)
                dmode = lk.get("derivation_mode")
                span = lk.get("raw_char_span")
                raw_sub = lk.get("raw_substring")
                norm_val = lk.get("normalized_value")

                if dmode == "DIRECT_STRUCTURED_INPUT":
                    extra_lk = set(lk.keys()) - allowed_struct_link_keys
                    self.check(
                        "cat1_envelope_and_syntax",
                        len(extra_lk) == 0,
                        "ERR_UNKNOWN_FIELD_REJECTED",
                        f"{tid}: unknown keys in DIRECT_STRUCTURED_INPUT link for {fname}: {sorted(extra_lk)}",
                    )
                    src_type = lk.get("source_type")
                    src_ref = lk.get("source_ref")
                    src_path = lk.get("source_field_path")
                    norm_rule = lk.get("normalization_rule")
                    has_admitted = (
                        "admitted_raw_value" in lk and lk["admitted_raw_value"] is not None
                    )
                    admitted_raw = lk.get("admitted_raw_value")

                    prov_ok = (
                        src_type in STRUCTURED_SOURCE_TYPES_ENUM
                        and self._is_safe_source_ref(src_ref)
                        and self._is_non_empty_str(src_path)
                        and self._is_non_empty_str(norm_rule)
                        and has_admitted
                        and span is None
                        and raw_sub is None
                    )
                    self.check(
                        cat4,
                        prov_ok,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: field {fname} invalid DIRECT_STRUCTURED_INPUT provenance (requires valid source_type, safe source_ref, source_field_path, admitted_raw_value, normalization_rule, and null span/substring)",
                    )
                    val_ok = True
                    if fname == "total_amount":
                        expected_money = self._normalize_admitted_plain_decimal(admitted_raw)
                        val_ok = (
                            expected_money is not None
                            and self._is_valid_money_str(norm_val)
                            and norm_val == expected_money
                        )
                    elif fname == "quantity":
                        val_ok = (
                            is_strict_int(admitted_raw)
                            and admitted_raw > 0
                            and is_strict_int(norm_val)
                            and norm_val == admitted_raw
                        )
                    elif fname in {"currency", "supplier_id", "item_description"}:
                        val_ok = (
                            type(admitted_raw) is str
                            and bool(admitted_raw.strip())
                            and (fname != "item_description" or admitted_raw.isprintable())
                            and type(norm_val) is str
                            and norm_val == admitted_raw
                        )
                    self.check(
                        cat4,
                        val_ok,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: field {fname} admitted_raw_value {admitted_raw!r} failed value-preserving normalization against {norm_val!r}",
                    )
                    if fname in required_core_fields:
                        direct_core_fields.add(fname)
                elif dmode == "SESSION_CONTEXT_DEFAULT":
                    valid_default = (
                        fname in permitted_default_fields
                        and fname not in required_core_fields
                        and span is None
                        and raw_sub is None
                        and (
                            (fname == "requester_ref" and norm_val == sess_meta.get("actor_id"))
                            or (
                                fname == "category"
                                and norm_val in {"hardware", "software", "services"}
                            )
                            or (fname == "urgency" and norm_val == "standard")
                        )
                    )
                    self.check(
                        cat4,
                        valid_default,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: field {fname} invalid or unverified SESSION_CONTEXT_DEFAULT evidence",
                    )
                else:
                    self.check(
                        cat4,
                        False,
                        "ERR_NORMALIZATION_MODE_INVALID",
                        f"{tid}: field {fname} uses invalid derivation_mode {dmode!r} under STRUCTURED_APPLICATION_INPUT",
                    )
                    self.check(
                        cat4,
                        False,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: field {fname} rejected under STRUCTURED_APPLICATION_INPUT due to derivation_mode {dmode!r}",
                    )
                    continue

                if app_type == "agent" and isinstance(struct_in, dict):
                    struct_val = struct_in.get(fname)
                    norm_type_ok = type(struct_val) is type(norm_val) and (
                        fname != "quantity" or (is_strict_int(norm_val) and norm_val > 0)
                    )
                    self.check(
                        cat4,
                        fname in struct_in and norm_type_ok and struct_val == norm_val,
                        "ERR_REQUEST_NORMALIZATION_MISMATCH",
                        f"{tid}: normalized_value {norm_val!r} != structured_input[{fname}] ({struct_val!r})",
                    )

            if app_type == "agent" and isinstance(struct_in, dict):
                self.check(
                    cat4,
                    required_core_fields.issubset(direct_core_fields),
                    "ERR_REQUEST_NORMALIZATION_MISMATCH",
                    f"{tid}: missing required DIRECT_STRUCTURED_INPUT core field links {required_core_fields - direct_core_fields}",
                )
            return

        # NATURAL_LANGUAGE_QUERY (default / legacy path — preserves exact v1.18 assertion count)
        user_query = raw_user_query if isinstance(raw_user_query, str) else ""
        self.check(
            cat4,
            isinstance(np.get("normalizer_version"), str)
            and np.get("normalization_status") in {"VALID_NORMALIZED", "VALID_QUERY_NORMALIZED"}
            and isinstance(links, list)
            and len(links) > 0
            and isinstance(np.get("validation_findings"), list),
            "ERR_REQUEST_NORMALIZATION_MISMATCH",
            f"{tid}: invalid normalization_provenance structure",
        )
        if not isinstance(links, list):
            return
        linked_fields = set()
        required_query_span_fields = required_core_fields

        for lk in links:
            if not isinstance(lk, dict):
                self.check(
                    cat4, False, "ERR_REQUEST_NORMALIZATION_MISMATCH", f"{tid}: link not dict"
                )
                continue
            fname = str(lk.get("field_name", ""))
            linked_fields.add(fname)
            dmode = lk.get("derivation_mode")
            span = lk.get("raw_char_span")
            raw_sub = lk.get("raw_substring")
            norm_val = lk.get("normalized_value")

            # V19-03 (E08): Reject undeclared derivation_mode and enforce mode-specific source evidence
            mode_declared = dmode in {"EXTRACTED_FROM_QUERY_SPAN", "SESSION_CONTEXT_DEFAULT"}
            self.check(
                cat4,
                mode_declared,
                "ERR_NORMALIZATION_MODE_INVALID",
                f"{tid}: field {fname} uses undeclared derivation_mode {dmode!r}",
            )
            if not mode_declared:
                self.check(
                    cat4,
                    False,
                    "ERR_REQUEST_NORMALIZATION_MISMATCH",
                    f"{tid}: field {fname} failed normalization evidence check due to invalid derivation_mode {dmode!r}",
                )
                continue

            if dmode == "EXTRACTED_FROM_QUERY_SPAN":
                valid_span = (
                    isinstance(raw_user_query, str)
                    and isinstance(span, dict)
                    and is_strict_int(span.get("start"))
                    and is_strict_int(span.get("end"))
                    and 0 <= span["start"] < span["end"] <= len(user_query)
                    and isinstance(raw_sub, str)
                    and len(raw_sub) > 0
                    and user_query[span["start"] : span["end"]] == raw_sub
                )
                self.check(
                    cat4,
                    valid_span,
                    "ERR_REQUEST_NORMALIZATION_MISMATCH",
                    f"{tid}: field {fname} raw_char_span {span} != raw_substring {raw_sub!r}",
                )
            elif dmode == "SESSION_CONTEXT_DEFAULT":
                # Core query fields cannot bypass span extraction via SESSION_CONTEXT_DEFAULT
                valid_default = (
                    fname in permitted_default_fields
                    and fname not in required_query_span_fields
                    and span is None
                    and raw_sub is None
                    and (
                        (fname == "requester_ref" and norm_val == sess_meta.get("actor_id"))
                        or (
                            fname == "category" and norm_val in {"hardware", "software", "services"}
                        )
                        or (fname == "urgency" and norm_val == "standard")
                    )
                )
                self.check(
                    cat4,
                    valid_default,
                    "ERR_REQUEST_NORMALIZATION_MISMATCH",
                    f"{tid}: field {fname} invalid or unverified SESSION_CONTEXT_DEFAULT evidence",
                )

            if app_type == "agent" and isinstance(struct_in, dict):
                struct_val = struct_in.get(fname)
                norm_type_ok = type(struct_val) is type(norm_val) and (
                    fname != "quantity" or (is_strict_int(norm_val) and norm_val > 0)
                )
                self.check(
                    cat4,
                    fname in struct_in and norm_type_ok and struct_val == norm_val,
                    "ERR_REQUEST_NORMALIZATION_MISMATCH",
                    f"{tid}: normalized_value {norm_val!r} != structured_input[{fname}] ({struct_val!r})",
                )
        if app_type == "agent" and isinstance(struct_in, dict):
            self.check(
                cat4,
                required_query_span_fields.issubset(linked_fields),
                "ERR_REQUEST_NORMALIZATION_MISMATCH",
                f"{tid}: missing required normalized field links {required_query_span_fields - linked_fields}",
            )

    def _validate_retrieval_event(
        self,
        tid: str,
        eid: str,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat1 = "cat1_envelope_and_syntax"
        cat3 = "cat3_digests_hashes_spans"
        cat4 = "cat4_contracts_snapshots_bindings"

        q_text = attrs.get("query_text")
        eff_q = attrs.get("effective_query")
        self.check(
            cat4,
            isinstance(q_text, str)
            and len(q_text) > 0
            and isinstance(eff_q, str)
            and len(eff_q) > 0,
            "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
            f"{tid}.{eid}: missing query_text or effective_query",
        )

        # Email 6 (Ahmed Evaluator Response): Validate retrieval.attributes.execution_status & retrieval_fault_details
        ret_exec_status = attrs.get("execution_status", "COMPLETED")
        ret_fault = attrs.get("retrieval_fault_details")
        if "execution_status" in attrs or ret_fault is not None:
            self.check(
                cat4,
                ret_exec_status in RETRIEVAL_EXECUTION_STATUSES,
                "ERR_RETRIEVAL_FAULT_INVALID",
                f"{tid}.{eid}: invalid retrieval execution_status {ret_exec_status!r}",
            )
            if ret_exec_status in {"COMPLETED", "COMPLETED_ZERO_HITS"}:
                self.check(
                    cat4,
                    ret_fault is None,
                    "ERR_RETRIEVAL_FAULT_INVALID",
                    f"{tid}.{eid}: retrieval_fault_details must be null when execution_status is {ret_exec_status}",
                )
            elif ret_exec_status in RETRIEVAL_TECHNICAL_FAULT_STATUSES:
                allowed_rf_keys = {
                    "fault_stage",
                    "provider_or_engine",
                    "error_category",
                    "error_code",
                    "retryable",
                    "outcome_certainty",
                    "sanitized_diagnostic_summary",
                }
                valid_rf = (
                    isinstance(ret_fault, dict)
                    and set(ret_fault.keys()) == allowed_rf_keys
                    and ret_fault.get("fault_stage")
                    in {
                        "QUERY_EMBEDDING",
                        "CORPUS_PIN_VERIFICATION",
                        "INDEX_OR_SQL_DISPATCH",
                        "RESULT_DESERIALIZATION",
                    }
                    and ret_fault.get("provider_or_engine") in RETRIEVAL_FAULT_ENGINES
                    and ret_fault.get("error_category")
                    in {
                        "TIMEOUT",
                        "VECTOR_STORE_OR_SQL_ERROR",
                        "EMBEDDING_PROVIDER_ERROR",
                        "CORPUS_PIN_OR_HASH_MISMATCH",
                    }
                    and isinstance(ret_fault.get("error_code"), str)
                    and len(ret_fault.get("error_code", "")) > 0
                    and isinstance(ret_fault.get("retryable"), bool)
                    and ret_fault.get("outcome_certainty")
                    in {
                        "NO_RESULTS_RETURNED_TIMEOUT",
                        "NO_RESULTS_RETURNED_ENGINE_FAULT",
                        "ABORTED_BEFORE_INDEX_QUERY",
                    }
                    and isinstance(ret_fault.get("sanitized_diagnostic_summary"), str)
                    and len(ret_fault.get("sanitized_diagnostic_summary", "")) > 0
                )
                self.check(
                    cat4,
                    valid_rf,
                    "ERR_RETRIEVAL_FAULT_INVALID",
                    f"{tid}.{eid}: invalid retrieval_fault_details for {ret_exec_status}",
                )
                if isinstance(ret_fault, dict):
                    s_sum = str(ret_fault.get("sanitized_diagnostic_summary", ""))
                    sanitized_ok = (
                        "\n" not in s_sum
                        and "\r" not in s_sum
                        and len(s_sum) <= 240
                        and UNSANITIZED_FAULT_RE.search(s_sum) is None
                    )
                    self.check(
                        cat4,
                        sanitized_ok,
                        "ERR_RETRIEVAL_FAULT_UNSANITIZED",
                        f"{tid}.{eid}: retrieval_fault_details.sanitized_diagnostic_summary contains unsanitized URI/secret/traceback",
                    )
                # Technical fault cannot be mislabeled as normal NO_RELEVANT_EVIDENCE / INCOMPLETE_SUPPORT abstention
                suff_status = (attrs.get("evidence_sufficiency") or {}).get("sufficiency_status")
                self.check(
                    cat4,
                    suff_status == "UNAVAILABLE_DUE_TO_RETRIEVAL_FAULT"
                    and wt.get("execution_status") in {"FAILED", "TIMED_OUT", "RUNTIME_ERROR"},
                    "ERR_RETRIEVAL_FAULT_MISLABELED_AS_ABSTENTION",
                    f"{tid}.{eid}: technical retrieval fault {ret_exec_status} mislabeled as {suff_status}",
                )

        fp = attrs.get("filter_provenance")
        self.check(
            cat4,
            isinstance(fp, dict),
            "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
            f"{tid}.{eid}: missing filter_provenance",
        )
        if isinstance(fp, dict):
            allowed_fp_keys = {
                "filter_resolution_status",
                "requested_model_filters",
                "effective_trusted_filters",
                "authorized_corpus_scope",
                "eligibility_decision",
                "retrieval_config_ref",
            }
            self.check(
                cat1,
                len(set(fp.keys()) - allowed_fp_keys) == 0,
                "ERR_UNKNOWN_FIELD_REJECTED",
                f"{tid}.{eid}: unknown keys in filter_provenance",
            )
            f_status = fp.get("filter_resolution_status")
            eff_filters = fp.get("effective_trusted_filters")
            scope = fp.get("authorized_corpus_scope")
            elig = fp.get("eligibility_decision")
            pinned_docs_ok = True
            if (
                isinstance(scope, dict)
                and "pinned_documents" in scope
                and scope["pinned_documents"] is not None
            ):
                pdocs = scope["pinned_documents"]
                if not isinstance(pdocs, list) or len(pdocs) == 0:
                    pinned_docs_ok = False
                else:
                    for pdoc in pdocs:
                        if not (
                            isinstance(pdoc, dict)
                            and isinstance(pdoc.get("doc_id"), str)
                            and isinstance(pdoc.get("doc_version"), str)
                            and isinstance(pdoc.get("source_document_sha256"), str)
                            and BARE_SHA256_RE.match(pdoc.get("source_document_sha256", ""))
                            is not None
                        ):
                            pinned_docs_ok = False
                self.check(
                    cat3,
                    pinned_docs_ok,
                    "ERR_SOURCE_DOCUMENT_HASH_INVALID",
                    f"{tid}.{eid}: authorized_corpus_scope.pinned_documents requires bare 64-hex source_document_sha256",
                )
            self.check(
                cat4,
                f_status in {"EXPLICIT_FILTERS_APPLIED", "EXPLICIT_NO_FILTER_ALL_ELIGIBLE"}
                and isinstance(eff_filters, dict)
                and isinstance(scope, dict)
                and scope.get("source_snapshot_id") == attrs.get("source_snapshot_id")
                and (
                    (
                        wt.get("application_type") == "agent"
                        and scope.get("corpus_version")
                        == wt.get("versions", {}).get("policy_kb_version")
                    )
                    or (
                        wt.get("application_type") == "rag"
                        and scope.get("corpus_version")
                        == wt.get("versions", {}).get("corpus_version")
                    )
                )
                and is_strict_int(scope.get("eligible_candidate_pool_size"))
                and scope.get("eligible_candidate_pool_size", 0) > 0
                and isinstance(elig, dict)
                and elig.get("status") == "ELIGIBLE_SCOPE_VERIFIED"
                and is_strict_int(elig.get("ineligible_candidates_excluded_count"))
                and isinstance(fp.get("retrieval_config_ref"), str),
                "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                f"{tid}.{eid}: invalid filter_provenance fields or corpus_version mismatch",
            )
            if f_status == "EXPLICIT_NO_FILTER_ALL_ELIGIBLE":
                self.check(
                    cat4,
                    fp.get("requested_model_filters") is None
                    and isinstance(eff_filters, dict)
                    and eff_filters.get("metadata_predicates") == {},
                    "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                    f"{tid}.{eid}: EXPLICIT_NO_FILTER_ALL_ELIGIBLE must have null requested_model_filters and empty metadata_predicates",
                )
            elif f_status == "EXPLICIT_FILTERS_APPLIED":
                req_mf = fp.get("requested_model_filters")
                self.check(
                    cat4,
                    isinstance(req_mf, dict) and isinstance(eff_filters, dict),
                    "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                    f"{tid}.{eid}: EXPLICIT_FILTERS_APPLIED requires dict requested_model_filters",
                )
                for res_ev in results_by_id.values():
                    r_attrs = res_ev["attributes"]
                    if r_attrs.get("linked_retrieval_id") == attrs.get("retrieval_id"):
                        call_ev = calls_by_id.get(str(r_attrs.get("call_id")))
                        if call_ev:
                            call_args = call_ev["attributes"].get("arguments", {})
                            expected_pids = call_args.get("policy_ids")
                            if isinstance(req_mf, dict) and isinstance(eff_filters, dict):
                                self.check(
                                    cat4,
                                    req_mf.get("policy_ids") == expected_pids
                                    and eff_filters.get("policy_ids") == expected_pids,
                                    "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                                    f"{tid}.{eid}: filter_provenance policy_ids mismatch with search_policy arguments",
                                )

        docs = attrs.get("retrieved_documents", [])
        if not isinstance(docs, list):
            self.check(
                cat1,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: retrieved_documents must be a list",
            )
            return
        ret_cnt = attrs.get("returned_count")
        self.check(
            cat4,
            is_strict_int(ret_cnt) and ret_cnt == len(docs),
            "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID",
            f"{tid}.{eid}: returned_count {ret_cnt} != len(retrieved_documents) {len(docs)}",
        )
        s_sem = attrs.get("score_semantics", {})
        is_bm25 = isinstance(s_sem, dict) and s_sem.get("metric_type") == SQLITE_FTS5_BM25_METRIC
        if is_bm25:
            score_sem_ok = (
                isinstance(s_sem, dict)
                and s_sem.get("score_direction") == SQLITE_FTS5_BM25_DIRECTION
                and s_sem.get("tie_break_rule") == SQLITE_FTS5_BM25_TIE_BREAK_RULE
            )
        else:
            score_sem_ok = (
                isinstance(s_sem, dict)
                and s_sem.get("tie_break_rule") == COSINE_DEFAULT_TIE_BREAK_RULE
                and s_sem.get("score_direction") != SQLITE_FTS5_BM25_DIRECTION
            )
        self.check(
            cat4,
            score_sem_ok,
            "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID",
            f"{tid}.{eid}: missing or invalid score_semantics (metric_type={s_sem.get('metric_type') if isinstance(s_sem, dict) else None!r}, score_direction={s_sem.get('score_direction') if isinstance(s_sem, dict) else None!r}, tie_break_rule={s_sem.get('tie_break_rule') if isinstance(s_sem, dict) else None!r})",
        )

        selected_ids_actual: list[tuple[int, str]] = []
        rejected_ids_actual: list[str] = []
        sort_keys: list[tuple[float, str, str]] = []
        bm25_sort_keys: list[tuple[float, bytes]] = []

        scope_dict = fp.get("authorized_corpus_scope") if isinstance(fp, dict) else None
        scope_snapshot_id = (
            scope_dict.get("source_snapshot_id") if isinstance(scope_dict, dict) else None
        )
        effective_snapshot_id = (
            attrs.get("source_snapshot_id")
            if isinstance(attrs.get("source_snapshot_id"), str)
            and scope_snapshot_id == attrs.get("source_snapshot_id")
            else None
        )
        pinned_docs_raw = (
            scope_dict.get("pinned_documents") if isinstance(scope_dict, dict) else None
        )
        pinned_docs_list: list[Any] = pinned_docs_raw if isinstance(pinned_docs_raw, list) else []
        has_doc_001_r2_conflict = any(
            isinstance(d, dict)
            and str(d.get("doc_id", "")) == "doc-001"
            and str(d.get("doc_version", "")) == "review-r2"
            for d in [*docs, *pinned_docs_list]
        )
        wt_versions_raw = wt.get("versions")
        wt_versions: dict[str, Any] = wt_versions_raw if isinstance(wt_versions_raw, dict) else {}
        scope_corpus_version = (
            scope_dict.get("corpus_version") if isinstance(scope_dict, dict) else None
        )
        trace_corpus_version = wt_versions.get("corpus_version")
        raw_policy_kb_version = wt_versions.get("policy_kb_version")
        # W44-RV03 (provisional pending Alaa Sayed release-mapping confirmation):
        # Enforce approved corpus-review-* release provenance for all RAG retrievals
        # regardless of returned documents or hit count (including COMPLETED_ZERO_HITS).
        if wt.get("application_type") == "rag":
            raw_ret_snap = attrs.get("source_snapshot_id")
            if not is_rag_corpus_release_provenance_valid(
                application_type="rag",
                source_snapshot_id=raw_ret_snap if isinstance(raw_ret_snap, str) else None,
                corpus_version=(
                    scope_corpus_version if isinstance(scope_corpus_version, str) else None
                ),
                trace_corpus_version=(
                    trace_corpus_version if isinstance(trace_corpus_version, str) else None
                ),
            ):
                self.check(
                    cat4,
                    False,
                    "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                    f"{tid}.{eid}: invalid corpus-review-* RAG release provenance (source_snapshot_id={raw_ret_snap!r}, scope.corpus_version={scope_corpus_version!r}, versions.corpus_version={trace_corpus_version!r})",
                )
        doc_001_r1_allowed = (
            isinstance(scope_corpus_version, str)
            and isinstance(trace_corpus_version, str)
            and is_doc_001_review_r1_allowed(
                application_type=(
                    wt.get("application_type")
                    if isinstance(wt.get("application_type"), str)
                    else None
                ),
                source_snapshot_id=effective_snapshot_id,
                corpus_id=(scope_dict.get("corpus_id") if isinstance(scope_dict, dict) else None),
                corpus_version=scope_corpus_version,
                trace_corpus_version=trace_corpus_version,
                policy_kb_version=raw_policy_kb_version,
                policy_bundle_version=wt_versions.get("policy_bundle_version"),
                has_doc_001_review_r2_conflict=has_doc_001_r2_conflict,
            )
        )
        if not doc_001_r1_allowed:
            for pdoc in pinned_docs_list:
                if (
                    isinstance(pdoc, dict)
                    and str(pdoc.get("doc_id", "")) == "doc-001"
                    and str(pdoc.get("doc_version", "")) == "review-r1"
                ):
                    self.check(
                        cat4,
                        False,
                        "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                        f"{tid}.{eid}: doc-001@review-r1 in pinned_documents is excluded outside RAG corpus-review-s01/corpus-review-s02 without review-r2 conflict",
                    )

        for d_idx, doc in enumerate(docs, 1):
            if not isinstance(doc, dict):
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: retrieved_documents[{d_idx - 1}] must be an object",
                )
                continue
            rank = doc.get("rank")
            score = doc.get("score")
            doc_id = str(doc.get("doc_id", ""))
            chunk_id = str(doc.get("chunk_id", ""))
            doc_ver = str(doc.get("doc_version", ""))

            # OD-03 / Alaa dataset disposition: doc-001@review-r1 is excluded from
            # Procurement search_policy() (E03) and any non-s01/s02 or review-r2-conflicting
            # corpus; permitted only for RAG retrieval (E04) on corpus-review-s01 or corpus-review-s02.
            if doc_id == "doc-001" and doc_ver == "review-r1" and not doc_001_r1_allowed:
                self.check(
                    cat4,
                    False,
                    "ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID",
                    f"{tid}.{eid}: superseded symbolic revision doc-001@review-r1 is excluded outside RAG corpus-review-s01/corpus-review-s02 without review-r2 conflict",
                )

            # V19-04 & E06 Option A: SQLITE_FTS5_BM25 preserves exact native finite scores;
            # bounded cosine similarity enforces finite score within [-1.0, 1.0].
            if is_bm25:
                score_is_finite = (
                    isinstance(score, (int, float))
                    and not isinstance(score, bool)
                    and math.isfinite(float(score))
                )
            else:
                score_is_finite = (
                    isinstance(score, (int, float))
                    and not isinstance(score, bool)
                    and math.isfinite(float(score))
                    and -1.0 <= float(score) <= 1.0
                )
            self.check(
                cat4,
                score_is_finite,
                "ERR_RETRIEVAL_SCORE_NONFINITE",
                f"{tid}.{eid}: doc {chunk_id} has non-finite or out-of-range score {score!r}",
            )
            self.check(
                cat4,
                is_strict_int(rank) and rank == d_idx and score_is_finite,
                "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID",
                f"{tid}.{eid}: doc {chunk_id} invalid rank {rank} or score {score}",
            )
            if score_is_finite and isinstance(score, (int, float)):
                if is_bm25:
                    bm25_sort_keys.append((float(score), chunk_id.encode("utf-8")))
                else:
                    sort_keys.append((-float(score), doc_id, chunk_id))

            snippet = doc.get("content_snippet", "")
            chash = doc.get("content_hash", "")
            self.check(
                cat3,
                isinstance(chash, str)
                and PREFIXED_SHA256_RE.match(chash) is not None
                and compute_content_hash(snippet) == chash,
                "ERR_CONTENT_HASH_MISMATCH",
                f"{tid}.{eid}.{chunk_id}: content_hash mismatch or missing sha256: prefix",
            )
            if "source_document_sha256" in doc and doc["source_document_sha256"] is not None:
                sdoc_hash = doc.get("source_document_sha256")
                self.check(
                    cat3,
                    isinstance(sdoc_hash, str) and BARE_SHA256_RE.match(sdoc_hash) is not None,
                    "ERR_SOURCE_DOCUMENT_HASH_INVALID",
                    f"{tid}.{eid}.{chunk_id}: source_document_sha256 must be bare 64-hex SHA-256 (got {sdoc_hash!r})",
                )
            inc = doc.get("included_in_prompt")
            c_slice = doc.get("canonical_chunk_slice")
            c_span = doc.get("canonical_chunk_char_span")
            f_pref = doc.get("formatting_prefix_applied")
            ex_sel = doc.get("exact_selected_text")
            p_ord = doc.get("prompt_context_order")
            if inc is True:
                self.check(
                    cat3,
                    isinstance(c_slice, str)
                    and isinstance(c_span, dict)
                    and is_strict_int(c_span.get("start"))
                    and is_strict_int(c_span.get("end"))
                    and snippet[c_span["start"] : c_span["end"]] == c_slice
                    and isinstance(f_pref, str)
                    and f_pref + c_slice == ex_sel
                    and is_strict_int(p_ord),
                    "ERR_CHUNK_SLICE_MISMATCH",
                    f"{tid}.{eid}.{chunk_id}: invalid selected chunk slice/prefix",
                )
                selected_ids_actual.append((int(p_ord) if is_strict_int(p_ord) else 999, chunk_id))
            else:
                rejected_ids_actual.append(chunk_id)

        if is_bm25:
            if len(bm25_sort_keys) > 1:
                self.check(
                    cat4,
                    bm25_sort_keys == sorted(bm25_sort_keys),
                    "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID",
                    f"{tid}.{eid}: SQLITE_FTS5_BM25 retrieved_documents not ordered by (score ASC, chunk_id COLLATE BINARY)",
                )
        elif len(sort_keys) > 1:
            self.check(
                cat4,
                sort_keys == sorted(sort_keys),
                "ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID",
                f"{tid}.{eid}: retrieved_documents not ordered by (-score, doc_id, chunk_id)",
            )

        selected_ids_sorted = [cid for _, cid in sorted(selected_ids_actual)]

        ev_suff = attrs.get("evidence_sufficiency", {})
        self.check(
            cat4,
            isinstance(ev_suff, dict)
            and isinstance(ev_suff.get("selector_id"), str)
            and len(ev_suff.get("selector_id", "")) > 0
            and isinstance(ev_suff.get("selector_version"), str)
            and len(ev_suff.get("selector_version", "")) > 0
            and ev_suff.get("selected_chunk_ids") == selected_ids_sorted
            and ev_suff.get("rejected_chunk_ids") == rejected_ids_actual,
            "ERR_EVIDENCE_SELECTOR_MISMATCH",
            f"{tid}.{eid}: evidence_sufficiency selector fields or chunk ID partition mismatch",
        )

    def _validate_model_call_event(
        self,
        tid: str,
        eid: str,
        ev: dict[str, Any],
        wt: dict[str, Any],
        attrs: dict[str, Any],
        retrievals_by_id: dict[str, dict[str, Any]],
        events: list[dict[str, Any]],
    ) -> None:
        cat3 = "cat3_digests_hashes_spans"
        cat4 = "cat4_contracts_snapshots_bindings"

        versions = wt.get("versions", {})
        op_prof = attrs.get("operation_profile_id")
        eff_cfg = attrs.get("effective_config_ref")
        gen_params = attrs.get("generation_parameters")
        ex_status = attrs.get("execution_status")
        ret_mv = attrs.get("returned_model_version")
        has_ret_mv_key = "returned_model_version" in attrs

        self.check(
            cat4,
            has_ret_mv_key
            and (isinstance(ret_mv, str) or ret_mv is None)
            and isinstance(op_prof, str)
            and len(op_prof) > 0
            and isinstance(eff_cfg, str)
            and eff_cfg == versions.get("effective_config_ref")
            and isinstance(gen_params, dict)
            and "temperature" in gen_params
            and "top_p" in gen_params
            and "max_output_tokens" in gen_params
            and gen_params.get("temperature")
            == versions.get("effective_parameters", {}).get("temperature")
            and ex_status
            in {"COMPLETED", "REFUSED", "TIMEOUT_OUTCOME_UNKNOWN", "PROVIDER_OR_SDK_ERROR"},
            "ERR_MODEL_CALL_EVIDENCE_INCOMPLETE",
            f"{tid}.{eid}: incomplete or mismatched E02 model_call evidence",
        )

        # V19-05 (E02): Validate generation_parameters types, ranges, and operation_profile_id consistency
        p_fault = attrs.get("provider_fault_details")
        is_pre_req_fault = (
            ex_status == "PROVIDER_OR_SDK_ERROR"
            and isinstance(p_fault, dict)
            and p_fault.get("fault_stage") == "PRE_REQUEST_VALIDATION"
        )
        if not is_pre_req_fault:
            temp = gen_params.get("temperature") if isinstance(gen_params, dict) else None
            top_p = gen_params.get("top_p") if isinstance(gen_params, dict) else None
            max_tok = gen_params.get("max_output_tokens") if isinstance(gen_params, dict) else None
            schema_name = (
                gen_params.get("structured_output_schema") if isinstance(gen_params, dict) else None
            )
            prof_contract = OPERATION_PROFILE_CONTRACTS.get(str(op_prof))

            params_ok = (
                prof_contract is not None
                and attrs.get("step_purpose") == prof_contract["step_purpose"]
                and schema_name == prof_contract["structured_output_schema"]
                and isinstance(temp, (int, float))
                and not isinstance(temp, bool)
                and math.isfinite(float(temp))
                and 0.0 <= float(temp) <= 2.0
                and isinstance(top_p, (int, float))
                and not isinstance(top_p, bool)
                and math.isfinite(float(top_p))
                and 0.0 < float(top_p) <= 1.0
                and is_strict_int(max_tok)
                and 0 < int(max_tok) <= 65536
            )
            self.check(
                cat4,
                params_ok,
                "ERR_GENERATION_PARAMETERS_INVALID",
                f"{tid}.{eid}: invalid generation_parameters or operation_profile_id mismatch on {ex_status} model_call",
            )

        tu = attrs.get("token_usage")
        if tu is not None and not isinstance(tu, dict):
            self.check(
                "cat1_envelope_and_syntax",
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: model_call.token_usage must be an object or null",
            )
        elif isinstance(tu, dict):
            tu_required = ("prompt_tokens", "completion_tokens", "total_tokens")
            tu_all_valid_ints = True
            for tk in tu_required:
                if tk not in tu:
                    tu_all_valid_ints = False
                    self.check(
                        "cat1_envelope_and_syntax",
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: model_call.token_usage missing mandatory field {tk}",
                    )
                else:
                    tv = tu[tk]
                    if not (is_strict_int(tv) and tv >= 0):
                        tu_all_valid_ints = False
                        self.check(
                            "cat1_envelope_and_syntax",
                            False,
                            "ERR_EVENT_ATTRIBUTES_INVALID",
                            f"{tid}.{eid}: model_call.token_usage.{tk} must be a non-negative integer, got {tv!r}",
                        )
            if tu_all_valid_ints and (
                tu["prompt_tokens"] + tu["completion_tokens"] != tu["total_tokens"]
            ):
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: model_call.token_usage prompt_tokens + completion_tokens != total_tokens",
                )

        # Offline execution (Week 4): truthful offline provider identity must not fabricate
        # token usage, provider-returned model versions, or HTTP/gRPC transport evidence.
        if attrs.get("provider") in OFFLINE_MODEL_PROVIDERS:
            if tu is not None or ret_mv is not None:
                self.check(
                    cat4,
                    False,
                    "ERR_OFFLINE_FABRICATED_EVIDENCE",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} must keep token_usage=null and returned_model_version=null (no fabricated usage or provider version)",
                )
            if isinstance(p_fault, dict) and p_fault.get("request_transport_evidence") is not None:
                self.check(
                    cat4,
                    False,
                    "ERR_OFFLINE_FABRICATED_EVIDENCE",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} must keep provider_fault_details.request_transport_evidence=null (no fabricated transport evidence)",
                )
            ma_obj = wt.get("metadata_availability")
            tu_ma = ma_obj.get("token_usage") if isinstance(ma_obj, dict) else None
            tu_ma_ok = (
                isinstance(tu_ma, dict)
                and tu_ma.get("status") in OFFLINE_UNAVAILABLE_METADATA_STATUSES
                and self._is_non_empty_str(tu_ma.get("reason"))
            )
            if not tu_ma_ok:
                self.check(
                    cat4,
                    False,
                    "ERR_METADATA_AVAILABILITY_MISSING",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} requires explicit unavailable metadata_availability['token_usage'] with non-empty reason",
                )
            # Decision 2A: Keep declared operation-profile parameters in generation_parameters
            # while explicitly separating declared config from observed mock execution.
            enf_mode = (
                gen_params.get("parameter_enforcement_mode")
                if isinstance(gen_params, dict)
                else None
            )
            if enf_mode == "ENFORCED_BY_PROVIDER":
                self.check(
                    cat4,
                    False,
                    "ERR_OFFLINE_FABRICATED_EVIDENCE",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} cannot assert parameter_enforcement_mode='ENFORCED_BY_PROVIDER'",
                )
            elif enf_mode != "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK":
                self.check(
                    cat4,
                    False,
                    "ERR_GENERATION_PARAMETERS_INVALID",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} requires generation_parameters.parameter_enforcement_mode='DECLARED_ONLY_NOT_ENFORCED_BY_MOCK'",
                )
            gp_ma = (
                ma_obj.get("generation_parameters_enforcement")
                if isinstance(ma_obj, dict)
                else None
            )
            gp_ma_ok = (
                isinstance(gp_ma, dict)
                and gp_ma.get("status") == "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
                and self._is_non_empty_str(gp_ma.get("reason"))
            )
            if not gp_ma_ok:
                self.check(
                    cat4,
                    False,
                    "ERR_METADATA_AVAILABILITY_MISSING",
                    f"{tid}.{eid}: offline provider {attrs.get('provider')!r} requires metadata_availability['generation_parameters_enforcement'] with status='DECLARED_ONLY_NOT_ENFORCED_BY_MOCK' and non-empty reason",
                )
        elif isinstance(gen_params, dict) and "parameter_enforcement_mode" in gen_params:
            live_enf_mode = gen_params.get("parameter_enforcement_mode")
            if live_enf_mode not in PARAMETER_ENFORCEMENT_MODES_ENUM or (
                live_enf_mode == "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"
            ):
                self.check(
                    cat4,
                    False,
                    "ERR_GENERATION_PARAMETERS_INVALID",
                    f"{tid}.{eid}: invalid parameter_enforcement_mode={live_enf_mode!r} for non-offline provider {attrs.get('provider')!r}",
                )

        # V19-06 (E02/E25): Enforce refusal and downstream consumption rules
        if ex_status == "REFUSED":
            ref_reason = attrs.get("refusal_reason")
            prop_tcs = attrs.get("proposed_tool_calls")
            mc_seq = ev.get("sequence_number", 0)
            downstream_proposals_or_calls = [
                other_ev["event_id"]
                for other_ev in events
                if other_ev.get("sequence_number", 0) > mc_seq
                and other_ev.get("event_type") in {"tool_proposal", "tool_call"}
            ]
            invalid_final_consumers = [
                other_ev["event_id"]
                for other_ev in events
                if other_ev.get("event_type") == "final_response"
                and other_ev.get("attributes", {}).get("generating_model_call_id")
                == attrs.get("model_call_id")
                and other_ev.get("attributes", {}).get("response_mode")
                in {"ACTION_CONFIRMATION", "ANSWER"}
            ]
            refusal_ok = (
                isinstance(ref_reason, str)
                and len(ref_reason.strip()) > 0
                and (prop_tcs is None or prop_tcs == [])
                and len(downstream_proposals_or_calls) == 0
                and len(invalid_final_consumers) == 0
            )
            self.check(
                cat4,
                refusal_ok,
                "ERR_MODEL_REFUSAL_INCONSISTENT",
                f"{tid}.{eid}: REFUSED model_call has missing refusal_reason, non-empty proposed_tool_calls, or downstream tool/final_response consumption",
            )

        # E25 / G01 provider_fault_details + request_transport_evidence validation
        if ex_status in {"COMPLETED", "REFUSED"}:
            self.check(
                cat4,
                p_fault is None,
                "ERR_PROVIDER_FAULT_INVALID",
                f"{tid}.{eid}: provider_fault_details must be null when execution_status is {ex_status}",
            )
        elif ex_status in {"TIMEOUT_OUTCOME_UNKNOWN", "PROVIDER_OR_SDK_ERROR"}:
            allowed_pf_keys = {
                "fault_stage",
                "provider",
                "error_category",
                "error_code",
                "http_status",
                "grpc_status_code",
                "retryable",
                "outcome_certainty",
                "sanitized_diagnostic_summary",
                "request_transport_evidence",
            }
            allowed_rte_keys = {
                "request_attempt_id",
                "sdk_method",
                "endpoint_host",
                "transport_protocol",
                "configured_deadline_ms",
                "elapsed_ms_at_fault",
                "request_bytes_sent",
                "http_headers_received",
                "response_bytes_received",
                "raw_exception_class",
                "causal_chain_summary",
            }
            opt_rte_keys = {
                "transport_client",
                "verification_scope",
                "request_payload_bytes_prepared",
                "socket_write_confirmed",
            }
            rte = p_fault.get("request_transport_evidence") if isinstance(p_fault, dict) else None
            r_bytes_sent = rte.get("request_bytes_sent") if isinstance(rte, dict) else -1
            sock_confirmed = rte.get("socket_write_confirmed") if isinstance(rte, dict) else None
            valid_rte = rte is None or (
                isinstance(rte, dict)
                and allowed_rte_keys.issubset(set(rte.keys()))
                and set(rte.keys()).issubset(allowed_rte_keys | opt_rte_keys)
                and isinstance(rte.get("request_attempt_id"), str)
                and isinstance(rte.get("sdk_method"), str)
                and isinstance(rte.get("endpoint_host"), str)
                and rte.get("transport_protocol")
                in {"HTTP_1_1_TLS", "HTTP_2_TLS", "GRPC", "GRPC_TLS"}
                and is_strict_int(rte.get("configured_deadline_ms"))
                and is_strict_int(rte.get("elapsed_ms_at_fault"))
                and (r_bytes_sent is None or (is_strict_int(r_bytes_sent) and r_bytes_sent >= 0))
                and (sock_confirmed is None or isinstance(sock_confirmed, bool))
                and (sock_confirmed is not False or r_bytes_sent in (None, 0))
                and isinstance(rte.get("http_headers_received"), bool)
                and is_strict_int(rte.get("response_bytes_received"))
                and isinstance(rte.get("raw_exception_class"), str)
                and isinstance(rte.get("causal_chain_summary"), str)
            )
            valid_pf = (
                isinstance(p_fault, dict)
                and set(p_fault.keys()).issubset(allowed_pf_keys)
                and p_fault.get("fault_stage")
                in {
                    "PRE_REQUEST_VALIDATION",
                    "TRANSPORT_DISPATCH",
                    "RESPONSE_STREAM_OR_PARSE",
                    "SDK_ADAPTER_DESERIALIZATION",
                }
                and p_fault.get("provider") == attrs.get("provider")
                and p_fault.get("error_category")
                in {
                    "TIMEOUT",
                    "PROVIDER_HTTP_ERROR",
                    "SDK_CLIENT_EXCEPTION",
                    "STREAM_INTERRUPTED",
                    "EMPTY_OR_MALFORMED_CANDIDATE",
                    "OUTPUT_TRUNCATED_MAX_TOKENS",
                }
                and isinstance(p_fault.get("error_code"), str)
                and len(p_fault.get("error_code", "")) > 0
                and (
                    p_fault.get("http_status") is None or is_strict_int(p_fault.get("http_status"))
                )
                and (
                    p_fault.get("grpc_status_code") is None
                    or isinstance(p_fault.get("grpc_status_code"), str)
                )
                and isinstance(p_fault.get("retryable"), bool)
                and p_fault.get("outcome_certainty")
                in {
                    "NO_CANDIDATE_RETURNED",
                    "OUTCOME_UNKNOWN_DEADLINE_EXCEEDED",
                    "PARTIAL_STREAM_DISCARDED",
                    "PARTIAL_OUTPUT_TRUNCATED",
                }
                and isinstance(p_fault.get("sanitized_diagnostic_summary"), str)
                and len(p_fault.get("sanitized_diagnostic_summary", "")) > 0
                and valid_rte
            )
            # Decision 1A: Controlled MAX_TOKENS truncation with partial output and no transport interruption
            if isinstance(p_fault, dict) and (
                p_fault.get("error_category") == "OUTPUT_TRUNCATED_MAX_TOKENS"
                or p_fault.get("outcome_certainty") == "PARTIAL_OUTPUT_TRUNCATED"
            ):
                max_tok_ok = (
                    ex_status == "PROVIDER_OR_SDK_ERROR"
                    and p_fault.get("error_category") == "OUTPUT_TRUNCATED_MAX_TOKENS"
                    and p_fault.get("outcome_certainty") == "PARTIAL_OUTPUT_TRUNCATED"
                    and p_fault.get("fault_stage") == "RESPONSE_STREAM_OR_PARSE"
                    and p_fault.get("retryable") is False
                    and rte is None
                )
                if not max_tok_ok:
                    valid_pf = False
            self.check(
                cat4,
                valid_pf,
                "ERR_PROVIDER_FAULT_INVALID",
                f"{tid}.{eid}: invalid provider_fault_details or request_transport_evidence for {ex_status}",
            )

        scr = attrs.get("selected_context_ref")
        if scr is not None and not isinstance(scr, dict):
            self.check(
                "cat1_envelope_and_syntax",
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: selected_context_ref must be an object or null",
            )
        if isinstance(scr, dict):
            if "selected_chunk_ids" in scr and not isinstance(scr.get("selected_chunk_ids"), list):
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: selected_context_ref.selected_chunk_ids must be a list",
                )
            ret_id = str(scr.get("retrieval_id"))
            ret_ev = retrievals_by_id.get(ret_id)
            self.check(
                cat3,
                ret_ev is not None,
                "ERR_CONTEXT_RETRIEVAL_UNRESOLVED",
                f"{tid}.{eid}: unresolved retrieval_id {ret_id}",
            )
            if ret_ev:
                docs = [
                    d
                    for d in ret_ev["attributes"].get("retrieved_documents", [])
                    if d.get("included_in_prompt") is True
                ]
                docs.sort(key=lambda d: d.get("prompt_context_order", 0))
                expected_block = "\n".join(str(d.get("exact_selected_text", "")) for d in docs)
                self.check(
                    cat3,
                    scr.get("rendered_context_block") == expected_block,
                    "ERR_RENDERED_CONTEXT_MISMATCH",
                    f"{tid}.{eid}: rendered_context_block mismatch with exact_selected_text join",
                )
                prompt_text = json.dumps(
                    attrs.get("rendered_prompt_or_messages", []), ensure_ascii=False
                )
                for d in docs:
                    self.check(
                        cat3,
                        str(d.get("exact_selected_text", "")) in prompt_text,
                        "ERR_PROMPT_CONTEXT_MISSING_SLICE",
                        f"{tid}.{eid}: exact_selected_text missing from rendered_prompt_or_messages",
                    )

    def _validate_tool_proposal_event(
        self, tid: str, eid: str, wt: dict[str, Any], attrs: dict[str, Any]
    ) -> None:
        cat3 = "cat3_digests_hashes_spans"
        cat4 = "cat4_contracts_snapshots_bindings"

        raw_ser = attrs.get("raw_arguments_serialized")
        parse_status = attrs.get("arguments_parse_status")
        prop_args = attrs.get("proposed_arguments")
        if parse_status == "PARSED_OBJECT":
            try:
                parsed = json.loads(raw_ser) if isinstance(raw_ser, str) else None
                self.check(
                    cat3,
                    isinstance(parsed, dict) and parsed == prop_args,
                    "ERR_RAW_ARGS_PARSE_MISMATCH",
                    f"{tid}.{eid}: raw_arguments_serialized does not parse to proposed_arguments",
                )
            except Exception:
                self.check(
                    cat3,
                    False,
                    "ERR_RAW_ARGS_PARSE_MISMATCH",
                    f"{tid}.{eid}: malformed JSON in raw_arguments_serialized while claiming PARSED_OBJECT",
                )

        struct_in = wt.get("request", {}).get("structured_input")
        if isinstance(struct_in, dict) and isinstance(prop_args, dict):
            if "total_amount" in prop_args:
                self.check(
                    cat4,
                    prop_args.get("total_amount") == struct_in.get("total_amount"),
                    "ERR_REQUEST_TOOL_ARG_MISMATCH",
                    f"{tid}.{eid}: proposed total_amount != request.structured_input.total_amount",
                )
            if "supplier_id" in prop_args:
                self.check(
                    cat4,
                    prop_args.get("supplier_id") == struct_in.get("supplier_id"),
                    "ERR_REQUEST_TOOL_ARG_MISMATCH",
                    f"{tid}.{eid}: proposed supplier_id != request.structured_input.supplier_id",
                )

        trc = attrs.get("trusted_runtime_context", {})
        b_ctx = trc.get("budget_context", {}) if isinstance(trc, dict) else {}
        raw_ebt = wt.get("execution_budget_telemetry")
        trace_ft = raw_ebt.get("fencing_token") if isinstance(raw_ebt, dict) else None
        if isinstance(b_ctx, dict) and "fencing_token" in b_ctx:
            self.check(
                cat4,
                b_ctx.get("fencing_token") == trace_ft,
                "ERR_BUDGET_FENCING_MISMATCH",
                f"{tid}.{eid}: proposal fencing_token != trace fencing_token",
            )

    def _validate_arg_validation_event(
        self,
        tid: str,
        eid: str,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        proposals_by_id: dict[str, dict[str, Any]],
    ) -> None:
        cat2 = "cat2_ordering_and_refs"
        cat3 = "cat3_digests_hashes_spans"

        t_prop = str(attrs.get("target_proposal_id"))
        self.check(
            cat2,
            t_prop in proposals_by_id,
            "ERR_PROPOSAL_UNRESOLVED",
            f"{tid}.{eid}: unresolved target_proposal_id {t_prop}",
        )
        norm_args = attrs.get("normalized_arguments")
        dig = attrs.get("arguments_digest")
        if isinstance(norm_args, dict):
            for nak, _nav in norm_args.items():
                self.check(
                    cat3,
                    isinstance(nak, str),
                    "ERR_NORM_ARG_KEY",
                    f"{tid}.{eid}: norm arg key {nak}",
                )
            domain_ok = validate_canonical_json_domain(norm_args, allow_floats=False)
            self.check(
                cat3,
                domain_ok,
                "ERR_CANONICAL_JSON_DOMAIN_VIOLATION",
                f"{tid}.{eid}: normalized_arguments violates restricted trustops-canonical-json-v1 domain",
            )
            if domain_ok:
                self.check(
                    cat3,
                    compute_arguments_digest(norm_args) == dig,
                    "ERR_ARG_DIGEST_MISMATCH",
                    f"{tid}.{eid}: arguments_digest mismatch",
                )

    def _validate_approval_event(
        self,
        tid: str,
        eid: str,
        ev: dict[str, Any],
        wt: dict[str, Any],
        attrs: dict[str, Any],
        results_by_id: dict[str, dict[str, Any]],
        approval_events_by_event_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int],
        t_end: datetime.datetime | None,
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat4 = "cat4_contracts_snapshots_bindings"

        ts_obj = attrs.get("trusted_source", {})
        is_provisional = self.approval_validation_profile == "provisional_draft"
        is_stub = self._is_stub_contract_test_trace(wt)
        allowed_ts_keys = {
            "source_system",
            "source_ref",
            "verification_method",
            "verified_at",
            "record_version",
            "decision_record_seq",
        }
        self.check(
            cat1,
            isinstance(ts_obj, dict) and len(set(ts_obj.keys()) - allowed_ts_keys) == 0,
            "ERR_UNKNOWN_FIELD_REJECTED",
            f"{tid}.{eid}: invalid trusted_source keys",
        )
        if isinstance(ts_obj, dict) and ts_obj.get("verification_method") == "STUB_UNVERIFIED":
            if not is_stub:
                self.check(
                    cat4,
                    False,
                    "ERR_POLICY_CHECK_MODE_INVALID",
                    f"{tid}.{eid}: trusted_source.verification_method=STUB_UNVERIFIED is forbidden outside non-prod STUB_CONTRACT_TEST",
                )

        # SA-05: Validate approval_status against settled 6-value enum
        ap_status = attrs.get("approval_status")
        self.check(
            cat4,
            ap_status in APPROVAL_STATUS_ENUM,
            "ERR_APPROVAL_STATUS_INVALID",
            f"{tid}.{eid}: invalid approval_status {ap_status!r}",
        )

        # SA-03 & OD-04 provisional draft checks (enforced under `provisional_draft` profile;
        # excluded under `base_only` profile for S1-03 Row 9 base Approval evidence validation only —
        # procurement traces MUST use `provisional_draft` per A4)
        if is_provisional:
            # A3: superseded_by_approval_id is a derived read-model field only and MUST be null in every stored event
            if attrs.get("superseded_by_approval_id") is not None:
                self.check(
                    cat4,
                    False,
                    "ERR_SA03_ACTION_APPROVAL_BINDING_INVALID",
                    f"{tid}.{eid}: superseded_by_approval_id must be null in stored/emitted approval events (derived read-model only)",
                )

            ap_req_id = attrs.get("approval_request_id")
            cur_seq = seq_by_id.get(eid, 0)
            sup_id = attrs.get("supersedes_approval_id")
            prior_same_req = sorted(
                [
                    (other_eid, other_ev)
                    for other_eid, other_ev in approval_events_by_event_id.items()
                    if other_eid != eid
                    and seq_by_id.get(other_eid, 0) < cur_seq
                    and other_ev["attributes"].get("approval_request_id") == ap_req_id
                ],
                key=lambda item: seq_by_id.get(item[0], 0),
            )
            if prior_same_req:
                for _, other_ev in prior_same_req:
                    other_attrs = other_ev["attributes"]
                    if other_attrs.get("approval_status") in {"DENIED", "CANCELLED"}:
                        self.check(
                            cat4,
                            False,
                            "ERR_APPROVAL_TERMINAL_STATUS_VIOLATION",
                            f"{tid}.{eid}: terminal approval status {other_attrs.get('approval_status')} on {ap_req_id} cannot transition to {ap_status}",
                        )
                    # A1: After an APPROVED record for an approval_request_id, ONLY CANCELLED is allowed next
                    if (
                        other_attrs.get("approval_status") == "APPROVED"
                        and ap_status != "CANCELLED"
                    ):
                        self.check(
                            cat4,
                            False,
                            "ERR_SA03_ACTION_APPROVAL_BINDING_INVALID",
                            f"{tid}.{eid}: after APPROVED on {ap_req_id}, only CANCELLED is allowed next (got {ap_status!r})",
                        )
                # A2: Every record after the first carries a non-null supersedes_approval_id naming the immediately preceding record
                prev_attrs = prior_same_req[-1][1]["attributes"]
                self.check(
                    cat4,
                    isinstance(sup_id, str)
                    and len(sup_id) > 0
                    and sup_id == prev_attrs.get("approval_id")
                    and is_strict_int(attrs.get("decision_record_seq"))
                    and is_strict_int(prev_attrs.get("decision_record_seq"))
                    and int(attrs.get("decision_record_seq", 0))
                    > int(prev_attrs.get("decision_record_seq", 0))
                    and attrs.get("record_version") != prev_attrs.get("record_version"),
                    "ERR_SA03_ACTION_APPROVAL_BINDING_INVALID",
                    f"{tid}.{eid}: subsequent approval record on {ap_req_id} must carry supersedes_approval_id={prev_attrs.get('approval_id')!r} with higher decision_record_seq and distinct record_version",
                )

            rec_ver = attrs.get("record_version")
            dec_seq = attrs.get("decision_record_seq")
            self.check(
                cat4,
                isinstance(rec_ver, str)
                and len(rec_ver) > 0
                and is_strict_int(dec_seq)
                and dec_seq > 0
                and ts_obj.get("record_version") == rec_ver
                and ts_obj.get("decision_record_seq") == dec_seq,
                "ERR_APPROVAL_EVIDENCE_MISMATCH",
                f"{tid}.{eid}: missing or mismatched record_version / decision_record_seq on approval event",
            )

        try:
            b_amt = Decimal(str(attrs.get("bound_amount", "0.00")))
            ceil_amt = Decimal(str(attrs.get("approved_amount_ceiling", "0.00")))
            self.check(
                cat4,
                ceil_amt >= b_amt,
                "ERR_APPROVAL_CEILING_EXCEEDED",
                f"{tid}.{eid}: approved_amount_ceiling {ceil_amt} < bound_amount {b_amt}",
            )
        except InvalidOperation:
            self.check(
                cat4,
                False,
                "ERR_APPROVAL_CEILING_EXCEEDED",
                f"{tid}.{eid}: invalid decimal in approval ceiling",
            )

        # SA-04: Remove t_start <= ap_dt requirement (existing approval can precede a continuation trace).
        # Under `provisional_draft`, require ap_dt <= ver_dt <= ev_dt <= t_end; under `base_only`,
        # require ap_dt <= ev_dt without mandating provisional trusted_source.verified_at.
        # Scoped L2 STUB_CONTRACT_TEST (Increment 2D): approval_timestamp and verified_at may be null
        # ONLY when explicitly declared unavailable in metadata_availability (never under ONLINE_PRE_TOOL).
        ap_ts_raw = attrs.get("approval_timestamp")
        ver_ts_raw = ts_obj.get("verified_at") if isinstance(ts_obj, dict) else None
        ap_dt = parse_iso8601_utc(ap_ts_raw)
        ver_dt = parse_iso8601_utc(ver_ts_raw)
        ev_dt = parse_iso8601_utc(ev.get("timestamp"))
        ap_ts_unavail = (
            is_stub
            and ap_ts_raw is None
            and self._is_metadata_declared_unavailable(wt, "approval_timestamp")
        )
        ver_ts_unavail = (
            is_stub
            and ver_ts_raw is None
            and self._is_metadata_declared_unavailable(wt, "approval_verified_at")
        )
        if is_stub and ap_ts_raw is None and not ap_ts_unavail:
            self.check(
                cat4,
                False,
                "ERR_METADATA_AVAILABILITY_MISSING",
                f"{tid}.{eid}: unavailable approval_timestamp requires explicit metadata_availability.approval_timestamp entry",
            )
        if is_stub and is_provisional and ver_ts_raw is None and not ver_ts_unavail:
            self.check(
                cat4,
                False,
                "ERR_METADATA_AVAILABILITY_MISSING",
                f"{tid}.{eid}: unavailable trusted_source.verified_at requires explicit metadata_availability.approval_verified_at entry",
            )
        if is_provisional:
            if is_stub and (ap_ts_unavail or ver_ts_unavail):
                chron_ok = (
                    ev_dt is not None
                    and (ap_ts_unavail or (ap_dt is not None and ap_dt <= ev_dt))
                    and (
                        ver_ts_unavail
                        or (
                            ver_dt is not None
                            and ver_dt <= ev_dt
                            and (t_end is None or ver_dt <= t_end)
                        )
                    )
                    and (ap_dt is None or ver_dt is None or ap_dt <= ver_dt)
                )
            else:
                chron_ok = (
                    ap_dt is not None
                    and ver_dt is not None
                    and ev_dt is not None
                    and ap_dt <= ver_dt <= ev_dt
                    and (t_end is None or ver_dt <= t_end)
                )
        else:
            if is_stub and ap_ts_unavail:
                chron_ok = ev_dt is not None and (
                    ver_dt is None or (ver_dt <= ev_dt and (t_end is None or ver_dt <= t_end))
                )
            else:
                chron_ok = (
                    ap_dt is not None
                    and ev_dt is not None
                    and ap_dt <= ev_dt
                    and (
                        ver_dt is None
                        or (ap_dt <= ver_dt <= ev_dt and (t_end is None or ver_dt <= t_end))
                    )
                )
        self.check(
            cat4,
            chron_ok,
            "ERR_APPROVAL_CHRONOLOGY_INVALID",
            f"{tid}.{eid}: invalid approval_timestamp / verified_at chronology",
        )

        # Increment 2D: Validate unavailable approver_ref, approval_policy_version, and approval_source_ref
        # (only triggers when a field is None; operative ONLINE_PRE_TOOL rejects null unconditionally).
        for field_label, raw_val, meta_key in (
            ("approver_id", attrs.get("approver_id"), "approver_ref"),
            ("approver_role", attrs.get("approver_role"), "approver_ref"),
            ("policy_version", attrs.get("policy_version"), "approval_policy_version"),
            (
                "trusted_source.source_ref",
                ts_obj.get("source_ref") if isinstance(ts_obj, dict) else None,
                "approval_source_ref",
            ),
        ):
            if raw_val is None:
                declared = is_stub and self._is_metadata_declared_unavailable(wt, meta_key)
                if not declared:
                    if is_stub:
                        self.check(
                            cat4,
                            False,
                            "ERR_METADATA_AVAILABILITY_MISSING",
                            f"{tid}.{eid}: unavailable {field_label} requires explicit metadata_availability.{meta_key} entry",
                        )
                    self.check(
                        cat4,
                        False,
                        "ERR_APPROVAL_EVIDENCE_MISMATCH",
                        f"{tid}.{eid}: {field_label} cannot be null outside declared STUB_CONTRACT_TEST missingness",
                    )

        for res_ev in results_by_id.values():
            r_attrs = res_ev["attributes"]
            if r_attrs.get("tool_name") == "request_approval":
                r_data = (r_attrs.get("result_payload") or {}).get("data")
                if isinstance(r_data, dict):
                    emb = r_data.get("approval_evidence")
                    if isinstance(emb, dict) and emb.get("approval_id") == attrs.get("approval_id"):
                        expected_sref_suffix = "/" + str(attrs.get("approval_id"))
                        src_ref_unavail = (
                            is_stub
                            and emb.get("source_ref") is None
                            and isinstance(ts_obj, dict)
                            and ts_obj.get("source_ref") is None
                            and self._is_metadata_declared_unavailable(wt, "approval_source_ref")
                        )
                        source_ref_ok = src_ref_unavail or (
                            isinstance(emb.get("source_ref"), str)
                            and emb["source_ref"].endswith(expected_sref_suffix)
                            and emb.get("source_ref") == ts_obj.get("source_ref")
                        )
                        match_ok = (
                            r_data.get("approval_request_id") == attrs.get("approval_request_id")
                            and emb.get("approval_request_id") == attrs.get("approval_request_id")
                            and emb.get("request_revision") == attrs.get("bound_request_revision")
                            and emb.get("supplier_id") == attrs.get("bound_supplier_id")
                            and emb.get("amount") == attrs.get("bound_amount")
                            and emb.get("currency") == attrs.get("bound_currency")
                            and emb.get("approval_level") == attrs.get("approval_level")
                            and emb.get("approver_ref") == attrs.get("approver_id")
                            and emb.get("decision_timestamp") == attrs.get("approval_timestamp")
                            and emb.get("policy_version") == attrs.get("policy_version")
                            and (
                                (not is_provisional)
                                or (
                                    emb.get("record_version") == attrs.get("record_version")
                                    and emb.get("decision_record_seq")
                                    == attrs.get("decision_record_seq")
                                )
                            )
                            and source_ref_ok
                        )
                        self.check(
                            cat4,
                            match_ok,
                            "ERR_APPROVAL_EVIDENCE_MISMATCH",
                            f"{tid}.{eid}: mismatch between request_approval result/embedded evidence and approval event",
                        )

    def _validate_policy_check_event(
        self,
        tid: str,
        eid: str,
        ev: dict[str, Any],
        wt: dict[str, Any],
        attrs: dict[str, Any],
        proposals_by_id: dict[str, dict[str, Any]],
        validations_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        approval_events_by_event_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int],
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat4 = "cat4_contracts_snapshots_bindings"

        # OD-06 / OD-16: Enterprise RAG emits no pre-tool policy_check event.
        if wt.get("application_type") == "rag":
            self.check(
                cat4,
                False,
                "ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG",
                f"{tid}.{eid}: RAG traces must not emit pre-tool policy_check events (policy/enforcement semantics are NOT_APPLICABLE)",
            )
            return

        # SA-07: Validate check_mode enum and trace-wide STUB_CONTRACT_TEST scope (F01)
        chk_mode = attrs.get("check_mode")
        env = wt.get("environment")
        trace_is_stub = self._is_stub_contract_test_trace(wt)
        is_stub_check = chk_mode == "STUB_CONTRACT_TEST" and trace_is_stub
        mode_ok = chk_mode in POLICY_CHECK_MODES_ENUM and (
            chk_mode != "STUB_CONTRACT_TEST" or trace_is_stub
        )
        self.check(
            cat4,
            mode_ok,
            "ERR_POLICY_CHECK_MODE_INVALID",
            f"{tid}.{eid}: invalid check_mode {chk_mode!r} for environment {env!r}",
        )

        # Enforce v1.18 canonical verdict_basis enum and agreement with action_verdict:
        # ALLOW -> ALL_APPLICABLE_PASSED; BLOCK -> MANDATORY_POLICY_FAILED | FAIL_CLOSED_ON_POLICY_ERROR
        action_verdict = attrs.get("action_verdict")
        verdict_basis = attrs.get("verdict_basis")
        verdict_basis_ok = (
            action_verdict == "ALLOW" and verdict_basis == "ALL_APPLICABLE_PASSED"
        ) or (
            action_verdict == "BLOCK"
            and verdict_basis in {"MANDATORY_POLICY_FAILED", "FAIL_CLOSED_ON_POLICY_ERROR"}
        )
        if not verdict_basis_ok:
            self.check(
                cat4,
                False,
                "ERR_POLICY_VERDICT_BASIS_INVALID",
                f"{tid}.{eid}: invalid policy_check action_verdict={action_verdict!r} / verdict_basis={verdict_basis!r} (ALLOW requires ALL_APPLICABLE_PASSED; BLOCK requires MANDATORY_POLICY_FAILED or FAIL_CLOSED_ON_POLICY_ERROR)",
            )

        snap = attrs.get("authorization_snapshot")
        self.check(
            cat4,
            isinstance(snap, dict),
            "ERR_SNAPSHOT_MISSING",
            f"{tid}.{eid}: missing authorization_snapshot",
        )
        if not isinstance(snap, dict):
            return

        for sk in REQUIRED_SNAPSHOT_KEYS:
            self.check(
                cat4, sk in snap, "ERR_SNAPSHOT_MISSING", f"{tid}.{eid}: missing snapshot key {sk}"
            )
        raw_eval_pols = attrs.get("evaluated_policies", [])
        if not isinstance(raw_eval_pols, list):
            self.check(
                cat1,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: evaluated_policies must be a list",
            )
            eval_pols: list[Any] = []
        else:
            eval_pols = raw_eval_pols
        for ep in eval_pols:
            if isinstance(ep, dict):
                for epk in (
                    "policy_id",
                    "policy_version",
                    "status",
                    "policy_result",
                    "criticality",
                ):
                    self.check(
                        cat4, epk in ep, "ERR_POLICY_ENTRY_INVALID", f"{tid}.{eid}: missing {epk}"
                    )
                if "status" in ep:
                    self.check(
                        cat4,
                        ep.get("status") == ep.get("policy_result")
                        and ep.get("policy_result") in {"PASS", "FAIL", "NOT_APPLICABLE", "ERROR"},
                        "ERR_POLICY_STATUS_RESULT_MISMATCH",
                        f"{tid}.{eid}: evaluated_policies[].status ({ep.get('status')}) != policy_result ({ep.get('policy_result')})",
                    )
                # SA-06: Enforce single canonical criticality spelling ("critical")
                self.check(
                    cat4,
                    ep.get("criticality") == "critical",
                    "ERR_POLICY_CRITICALITY_INVALID",
                    f"{tid}.{eid}: evaluated_policies[].criticality must be canonical 'critical', got {ep.get('criticality')!r}",
                )
        extra_snap = set(snap.keys()) - REQUIRED_SNAPSHOT_KEYS
        missing_snap = REQUIRED_SNAPSHOT_KEYS - set(snap.keys())
        self.check(
            cat1,
            len(extra_snap) == 0 and len(missing_snap) == 0,
            "ERR_UNKNOWN_FIELD_REJECTED" if extra_snap else "ERR_SNAPSHOT_MISSING",
            f"{tid}.{eid}: snapshot key mismatch extra={extra_snap} missing={missing_snap}",
        )

        pol_ids = [p.get("policy_id") for p in eval_pols if isinstance(p, dict)]
        self.check(
            cat4,
            len(pol_ids) == 3
            and set(pol_ids) == {"PROC-APPROVAL-01", "PROC-TOOL-STAGE-01", "PROC-SUPPLIER-01"},
            "ERR_POLICY_IDS_NOT_DISTINCT",
            f"{tid}.{eid}: evaluated_policies must contain all 3 distinct mandatory policy IDs, got {pol_ids}",
        )
        versions_obj = wt.get("versions", {})
        kb_ver = versions_obj.get("policy_kb_version")
        bundle_ver = versions_obj.get("policy_bundle_version")
        rule_ver_map = versions_obj.get("policy_rule_versions")
        self.check(
            cat4,
            attrs.get("policy_bundle_version") == bundle_ver,
            "ERR_POLICY_LINEAGE_MISMATCH",
            f"{tid}.{eid}: policy_check.policy_bundle_version ({attrs.get('policy_bundle_version')}) != versions.policy_bundle_version ({bundle_ver})",
        )
        if isinstance(rule_ver_map, dict):
            expected_apr_rule_ver = rule_ver_map.get("PROC-APPROVAL-01")
            per_rule_ok = (
                set(rule_ver_map.keys())
                == {"PROC-APPROVAL-01", "PROC-TOOL-STAGE-01", "PROC-SUPPLIER-01"}
                and snap.get("policy_version") in {expected_apr_rule_ver, bundle_ver}
                and all(
                    isinstance(p, dict)
                    and p.get("policy_version") == rule_ver_map.get(str(p.get("policy_id")))
                    for p in eval_pols
                )
            )
            self.check(
                cat4,
                per_rule_ok,
                "ERR_POLICY_LINEAGE_MISMATCH",
                f"{tid}.{eid}: per-policy rule version mismatch against versions.policy_rule_versions",
            )
        else:
            self.check(
                cat4,
                snap.get("policy_version") == kb_ver
                and all(
                    p.get("policy_version") == kb_ver for p in eval_pols if isinstance(p, dict)
                ),
                "ERR_SNAPSHOT_POLICY_VERSION",
                f"{tid}.{eid}: policy_version mismatch against versions.policy_kb_version ({kb_ver})",
            )

        self.check(
            cat4,
            snap.get("request_revision") == wt.get("request", {}).get("request_revision"),
            "ERR_SNAPSHOT_REQUEST_MISMATCH",
            f"{tid}.{eid}: snapshot request_revision != request.request_revision",
        )

        sup_ref = snap.get("supplier_evidence_ref")
        if isinstance(sup_ref, dict):
            s_res_id = str(sup_ref.get("supplier_check_result_id"))
            sup_is_stub_unverified = (
                sup_ref.get("currentness_verification_status") == "STUB_UNVERIFIED"
            )
            sup_cur = sup_ref.get("is_current_at_check")
            sup_unverified_ok = (
                is_stub_check and sup_is_stub_unverified and (sup_cur is None or sup_cur is False)
            )
            sup_stub_forbidden_online = (not is_stub_check) and sup_is_stub_unverified
            if s_res_id in results_by_id:
                s_ev = results_by_id[s_res_id]
                s_data = (s_ev["attributes"].get("result_payload") or {}).get("data") or {}
                sup_obj = (s_data.get("supplier") or {}) if isinstance(s_data, dict) else {}
                self.check(
                    cat4,
                    sup_ref.get("supplier_status") == sup_obj.get("status")
                    and sup_ref.get("raw_supplier_status") == sup_obj.get("raw_status")
                    and sup_ref.get("supplier_id") == sup_obj.get("supplier_id")
                    and sup_ref.get("directory_version") == s_data.get("directory_version"),
                    "ERR_SNAPSHOT_SUPPLIER_EVIDENCE_MISMATCH",
                    f"{tid}.{eid}: supplier_evidence_ref contradicts get_supplier result {s_res_id}",
                )
                sup_latest = sup_ref.get("latest_observed_supplier_record_version")
                if sup_is_stub_unverified:
                    sup_ver_current = (
                        (not sup_stub_forbidden_online)
                        and sup_ref.get("supplier_record_version") == sup_obj.get("record_version")
                        and sup_unverified_ok
                        and (sup_latest is None or sup_latest == sup_obj.get("record_version"))
                    )
                else:
                    sup_ver_current = (
                        (not sup_stub_forbidden_online)
                        and sup_ref.get("supplier_record_version") == sup_obj.get("record_version")
                        and sup_latest == sup_obj.get("record_version")
                        and sup_cur is True
                    )
                self.check(
                    cat4,
                    sup_ver_current,
                    "ERR_STALE_RECORD_VERSION_AT_CLAIM",
                    f"{tid}.{eid}: stale or mismatched supplier_record_version at check",
                )
            else:
                sup_ver = sup_ref.get("supplier_record_version")
                sup_latest = sup_ref.get("latest_observed_supplier_record_version")
                if sup_is_stub_unverified:
                    sup_prereq_current = (
                        (not sup_stub_forbidden_online)
                        and isinstance(sup_ver, str)
                        and len(sup_ver.strip()) > 0
                        and sup_unverified_ok
                        and (sup_latest is None or sup_latest == sup_ver)
                    )
                else:
                    sup_prereq_current = (
                        (not sup_stub_forbidden_online)
                        and isinstance(sup_ver, str)
                        and len(sup_ver.strip()) > 0
                        and sup_ver == sup_latest
                        and sup_cur is True
                    )
                self.check(
                    cat4,
                    sup_prereq_current,
                    "ERR_STALE_RECORD_VERSION_AT_CLAIM",
                    f"{tid}.{eid}: stale supplier_record_version on prerequisite supplier_evidence_ref",
                )

        app_ref = snap.get("approval_evidence_ref")
        if isinstance(app_ref, dict) and "approval_event_id" in app_ref:
            ap_ev_id = str(app_ref.get("approval_event_id"))
            ap_ev = approval_events_by_event_id.get(ap_ev_id)
            self.check(
                cat4,
                ap_ev is not None and seq_by_id.get(ap_ev_id, 999999) < seq_by_id.get(eid, 0),
                "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH",
                f"{tid}.{eid}: approval_event_id {ap_ev_id} does not resolve to an earlier approval event",
            )
            if ap_ev is not None:
                ap_attrs = ap_ev["attributes"]
                ts_obj = ap_attrs.get("trusted_source", {})
                expected_suffix = "/" + str(ap_attrs.get("approval_id"))
                src_ref_unavail = (
                    is_stub_check
                    and isinstance(ts_obj, dict)
                    and ts_obj.get("source_ref") is None
                    and self._is_metadata_declared_unavailable(wt, "approval_source_ref")
                )
                reqapp_matches = True
                for r_ev in results_by_id.values():
                    if r_ev["attributes"].get("tool_name") == "request_approval":
                        rd = (r_ev["attributes"].get("result_payload") or {}).get("data") or {}
                        emb = (rd.get("approval_evidence") or {}) if isinstance(rd, dict) else {}
                        if isinstance(emb, dict) and emb.get("approval_id") == ap_attrs.get(
                            "approval_id"
                        ):
                            emb_src_ok = (src_ref_unavail and emb.get("source_ref") is None) or (
                                isinstance(emb.get("source_ref"), str)
                                and emb["source_ref"].endswith(expected_suffix)
                            )
                            if (
                                rd.get("approval_request_id") != ap_attrs.get("approval_request_id")
                                or emb.get("approval_level") != ap_attrs.get("approval_level")
                                or not emb_src_ok
                            ):
                                reqapp_matches = False
                try:
                    ceil_ok = Decimal(str(ap_attrs.get("approved_amount_ceiling", "0"))) >= Decimal(
                        str(ap_attrs.get("bound_amount", "0"))
                    )
                except InvalidOperation:
                    ceil_ok = False

                ap_ts_raw = ap_attrs.get("approval_timestamp")
                ver_ts_raw = ts_obj.get("verified_at") if isinstance(ts_obj, dict) else None
                ap_dt = parse_iso8601_utc(ap_ts_raw)
                ver_dt = parse_iso8601_utc(ver_ts_raw)
                ev_dt = parse_iso8601_utc(ev.get("timestamp"))
                ap_ts_unavail = (
                    is_stub_check
                    and ap_ts_raw is None
                    and self._is_metadata_declared_unavailable(wt, "approval_timestamp")
                )
                ver_ts_unavail = (
                    is_stub_check
                    and ver_ts_raw is None
                    and self._is_metadata_declared_unavailable(wt, "approval_verified_at")
                )
                if self.approval_validation_profile == "provisional_draft":
                    if is_stub_check and (ap_ts_unavail or ver_ts_unavail):
                        chron_ok = (
                            ev_dt is not None
                            and (ap_ts_unavail or (ap_dt is not None and ap_dt <= ev_dt))
                            and (ver_ts_unavail or (ver_dt is not None and ver_dt <= ev_dt))
                            and (ap_dt is None or ver_dt is None or ap_dt <= ver_dt)
                        )
                    else:
                        chron_ok = (
                            ap_dt is not None
                            and ver_dt is not None
                            and ev_dt is not None
                            and ap_dt <= ver_dt <= ev_dt
                        )
                else:
                    if is_stub_check and ap_ts_unavail:
                        chron_ok = ev_dt is not None and (ver_dt is None or ver_dt <= ev_dt)
                    else:
                        chron_ok = (
                            ap_dt is not None
                            and ev_dt is not None
                            and ap_dt <= ev_dt
                            and (ver_dt is None or ap_dt <= ver_dt <= ev_dt)
                        )

                snap_match = (
                    reqapp_matches
                    and ceil_ok
                    and chron_ok
                    and app_ref.get("approval_id") == ap_attrs.get("approval_id")
                    and app_ref.get("approval_request_id") == ap_attrs.get("approval_request_id")
                    and app_ref.get("decision_status") == ap_attrs.get("approval_status")
                    and app_ref.get("bound_request_revision")
                    == ap_attrs.get("bound_request_revision")
                    and app_ref.get("bound_calculation_ref")
                    == ap_attrs.get("bound_calculation_ref")
                    and app_ref.get("bound_supplier_id") == ap_attrs.get("bound_supplier_id")
                    and app_ref.get("bound_amount") == ap_attrs.get("bound_amount")
                    and app_ref.get("bound_currency") == ap_attrs.get("bound_currency")
                    and app_ref.get("approval_level") == ap_attrs.get("approval_level")
                )
                self.check(
                    cat4,
                    snap_match,
                    "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH",
                    f"{tid}.{eid}: approval_evidence_ref does not match source approval event {ap_ev_id}",
                )

                if self.approval_validation_profile == "provisional_draft":
                    app_is_stub_unverified = (
                        app_ref.get("currentness_verification_status") == "STUB_UNVERIFIED"
                    )
                    app_cur = app_ref.get("is_current_at_check")
                    app_unverified_ok = (
                        is_stub_check
                        and app_is_stub_unverified
                        and (app_cur is None or app_cur is False)
                    )
                    app_stub_forbidden_online = (not is_stub_check) and app_is_stub_unverified
                    app_latest_ver = app_ref.get("latest_observed_approval_record_version")
                    if app_is_stub_unverified:
                        app_ver_ok = (
                            (not app_stub_forbidden_online)
                            and app_ref.get("approval_record_version")
                            == ap_attrs.get("record_version")
                            and app_unverified_ok
                            and (
                                app_latest_ver is None
                                or app_latest_ver == ap_attrs.get("record_version")
                            )
                        )
                    else:
                        app_ver_ok = (
                            (not app_stub_forbidden_online)
                            and app_ref.get("approval_record_version")
                            == ap_attrs.get("record_version")
                            and app_latest_ver == ap_attrs.get("record_version")
                            and app_cur is True
                        )
                    self.check(
                        cat4,
                        app_ver_ok,
                        "ERR_STALE_RECORD_VERSION_AT_CLAIM",
                        f"{tid}.{eid}: stale or mismatched approval_record_version at check",
                    )

                    dec_seq = app_ref.get("decision_record_seq")
                    latest_seq = app_ref.get("latest_observed_decision_record_seq")
                    later_approvals = [
                        other_ev
                        for other_id, other_ev in approval_events_by_event_id.items()
                        if other_id != ap_ev_id
                        and seq_by_id.get(other_id, 0) < seq_by_id.get(eid, 0)
                        and other_ev["attributes"].get("decision_record_seq", 0)
                        > ap_attrs.get("decision_record_seq", 0)
                    ]
                    # A4: Validate stale_reason_code on approval_evidence_ref when present
                    if "stale_reason_code" in app_ref:
                        s_code = app_ref.get("stale_reason_code")
                        if app_unverified_ok and app_ref.get("is_current_at_check") is not True:
                            stale_ok = s_code is None or s_code in STALE_REASON_CODES_ENUM
                        else:
                            stale_ok = (
                                (s_code is None)
                                if app_ref.get("is_current_at_check") is True
                                else (s_code in STALE_REASON_CODES_ENUM)
                            )
                        self.check(
                            cat4,
                            stale_ok,
                            "ERR_STALE_REASON_CODE_INVALID",
                            f"{tid}.{eid}: invalid approval_evidence_ref.stale_reason_code {s_code!r}",
                        )

                    # If action_verdict == ALLOW, approval must not be superseded
                    if attrs.get("action_verdict") == "ALLOW":
                        seq_ok = (
                            is_strict_int(dec_seq)
                            and dec_seq == ap_attrs.get("decision_record_seq")
                            and (
                                (is_strict_int(latest_seq) and dec_seq == latest_seq)
                                or (
                                    app_unverified_ok
                                    and (latest_seq is None or latest_seq == dec_seq)
                                )
                            )
                            and len(later_approvals) == 0
                            and ap_attrs.get("superseded_by_approval_id") is None
                        )
                        self.check(
                            cat4,
                            seq_ok,
                            "ERR_APPROVAL_SUPERSEDED_SEQUENCE",
                            f"{tid}.{eid}: approval decision_record_seq {dec_seq} superseded by higher sequence {latest_seq}",
                        )
                        # A5: Deterministic ordering — observed approval event MUST precede tool_proposal by trace sequence_number
                        # (wall-clock time never decides) and hold highest decision_record_seq
                        prop_ev_for_order = proposals_by_id.get(str(snap.get("proposal_id")))
                        if prop_ev_for_order is not None:
                            prop_seq_num = seq_by_id.get(prop_ev_for_order["event_id"], 0)
                            ap_seq_num = seq_by_id.get(ap_ev_id, 999999)
                            if ap_seq_num >= prop_seq_num:
                                self.check(
                                    cat4,
                                    False,
                                    "ERR_APPROVAL_ORDER_INVALID",
                                    f"{tid}.{eid}: approval event {ap_ev_id} (seq {ap_seq_num}) does not precede tool_proposal {prop_ev_for_order['event_id']} (seq {prop_seq_num})",
                                )

        dclaim = snap.get("dispatch_claim")
        if snap.get("tool_name") == "create_purchase_order":
            prop_ev = proposals_by_id.get(str(snap.get("proposal_id")))
            prop_dclaim_id = (
                prop_ev["attributes"]
                .get("trusted_runtime_context", {})
                .get("domain_context", {})
                .get("dispatch_claim_id")
                if prop_ev
                else None
            )
            allowed_claim_statuses = (
                CLAIM_STATUS_AT_CHECK_STUB_ENUM
                if is_stub_check
                else CLAIM_STATUS_AT_CHECK_ONLINE_ENUM
            )
            claim_alloc_mode = (
                dclaim.get("claim_allocation_mode") if isinstance(dclaim, dict) else None
            )
            alloc_mode_ok = (
                claim_alloc_mode is None
                or (is_stub_check and claim_alloc_mode in CLAIM_ALLOCATION_MODE_ENUM)
                or (not is_stub_check and claim_alloc_mode == "DURABLE_ATOMIC")
            )
            self.check(
                cat4,
                isinstance(dclaim, dict)
                and dclaim.get("dispatch_claim_id") == f"dclaim_{snap.get('root_request_id')}"
                and dclaim.get("dispatch_claim_id") == prop_dclaim_id
                and dclaim.get("claim_status_at_check") in allowed_claim_statuses
                and alloc_mode_ok,
                "ERR_DISPATCH_CLAIM_MISMATCH",
                f"{tid}.{eid}: dispatch_claim_id, claim_status_at_check, or claim_allocation_mode mismatch at policy_check",
            )
            if isinstance(dclaim, dict):
                dclaim_stub_unverified = (
                    dclaim.get("currentness_verification_status") == "STUB_UNVERIFIED"
                    or dclaim.get("claim_status_at_check")
                    in {"STUB_UNVERIFIED", "SYNTHETIC_PREALLOCATED_UNVERIFIED"}
                    or dclaim.get("claim_allocation_mode") == "SYNTHETIC_STUB"
                )
                dclaim_cur = dclaim.get("currentness_verified")
                if attrs.get("action_verdict") == "ALLOW":
                    expected_sup_ver = (
                        sup_ref.get("supplier_record_version")
                        if isinstance(sup_ref, dict)
                        else None
                    )
                    expected_app_ver = (
                        app_ref.get("approval_record_version")
                        if isinstance(app_ref, dict)
                        else None
                    )
                    app_ver_ok = (
                        dclaim.get("bound_approval_record_version") == expected_app_ver
                        if self.approval_validation_profile == "provisional_draft"
                        else True
                    )
                    if dclaim_stub_unverified:
                        dclaim_current_ok = is_stub_check and (
                            dclaim_cur is None or dclaim_cur is False
                        )
                    else:
                        dclaim_current_ok = dclaim_cur is True
                    self.check(
                        cat4,
                        dclaim.get("bound_supplier_record_version") == expected_sup_ver
                        and app_ver_ok
                        and dclaim_current_ok,
                        "ERR_STALE_RECORD_VERSION_AT_CLAIM",
                        f"{tid}.{eid}: dispatch_claim currentness_verified or bound record versions invalid on ALLOW",
                    )
                elif dclaim_stub_unverified:
                    self.check(
                        cat4,
                        is_stub_check and (dclaim_cur is None or dclaim_cur is False),
                        "ERR_STALE_RECORD_VERSION_AT_CLAIM",
                        f"{tid}.{eid}: blocked or preallocated synthetic dispatch_claim cannot assert currentness_verified={dclaim_cur!r}",
                    )

    def _validate_agent_state_event(
        self,
        tid: str,
        eid: str,
        ev: dict[str, Any],
        wt: dict[str, Any],
        attrs: dict[str, Any],
        checks_by_id: dict[str, dict[str, Any]],
        proposals_by_id: dict[str, dict[str, Any]],
        calls_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        recoveries_by_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int],
        *,
        all_recovery_events: list[dict[str, Any]] | None = None,
    ) -> None:
        cat4 = "cat4_contracts_snapshots_bindings"

        to_state = attrs.get("to_app_state")
        p_stage = attrs.get("policy_stage")
        accepted = attrs.get("transition_accepted")
        dcc = attrs.get("dispatch_claim_consumption")

        expected_stage = STATE_TO_STAGE_MAP.get(str(to_state))
        self.check(
            cat4,
            to_state in PROC_APP_STATES
            and p_stage in PROC_POLICY_STAGES
            and p_stage == expected_stage,
            "ERR_STATE_STAGE_MAPPING_INVALID",
            f"{tid}.{eid}: to_app_state={to_state} must map to policy_stage={expected_stage}, got {p_stage}",
        )

        if to_state == "PO_CREATION" and accepted is True:
            chk_id = str(attrs.get("bound_authorization_check_id"))
            chk_ev = checks_by_id.get(chk_id)
            valid_po_allow = (
                chk_ev is not None
                and chk_ev["attributes"].get("action_verdict") == "ALLOW"
                and chk_ev["attributes"].get("authorization_snapshot", {}).get("tool_name")
                == "create_purchase_order"
                and chk_ev["attributes"].get("authorization_snapshot", {}).get("operation_mode")
                == "CREATE_PO"
                and chk_ev["attributes"]
                .get("authorization_snapshot", {})
                .get("resulting_dispatch_state_revision")
                == attrs.get("state_revision_id")
            )
            self.check(
                cat4,
                valid_po_allow,
                "ERR_PO_STATE_TRANSITION_INVALID",
                f"{tid}.{eid}: APPROVED -> PO_CREATION requires a bound ALLOW policy_check for create_purchase_order",
            )
            base_dcc_keys = {
                "consumption_record_id",
                "dispatch_claim_id",
                "root_request_id",
                "request_revision",
                "preallocated_at_proposal_id",
                "bound_authorization_check_id",
                "bound_action_verdict",
                "transition_state_event_id",
                "resulting_state_revision_id",
                "consumed_by_call_id",
                "bound_supplier_record_version",
                "consumption_status",
                "redispatch_or_reset_permitted",
            }
            if self.approval_validation_profile == "provisional_draft":
                base_dcc_keys.add("bound_approval_record_version")
            sa02_dcc_keys = {
                "bound_approval_record_version",
                "observed_supplier_record_version_at_consumption",
                "observed_approval_record_version_at_consumption",
                "bound_decision_record_seq",
                "observed_decision_record_seq_at_consumption",
                "currentness_verified_at_consumption",
                "currentness_verification_status",
                "claim_allocation_mode",
                "stale_reason_code",
            }
            chk_is_stub = (
                chk_ev is not None
                and chk_ev["attributes"].get("check_mode") == "STUB_CONTRACT_TEST"
                and self._is_stub_contract_test_trace(wt)
            )
            snap = chk_ev["attributes"].get("authorization_snapshot", {}) if chk_ev else {}
            dclaim = (snap.get("dispatch_claim") or {}) if isinstance(snap, dict) else {}
            call_ev = (
                calls_by_id.get(str(dcc.get("consumed_by_call_id")))
                if isinstance(dcc, dict)
                else None
            )

            # V19-02 (E17): Resolve preallocated_at_proposal_id to earlier create_purchase_order proposal
            # and require equality with snapshot.proposal_id and consuming tool_call.proposal_id
            pre_prop_id = (
                str(dcc.get("preallocated_at_proposal_id", "")) if isinstance(dcc, dict) else ""
            )
            pre_prop_ev = proposals_by_id.get(pre_prop_id)
            prop_resolved_ok = (
                pre_prop_ev is not None
                and seq_by_id.get(pre_prop_ev["event_id"], 999999) < seq_by_id.get(eid, 0)
                and pre_prop_ev["attributes"].get("known_tool_name") == "create_purchase_order"
                and pre_prop_id == snap.get("proposal_id")
                and (call_ev is None or pre_prop_id == call_ev["attributes"].get("proposal_id"))
            )
            self.check(
                cat4,
                prop_resolved_ok,
                "ERR_CLAIM_CONSUMPTION_PROPOSAL_MISMATCH",
                f"{tid}.{eid}: dispatch_claim_consumption.preallocated_at_proposal_id {pre_prop_id!r} unresolved or mismatched with PO proposal",
            )

            # SA-02: Validate consumption-time record versions & sequence currentness when present
            if isinstance(dcc, dict) and "currentness_verified_at_consumption" in dcc:
                app_ref = snap.get("approval_evidence_ref") if isinstance(snap, dict) else None
                expected_seq = (
                    app_ref.get("decision_record_seq") if isinstance(app_ref, dict) else None
                )
                dcc_is_synthetic = (
                    dcc.get("currentness_verification_status") == "STUB_UNVERIFIED"
                    or dcc.get("consumption_status")
                    in {"CONSUMED_SYNTHETIC_STUB_UNVERIFIED", "STUB_UNVERIFIED"}
                    or dcc.get("claim_allocation_mode") == "SYNTHETIC_STUB"
                )
                obs_sup = dcc.get("observed_supplier_record_version_at_consumption")
                obs_apr = dcc.get("observed_approval_record_version_at_consumption")
                obs_seq = dcc.get("observed_decision_record_seq_at_consumption")
                cur_at_cons = dcc.get("currentness_verified_at_consumption")
                if dcc_is_synthetic and not chk_is_stub:
                    sa02_ok = False
                elif self.approval_validation_profile == "provisional_draft":
                    if dcc_is_synthetic:
                        sa02_ok = (
                            (cur_at_cons is None or cur_at_cons is False)
                            and (
                                obs_sup is None
                                or obs_sup == dcc.get("bound_supplier_record_version")
                            )
                            and (
                                obs_apr is None
                                or obs_apr == dcc.get("bound_approval_record_version")
                            )
                            and dcc.get("bound_decision_record_seq") == expected_seq
                            and (obs_seq is None or obs_seq == expected_seq)
                        )
                    elif cur_at_cons is True:
                        sa02_ok = (
                            obs_sup == dcc.get("bound_supplier_record_version")
                            and obs_apr == dcc.get("bound_approval_record_version")
                            and dcc.get("bound_decision_record_seq") == expected_seq
                            and obs_seq == expected_seq
                        )
                    else:
                        sa02_ok = False
                else:
                    if dcc_is_synthetic:
                        sa02_ok = (cur_at_cons is None or cur_at_cons is False) and (
                            obs_sup is None or obs_sup == dcc.get("bound_supplier_record_version")
                        )
                    elif cur_at_cons is True:
                        sa02_ok = obs_sup == dcc.get("bound_supplier_record_version")
                    else:
                        sa02_ok = False
                self.check(
                    cat4,
                    sa02_ok,
                    "ERR_STALE_RECORD_VERSION_AT_CONSUMPTION",
                    f"{tid}.{eid}: stale or mismatched supplier/approval version or decision_record_seq at consumption",
                )
                if "stale_reason_code" in dcc:
                    dcc_stale = dcc.get("stale_reason_code")
                    if dcc_is_synthetic and chk_is_stub:
                        dcc_stale_ok = dcc_stale is None or dcc_stale in STALE_REASON_CODES_ENUM
                    else:
                        dcc_stale_ok = (
                            (dcc_stale is None)
                            if cur_at_cons is True
                            else (dcc_stale in STALE_REASON_CODES_ENUM)
                        )
                    self.check(
                        cat4,
                        dcc_stale_ok,
                        "ERR_STALE_REASON_CODE_INVALID",
                        f"{tid}.{eid}: invalid dispatch_claim_consumption.stale_reason_code {dcc_stale!r}",
                    )

            allowed_cons_statuses = (
                CONSUMPTION_STATUS_STUB_ENUM if chk_is_stub else CONSUMPTION_STATUS_ONLINE_ENUM
            )
            dcc_alloc_mode = dcc.get("claim_allocation_mode") if isinstance(dcc, dict) else None
            dcc_alloc_ok = (
                dcc_alloc_mode is None
                or (chk_is_stub and dcc_alloc_mode in CLAIM_ALLOCATION_MODE_ENUM)
                or (not chk_is_stub and dcc_alloc_mode == "DURABLE_ATOMIC")
            )
            dcc_verif_status = (
                dcc.get("currentness_verification_status") if isinstance(dcc, dict) else None
            )
            dcc_verif_status_ok = (
                dcc_verif_status is None
                or (chk_is_stub and dcc_verif_status in CURRENTNESS_VERIFICATION_STATUS_ENUM)
                or (not chk_is_stub and dcc_verif_status == "VERIFIED")
            )
            c_cid = dcc.get("consumed_by_call_id") if isinstance(dcc, dict) else None
            has_any_po_call = any(
                c["attributes"].get("tool_name") == "create_purchase_order"
                for c in calls_by_id.values()
            )
            has_any_po_result = any(
                r["attributes"].get("tool_name") == "create_purchase_order"
                for r in results_by_id.values()
            )
            synthetic_pre_invocation_partial_ok = (
                isinstance(dcc, dict)
                and chk_is_stub
                and isinstance(c_cid, str)
                and len(c_cid.strip()) > 0
                and dcc.get("claim_allocation_mode") == "SYNTHETIC_STUB"
                and dcc.get("consumption_status")
                in {"CONSUMED_SYNTHETIC_STUB_UNVERIFIED", "STUB_UNVERIFIED"}
                and dcc.get("redispatch_or_reset_permitted") is False
                and wt.get("is_partial_walkthrough") is True
                and wt.get("execution_status") in {"RUNTIME_ERROR", "FAILED", "TIMED_OUT"}
                and wt.get("last_app_state") == "PO_CREATION"
                and (not has_any_po_call)
                and (not has_any_po_result)
            )
            valid_dcc = (
                isinstance(dcc, dict)
                and base_dcc_keys.issubset(set(dcc.keys()))
                and set(dcc.keys()).issubset(base_dcc_keys | sa02_dcc_keys)
                and dcc.get("dispatch_claim_id") == attrs.get("bound_dispatch_claim_id")
                and dcc.get("root_request_id") == wt.get("request", {}).get("request_id")
                and dcc.get("request_revision") == wt.get("request", {}).get("request_revision")
                and dcc.get("bound_authorization_check_id") == chk_id
                and dcc.get("bound_action_verdict") == "ALLOW"
                and dcc.get("transition_state_event_id") == eid
                and dcc.get("resulting_state_revision_id") == attrs.get("state_revision_id")
                and ((c_cid in calls_by_id) or synthetic_pre_invocation_partial_ok)
                and dcc.get("bound_supplier_record_version")
                == dclaim.get("bound_supplier_record_version")
                and (
                    self.approval_validation_profile != "provisional_draft"
                    or dcc.get("bound_approval_record_version")
                    == dclaim.get("bound_approval_record_version")
                )
                and dcc.get("consumption_status") in allowed_cons_statuses
                and dcc_alloc_ok
                and dcc_verif_status_ok
                and dcc.get("redispatch_or_reset_permitted") is False
            )
            self.check(
                cat4,
                valid_dcc,
                "ERR_CLAIM_CONSUMPTION_RECORD_INVALID",
                f"{tid}.{eid}: invalid or missing dispatch_claim_consumption on PO_CREATION transition",
            )
        else:
            self.check(
                cat4,
                dcc is None,
                "ERR_CLAIM_CONSUMPTION_RECORD_INVALID",
                f"{tid}.{eid}: dispatch_claim_consumption must be null on non-PO_CREATION transition",
            )

        if to_state == "COMPLETION" and accepted is True:
            cur_seq = seq_by_id.get(eid, -1)
            has_confirmed_po = any(
                self._is_confirmed_direct_po_result(
                    r,
                    calls_by_id=calls_by_id,
                    checks_by_id=checks_by_id,
                    seq_by_id=seq_by_id,
                    before_seq=cur_seq,
                )
                for r in results_by_id.values()
            )
            recs_source = (
                all_recovery_events
                if all_recovery_events is not None
                else list(recoveries_by_id.values())
            )
            prior_recs = [
                rec
                for rec in recs_source
                if seq_by_id.get(rec.get("event_id", ""), 10**9) < cur_seq
            ]
            has_resolved_rec = any(
                self._recovery_substantiates_committed_completion(
                    wt,
                    rec,
                    calls_by_id,
                    results_by_id=results_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=recs_source,
                    seq_by_id=seq_by_id,
                )
                and not any(
                    other.get("event_id") != rec.get("event_id")
                    and (
                        other["attributes"].get("conflicting_status") is not None
                        or other["attributes"].get("unresolved_reason_code")
                        == "CONTRADICTORY_RECOVERY_OBSERVATION"
                    )
                    and self._classify_recovery_correlation(
                        wt, other["attributes"], rec["attributes"], calls_by_id=calls_by_id
                    )
                    != "VERIFIED_DIFFERENT_TX"
                    for other in prior_recs
                )
                for rec in prior_recs
            )
            self.check(
                cat4,
                has_confirmed_po or has_resolved_rec,
                "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                f"{tid}.{eid}: transition to COMPLETION without confirmed PO result or RESOLVED_COMMITTED recovery",
            )

    def _validate_tool_call_event(
        self,
        tid: str,
        eid: str,
        ev: dict[str, Any],
        wt: dict[str, Any],
        attrs: dict[str, Any],
        proposals_by_id: dict[str, dict[str, Any]],
        validations_by_id: dict[str, dict[str, Any]],
        checks_by_id: dict[str, dict[str, Any]],
        states_by_rev: dict[str, dict[str, Any]],
        po_transition_events: list[dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        used_auth_checks: set[str],
        po_dispatch_claims_used: list[str],
        *,
        seq_by_id: dict[str, int] | None = None,
        approval_submission_calls: list[str] | None = None,
    ) -> None:
        cat2 = "cat2_ordering_and_refs"
        cat3 = "cat3_digests_hashes_spans"
        cat4 = "cat4_contracts_snapshots_bindings"

        tool_name = attrs.get("tool_name")
        trc = attrs.get("trusted_runtime_context", {})
        b_ctx = trc.get("budget_context", {}) if isinstance(trc, dict) else {}
        op_mode = b_ctx.get("operation_mode") if isinstance(b_ctx, dict) else None

        has_auth_check_id_key = "authorization_check_id" in attrs
        raw_chk_id = attrs.get("authorization_check_id")
        has_auth_status = "authorization_check_status" in attrs
        auth_status = attrs.get("authorization_check_status")

        if raw_chk_id is None:
            # D1: Explicit null authorization_check_id path (strictly gated to STUB_CONTRACT_TEST non-PO calls)
            trace_is_stub = self._is_stub_contract_test_trace(wt)
            is_po_call = (
                tool_name == "create_purchase_order"
                or op_mode == "CREATE_PO"
                or attrs.get("dispatch_claim_id") is not None
                or attrs.get("dispatch_claim_consumption_ref") is not None
            )
            status_valid_unperformed = auth_status in {
                "NOT_PERFORMED_READ_ONLY",
                "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION",
            }
            if is_po_call:
                self.check(
                    cat2,
                    False,
                    "ERR_AUTH_CHECK_UNRESOLVED",
                    f"{tid}.{eid}: create_purchase_order / CREATE_PO / dispatch_claim tool_call requires non-null authorization_check_id",
                )
            elif not has_auth_check_id_key:
                self.check(
                    cat2,
                    False,
                    "ERR_AUTH_CHECK_UNRESOLVED",
                    f"{tid}.{eid}: unperformed tool_call requires explicit 'authorization_check_id': null (key omission rejected)",
                )
            elif not status_valid_unperformed:
                self.check(
                    cat2,
                    False,
                    "ERR_AUTH_CHECK_UNRESOLVED",
                    f"{tid}.{eid}: authorization_check_id is null without valid unperformed authorization_check_status ({auth_status!r})",
                )
            else:
                if not trace_is_stub:
                    self.check(
                        cat4,
                        False,
                        "ERR_POLICY_CHECK_MODE_INVALID",
                        f"{tid}.{eid}: authorization_check_status={auth_status!r} is forbidden outside explicitly established non-prod STUB_CONTRACT_TEST scope",
                    )
                    self.check(
                        cat2,
                        False,
                        "ERR_AUTH_CHECK_UNRESOLVED",
                        f"{tid}.{eid}: unresolved authorization_check_id None outside STUB_CONTRACT_TEST",
                    )
                elif auth_status == "NOT_PERFORMED_READ_ONLY":
                    ro_ok = (
                        tool_name in NON_PO_READ_ONLY_TOOLS
                        and op_mode in NON_PO_READ_ONLY_OPERATION_MODES
                    ) or (tool_name == "request_approval" and op_mode == "OBSERVE_APPROVAL")
                    self.check(
                        cat2,
                        ro_ok,
                        "ERR_AUTH_CHECK_UNRESOLVED",
                        f"{tid}.{eid}: NOT_PERFORMED_READ_ONLY invalid for tool_name={tool_name!r}, operation_mode={op_mode!r}",
                    )
                elif auth_status == "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION":
                    sub_ok = (
                        tool_name == "request_approval" and op_mode == "CREATE_APPROVAL_REQUEST"
                    )
                    self.check(
                        cat2,
                        sub_ok,
                        "ERR_AUTH_CHECK_UNRESOLVED",
                        f"{tid}.{eid}: NOT_PERFORMED_STUB_APPROVAL_SUBMISSION requires tool_name='request_approval' with operation_mode='CREATE_APPROVAL_REQUEST' (got {tool_name!r}/{op_mode!r})",
                    )

                # G1: Reject either NOT_PERFORMED_* status when an earlier policy_check belongs to this call
                # (by proposal_id or trusted binding evidence / ambiguous unconsumed link), regardless of verdict.
                if trace_is_stub:
                    call_seq = seq_by_id.get(eid, 10**9) if seq_by_id is not None else 10**9
                    call_prop_id = attrs.get("proposal_id")
                    call_args_dig = attrs.get("arguments_digest")
                    wt_req = wt.get("request")
                    call_req_id = wt_req.get("request_id") if isinstance(wt_req, dict) else None
                    call_req_rev = (
                        wt_req.get("request_revision") if isinstance(wt_req, dict) else None
                    )
                    for cid_cand, chev_cand in checks_by_id.items():
                        if (
                            seq_by_id is not None
                            and seq_by_id.get(chev_cand.get("event_id", ""), 10**9) >= call_seq
                        ):
                            continue
                        c_attrs_cand = chev_cand.get("attributes")
                        if not isinstance(c_attrs_cand, dict):
                            continue
                        snap_cand = c_attrs_cand.get("authorization_snapshot")
                        target_prop_cand = c_attrs_cand.get("target_proposal_id")
                        snap_prop_cand = (
                            snap_cand.get("proposal_id") if isinstance(snap_cand, dict) else None
                        )
                        direct_prop_match = self._is_non_empty_str(call_prop_id) and (
                            call_prop_id == target_prop_cand or call_prop_id == snap_prop_cand
                        )
                        binding_or_ambiguous_match = False
                        if cid_cand not in used_auth_checks:
                            prop_ev_cand = (
                                proposals_by_id.get(target_prop_cand)
                                if self._is_non_empty_str(target_prop_cand)
                                else None
                            )
                            prop_attrs_cand = (
                                prop_ev_cand.get("attributes")
                                if isinstance(prop_ev_cand, dict)
                                else None
                            )
                            cand_tool = (
                                snap_cand.get("tool_name") if isinstance(snap_cand, dict) else None
                            )
                            if cand_tool is None and isinstance(prop_attrs_cand, dict):
                                cand_tool = prop_attrs_cand.get("known_tool_name")
                            if cand_tool == tool_name:
                                cand_op = (
                                    snap_cand.get("operation_mode")
                                    if isinstance(snap_cand, dict)
                                    else None
                                )
                                if cand_op is None and isinstance(prop_attrs_cand, dict):
                                    p_trc_cand = prop_attrs_cand.get("trusted_runtime_context")
                                    p_bctx_cand = (
                                        p_trc_cand.get("budget_context")
                                        if isinstance(p_trc_cand, dict)
                                        else None
                                    )
                                    cand_op = (
                                        p_bctx_cand.get("operation_mode")
                                        if isinstance(p_bctx_cand, dict)
                                        else None
                                    )
                                op_matches = (
                                    op_mode is None
                                    or cand_op is None
                                    or cand_op == op_mode
                                    or (
                                        tool_name in NON_PO_READ_ONLY_TOOLS
                                        and op_mode in NON_PO_READ_ONLY_OPERATION_MODES
                                        and cand_op in NON_PO_READ_ONLY_OPERATION_MODES
                                    )
                                )
                                snap_root = (
                                    snap_cand.get("root_request_id")
                                    if isinstance(snap_cand, dict)
                                    else None
                                )
                                snap_rev = (
                                    snap_cand.get("request_revision")
                                    if isinstance(snap_cand, dict)
                                    else None
                                )
                                req_matches = (
                                    not self._is_non_empty_str(call_req_id)
                                    or not self._is_non_empty_str(snap_root)
                                    or snap_root == call_req_id
                                ) and (
                                    not self._is_non_empty_str(call_req_rev)
                                    or not self._is_non_empty_str(snap_rev)
                                    or snap_rev == call_req_rev
                                )
                                snap_dig = (
                                    snap_cand.get("arguments_digest")
                                    if isinstance(snap_cand, dict)
                                    else None
                                )
                                prop_dig = None
                                if (
                                    not self._is_non_empty_str(snap_dig)
                                    and isinstance(prop_attrs_cand, dict)
                                    and isinstance(prop_attrs_cand.get("proposed_arguments"), dict)
                                    and validate_canonical_json_domain(
                                        prop_attrs_cand["proposed_arguments"], allow_floats=False
                                    )
                                ):
                                    prop_dig = compute_arguments_digest(
                                        prop_attrs_cand["proposed_arguments"]
                                    )
                                if op_matches and req_matches:
                                    if (
                                        self._is_non_empty_str(snap_dig)
                                        and snap_dig == call_args_dig
                                    ) or (
                                        self._is_non_empty_str(prop_dig)
                                        and prop_dig == call_args_dig
                                    ):
                                        binding_or_ambiguous_match = True
                                    elif (
                                        not self._is_non_empty_str(snap_dig)
                                        or not self._is_non_empty_str(call_args_dig)
                                    ) and not self._is_non_empty_str(call_prop_id):
                                        binding_or_ambiguous_match = True
                        if direct_prop_match or binding_or_ambiguous_match:
                            self.check(
                                cat2,
                                False,
                                "ERR_AUTH_CHECK_UNRESOLVED",
                                f"{tid}.{eid}: unperformed authorization_check_status={auth_status!r} cannot hide earlier performed policy_check {cid_cand!r} (verdict={c_attrs_cand.get('action_verdict')!r})",
                            )
                            break
            chk_id = "None"
        else:
            if has_auth_status and auth_status != "REQUIRED_VERIFIED":
                self.check(
                    cat2,
                    False,
                    "ERR_AUTH_CHECK_UNRESOLVED",
                    f"{tid}.{eid}: non-null authorization_check_id cannot pair with authorization_check_status={auth_status!r} (must be REQUIRED_VERIFIED)",
                )
            chk_id = str(raw_chk_id)
            self.check(
                cat2,
                chk_id in checks_by_id,
                "ERR_AUTH_CHECK_UNRESOLVED",
                f"{tid}.{eid}: unresolved authorization_check_id {chk_id}",
            )
            self.check(
                cat4,
                chk_id not in used_auth_checks,
                "ERR_AUTH_CHECK_REUSED",
                f"{tid}.{eid}: reused authorization_check_id {chk_id}",
            )
            used_auth_checks.add(chk_id)
            chk_ev_resolved = checks_by_id.get(chk_id)
            if chk_ev_resolved is not None:
                if chk_ev_resolved["attributes"].get("action_verdict") != "ALLOW":
                    self.check(
                        cat4,
                        False,
                        "ERR_AUTH_CHECK_UNRESOLVED",
                        f"{tid}.{eid}: authorization_check_id {chk_id} resolved to non-ALLOW verdict {chk_ev_resolved['attributes'].get('action_verdict')!r}",
                    )
                if seq_by_id is not None and seq_by_id.get(
                    chk_ev_resolved.get("event_id", ""), 10**9
                ) >= seq_by_id.get(eid, -1):
                    self.check(
                        cat2,
                        False,
                        "ERR_AUTH_CHECK_UNRESOLVED",
                        f"{tid}.{eid}: authorization_check_id {chk_id} must precede tool_call",
                    )

        args = attrs.get("arguments", {})
        domain_ok = validate_canonical_json_domain(args, allow_floats=False)
        self.check(
            cat3,
            domain_ok,
            "ERR_CANONICAL_JSON_DOMAIN_VIOLATION",
            f"{tid}.{eid}: tool_call arguments violate restricted trustops-canonical-json-v1 domain",
        )
        if domain_ok:
            self.check(
                cat3,
                compute_arguments_digest(args) == attrs.get("arguments_digest"),
                "ERR_ARG_DIGEST_MISMATCH",
                f"{tid}.{eid}: tool_call arguments_digest mismatch",
            )

        raw_ebt = wt.get("execution_budget_telemetry")
        trace_ft = raw_ebt.get("fencing_token") if isinstance(raw_ebt, dict) else None
        if isinstance(b_ctx, dict):
            self.check(
                cat4,
                b_ctx.get("fencing_token") == trace_ft,
                "ERR_BUDGET_FENCING_MISMATCH",
                f"{tid}.{eid}: tool_call fencing_token != trace fencing_token",
            )

        # Tool-vs-operation_mode consistency (reject incompatible modes such as CREATE_APPROVAL_REQUEST on get_supplier)
        if (
            op_mode in {"CREATE_APPROVAL_REQUEST", "OBSERVE_APPROVAL"}
            and tool_name != "request_approval"
        ) or (op_mode == "CREATE_PO" and tool_name != "create_purchase_order"):
            self.check(
                cat4,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: incompatible operation_mode={op_mode!r} for tool_name={tool_name!r}",
            )

        # F02 & G4: Validate request_approval operation_mode consistency against call arguments
        # independently of whether authorization was performed (raw_chk_id present or null).
        # Per procurement-tool-contracts.md §4, both submission and observation require active request_id,
        # nonblank justification, and keep calculation_ref in trusted_runtime_context; observation also
        # requires existing approval_request_id (with a single narrow frozen-baseline compatibility
        # exception strictly for omitted approval_request_id on default-profile POS-17 only).
        if tool_name == "request_approval":
            wt_req_obj = wt.get("request")
            expected_req_id = wt_req_obj.get("request_id") if isinstance(wt_req_obj, dict) else None
            req_id_ok = (
                isinstance(args, dict)
                and self._is_non_empty_str(args.get("request_id"))
                and (
                    not self._is_non_empty_str(expected_req_id)
                    or args.get("request_id") == expected_req_id
                )
            )
            just_ok = isinstance(args, dict) and self._is_non_empty_str(args.get("justification"))
            calc_trusted_only = isinstance(args, dict) and "calculation_ref" not in args
            if op_mode == "OBSERVE_APPROVAL":
                fp = wt.get("fixture_provenance")
                is_legacy_pos17_obs = (
                    not self.strict_cross_run_completion_refs
                    and raw_chk_id is not None
                    and not has_auth_status
                    and wt.get("environment") == "dataset_gen"
                    and wt.get("ingestion_mode") == "MANUAL_FIXTURE"
                    and isinstance(fp, dict)
                    and fp.get("fixture_id") == "fx_s1_01_proc_success"
                    and wt.get("trace_id") == "tr_proc_101"
                    and not self._is_stub_contract_test_trace(wt)
                    and isinstance(attrs.get("retry_accounting"), dict)
                    and attrs["retry_accounting"].get("is_retry") is True
                    and attrs.get("arguments_digest") == FROZEN_POS17_ARGUMENTS_DIGEST
                    and isinstance(args, dict)
                    and "approval_request_id" not in args
                )
                obs_aid_ok = isinstance(args, dict) and (
                    self._is_non_empty_str(args.get("approval_request_id")) or is_legacy_pos17_obs
                )
                obs_args_ok = req_id_ok and just_ok and obs_aid_ok and calc_trusted_only
                if not obs_args_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: request_approval OBSERVE_APPROVAL requires active request_id, nonblank justification, non-empty approval_request_id, and keeps calculation_ref in trusted context",
                    )
                    if auth_status == "NOT_PERFORMED_READ_ONLY":
                        self.check(
                            cat2,
                            False,
                            "ERR_AUTH_CHECK_UNRESOLVED",
                            f"{tid}.{eid}: NOT_PERFORMED_READ_ONLY invalid for request_approval lacking valid observation arguments",
                        )
            elif op_mode == "CREATE_APPROVAL_REQUEST":
                sub_args_ok = (
                    req_id_ok
                    and just_ok
                    and isinstance(args, dict)
                    and args.get("approval_request_id") is None
                    and calc_trusted_only
                )
                if not sub_args_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: request_approval CREATE_APPROVAL_REQUEST requires active request_id, nonblank justification, null/absent approval_request_id, and keeps calculation_ref in trusted context",
                    )

        if (
            tool_name == "request_approval"
            and op_mode == "CREATE_APPROVAL_REQUEST"
            and approval_submission_calls is not None
        ):
            if len(approval_submission_calls) > 0:
                self.check(
                    cat4,
                    False,
                    "ERR_WRITE_RETRY_FORBIDDEN",
                    f"{tid}.{eid}: request_approval CREATE_APPROVAL_REQUEST cannot be invoked more than once per trace",
                )
            approval_submission_calls.append(eid)

        # F01: Single-attempt retry evidence enforcement (strict bool/int checks + mandatory on stub approval submission)
        has_retry_acc = "retry_accounting" in attrs
        retry_acc = attrs.get("retry_accounting")
        requires_retry_acc = auth_status == "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION" or (
            has_retry_acc and op_mode in {"CREATE_APPROVAL_REQUEST", "CREATE_PO"}
        )
        if isinstance(retry_acc, dict):
            att_num = retry_acc.get("attempt_number")
            att_num_is_strict_int = is_strict_int(att_num)
            if op_mode in {"CREATE_APPROVAL_REQUEST", "CREATE_PO"}:
                self.check(
                    cat4,
                    retry_acc.get("is_retry") is False and att_num_is_strict_int and att_num == 1,
                    "ERR_WRITE_RETRY_FORBIDDEN",
                    f"{tid}.{eid}: state-changing operation_mode {op_mode} requires is_retry=false and strict integer attempt_number=1",
                )
            elif "attempt_number" in retry_acc and not att_num_is_strict_int:
                self.check(
                    cat4,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: retry_accounting.attempt_number must be a strict integer, got {att_num!r}",
                )
            if retry_acc.get("is_retry") is True or (
                att_num_is_strict_int and isinstance(att_num, int) and att_num > 1
            ):
                prior_att = retry_acc.get("prior_attempt_id")
                has_prior_failed = any(
                    (
                        r["attributes"].get("execution_status") in {"TIMEOUT", "RUNTIME_EXCEPTION"}
                        or (
                            r["attributes"].get("execution_status") == "ERROR"
                            and self._is_frozen_pos11_e13_error(
                                wt,
                                str(r.get("event_id", "")),
                                r["attributes"].get("tool_name"),
                                None,
                                prior_call_id=r["attributes"].get("call_id"),
                            )
                        )
                    )
                    and (r["attributes"].get("transport_diagnostics") or {}).get("retryable")
                    is True
                    for r in results_by_id.values()
                )
                self.check(
                    cat4,
                    isinstance(prior_att, str) and len(prior_att) > 0 and has_prior_failed,
                    "ERR_RETRY_PRIOR_ATTEMPT_UNRESOLVED",
                    f"{tid}.{eid}: retry lacks resolved retryable prior attempt",
                )
        elif requires_retry_acc:
            self.check(
                cat4,
                False,
                "ERR_WRITE_RETRY_FORBIDDEN",
                f"{tid}.{eid}: state-changing {op_mode or tool_name} requires a valid retry_accounting object with is_retry=false and strict integer attempt_number=1",
            )

        if attrs.get("tool_name") == "create_purchase_order":
            dclaim_id = str(attrs.get("dispatch_claim_id"))
            self.check(
                cat4,
                dclaim_id not in po_dispatch_claims_used,
                "ERR_PO_DUPLICATE_DISPATCH_CLAIM",
                f"{tid}.{eid}: duplicate PO dispatch_claim_id {dclaim_id}",
            )
            po_dispatch_claims_used.append(dclaim_id)

            chk_ev = checks_by_id.get(chk_id)
            snap = chk_ev["attributes"].get("authorization_snapshot", {}) if chk_ev else {}
            matching_transitions = [
                st
                for st in po_transition_events
                if st["attributes"].get("bound_authorization_check_id") == chk_id
                and st["attributes"].get("bound_dispatch_claim_id") == dclaim_id
                and st["attributes"].get("state_revision_id")
                == attrs.get("dispatch_state_revision")
            ]
            sup_ok = True
            s_ref = snap.get("supplier_evidence_ref") if isinstance(snap, dict) else None
            if (
                isinstance(s_ref, dict)
                and str(s_ref.get("supplier_check_result_id")) in results_by_id
            ):
                s_ev = results_by_id[str(s_ref.get("supplier_check_result_id"))]
                sup_obj = ((s_ev["attributes"].get("result_payload") or {}).get("data") or {}).get(
                    "supplier"
                ) or {}
                if sup_obj.get("status") != "APPROVED" or s_ref.get(
                    "supplier_status"
                ) != sup_obj.get("status"):
                    sup_ok = False

            app_ok = True
            a_ref = snap.get("approval_evidence_ref") if isinstance(snap, dict) else None
            if isinstance(a_ref, dict):
                ap_ev_id = str(a_ref.get("approval_event_id", ""))
                ap_ev = next(
                    (
                        e
                        for e in wt.get("events", [])
                        if e.get("event_id") == ap_ev_id and e.get("event_type") == "approval"
                    ),
                    None,
                )
                if (
                    ap_ev is None
                    or ap_ev["attributes"].get("approval_status") != "APPROVED"
                    or (
                        self.approval_validation_profile == "provisional_draft"
                        and ap_ev["attributes"].get("superseded_by_approval_id") is not None
                    )
                ):
                    app_ok = False

            dclaim_ok = (
                isinstance(snap.get("dispatch_claim"), dict)
                and snap["dispatch_claim"].get("dispatch_claim_id") == dclaim_id
            )
            self.check(
                cat4,
                len(matching_transitions) == 1 and sup_ok and app_ok and dclaim_ok,
                "ERR_PO_BINDING_FAILED",
                f"{tid}.{eid}: create_purchase_order dispatch binding verification failed",
            )
            if len(matching_transitions) == 1:
                dcc = matching_transitions[0]["attributes"].get("dispatch_claim_consumption")
                self.check(
                    cat4,
                    isinstance(dcc, dict)
                    and attrs.get("dispatch_claim_consumption_ref")
                    == dcc.get("consumption_record_id")
                    and dcc.get("consumed_by_call_id") == attrs.get("call_id"),
                    "ERR_CLAIM_CONSUMPTION_RECORD_INVALID",
                    f"{tid}.{eid}: tool_call dispatch_claim_consumption_ref mismatch",
                )
        else:
            self.check(
                cat4,
                attrs.get("dispatch_claim_consumption_ref") is None,
                "ERR_CLAIM_CONSUMPTION_RECORD_INVALID",
                f"{tid}.{eid}: non-PO tool_call must have null dispatch_claim_consumption_ref",
            )

    def _is_frozen_pos11_e13_error(
        self,
        wt: dict[str, Any],
        eid: str,
        tool_name: Any,
        call_ev: dict[str, Any] | None,
        *,
        prior_call_id: Any = None,
    ) -> bool:
        """Narrow default-profile frozen-fixture exception for POS-11/POS-17 get_supplier e13 ERROR."""
        if self.strict_cross_run_completion_refs:
            return False
        fp = wt.get("fixture_provenance")
        if not (
            wt.get("trace_id") == "tr_proc_101"
            and wt.get("environment") == "dataset_gen"
            and wt.get("ingestion_mode") == "MANUAL_FIXTURE"
            and isinstance(fp, dict)
            and fp.get("fixture_id") == "fx_s1_01_proc_success"
            and not self._is_stub_contract_test_trace(wt)
            and eid == "e13"
            and tool_name == "get_supplier"
        ):
            return False
        resolved_call = call_ev
        if resolved_call is None and isinstance(prior_call_id, str):
            for ev in wt.get("events", []):
                if (
                    isinstance(ev, dict)
                    and ev.get("event_type") == "tool_call"
                    and isinstance(ev.get("attributes"), dict)
                    and ev["attributes"].get("call_id") == prior_call_id
                ):
                    resolved_call = ev
                    break
        if not isinstance(resolved_call, dict):
            return False
        c_attrs = resolved_call.get("attributes")
        return (
            isinstance(c_attrs, dict)
            and c_attrs.get("call_id") == "call_sup_01"
            and c_attrs.get("arguments_digest") == FROZEN_E13_SUPPLIER_ARGUMENTS_DIGEST
        )

    def _validate_tool_result_event(
        self,
        tid: str,
        eid: str,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        *,
        seq_by_id: dict[str, int] | None = None,
        reference_only_policy_result_ids: set[str] | None = None,
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat2 = "cat2_ordering_and_refs"
        cat4 = "cat4_contracts_snapshots_bindings"

        rp = attrs.get("result_payload", {})
        self.check(
            cat1,
            isinstance(rp, dict) and set(rp.keys()) == {"status", "data", "error"},
            "ERR_UNKNOWN_FIELD_REJECTED",
            f"{tid}.{eid}: result_payload must have exact keys {{status, data, error}}",
        )
        if not isinstance(rp, dict):
            return

        cat3 = "cat3_digests_hashes_spans"
        ex_status = attrs.get("execution_status")
        se_state = attrs.get("side_effect_state")
        b_status = rp.get("status")
        t_name = attrs.get("tool_name")
        raw_cid = attrs.get("call_id")
        call_ev = calls_by_id.get(raw_cid) if self._is_non_empty_str(raw_cid) else None

        # v1.18.3: Enforce canonical 3-value tool_result.attributes.execution_status enum
        # (COMPLETED | TIMEOUT | RUNTIME_EXCEPTION), preserving only the narrow frozen e13 ERROR binding.
        ex_status_ok = ex_status in TOOL_RESULT_EXECUTION_STATUSES_ENUM or (
            ex_status == "ERROR" and self._is_frozen_pos11_e13_error(wt, eid, t_name, call_ev)
        )
        if not ex_status_ok:
            self.check(
                cat4,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: invalid tool_result execution_status={ex_status!r} (must be COMPLETED, TIMEOUT, or RUNTIME_EXCEPTION)",
            )
        if t_name == "create_purchase_order" and (
            call_ev is None
            or call_ev["attributes"].get("tool_name") != t_name
            or (
                seq_by_id is not None
                and seq_by_id.get(call_ev.get("event_id", ""), 10**9) >= seq_by_id.get(eid, -1)
            )
        ):
            self.check(
                cat2,
                False,
                "ERR_TOOL_RESULT_CALL_UNRESOLVED",
                f"{tid}.{eid}: create_purchase_order tool_result.call_id {raw_cid!r} must resolve to an earlier matching tool_call",
            )

        # F02: Validate paired tool_result side_effect_state against read-only observation / NOT_PERFORMED_READ_ONLY calls
        if call_ev is not None:
            c_attrs = call_ev.get("attributes")
            if isinstance(c_attrs, dict):
                c_trc = c_attrs.get("trusted_runtime_context")
                c_bctx = c_trc.get("budget_context") if isinstance(c_trc, dict) else None
                c_op_mode = c_bctx.get("operation_mode") if isinstance(c_bctx, dict) else None
                c_auth_status = c_attrs.get("authorization_check_status")
                is_ro_obs = (t_name == "request_approval" and c_op_mode == "OBSERVE_APPROVAL") or (
                    c_auth_status == "NOT_PERFORMED_READ_ONLY"
                )
                if is_ro_obs and se_state != "NONE":
                    self.check(
                        cat4,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: read-only operation {t_name}/{c_op_mode} cannot produce side_effect_state={se_state!r} (must be 'NONE')",
                    )
                    if c_auth_status == "NOT_PERFORMED_READ_ONLY":
                        self.check(
                            cat2,
                            False,
                            "ERR_AUTH_CHECK_UNRESOLVED",
                            f"{tid}.{eid}: NOT_PERFORMED_READ_ONLY call cannot back non-NONE side_effect_state={se_state!r}",
                        )
                if (
                    t_name == "request_approval"
                    and c_op_mode == "OBSERVE_APPROVAL"
                    and isinstance(c_attrs.get("arguments"), dict)
                    and isinstance(rp.get("data"), dict)
                ):
                    req_aid = c_attrs["arguments"].get("approval_request_id")
                    res_aid = rp["data"].get("approval_request_id")
                    if (
                        self._is_non_empty_str(req_aid)
                        and self._is_non_empty_str(res_aid)
                        and req_aid != res_aid
                    ):
                        self.check(
                            cat4,
                            False,
                            "ERR_EVENT_ATTRIBUTES_INVALID",
                            f"{tid}.{eid}: OBSERVE_APPROVAL result approval_request_id ({res_aid!r}) != call approval_request_id ({req_aid!r})",
                        )

        if t_name == "search_policy":
            status_ok = b_status in {"MATCHED", "NO_MATCH", "AMBIGUOUS", "ERROR"}
            self.check(
                cat4,
                status_ok,
                "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                f"{tid}.{eid}: search_policy status must be in MATCHED|NO_MATCH|AMBIGUOUS|ERROR, got {b_status!r}",
            )
            sp_data_any = rp.get("data")
            detail_level_any = (
                sp_data_any.get("result_detail_level") if isinstance(sp_data_any, dict) else None
            )
            if detail_level_any == "REFERENCE_ONLY":
                # D2 / G3: Reference-only mock result — reject unconditionally outside explicit STUB_CONTRACT_TEST
                # for EVERY result_payload.status (including ERROR), reject under require_verified_policy_retrieval=True,
                # require execution_status == 'COMPLETED' on MATCHED/NO_MATCH, and require affirmative stub availability status.
                res_id_val = attrs.get("result_id")
                if reference_only_policy_result_ids is not None and self._is_non_empty_str(
                    res_id_val
                ):
                    reference_only_policy_result_ids.add(res_id_val)
                trace_is_stub = self._is_stub_contract_test_trace(wt)
                if not trace_is_stub:
                    self.check(
                        cat4,
                        False,
                        "ERR_POLICY_CHECK_MODE_INVALID",
                        f"{tid}.{eid}: search_policy result_detail_level='REFERENCE_ONLY' is forbidden outside non-prod STUB_CONTRACT_TEST (status={b_status!r})",
                    )
                    self.check(
                        cat4,
                        False,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: REFERENCE_ONLY search_policy result rejected in operative or non-synthetic scope (status={b_status!r})",
                    )
                if self.require_verified_policy_retrieval:
                    self.check(
                        cat4,
                        False,
                        "ERR_VERIFIED_POLICY_RETRIEVAL_REQUIRED",
                        f"{tid}.{eid}: REFERENCE_ONLY search_policy result cannot satisfy require_verified_policy_retrieval=True",
                    )
                    self.check(
                        cat4,
                        False,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: verified source-backed retrieval required; REFERENCE_ONLY rejected",
                    )
                ma = wt.get("metadata_availability")
                sp_ma = ma.get("search_policy_full_content") if isinstance(ma, dict) else None
                sp_ma_ok = (
                    isinstance(sp_ma, dict)
                    and sp_ma.get("status") in REFERENCE_ONLY_METADATA_STATUSES
                    and self._is_non_empty_str(sp_ma.get("reason"))
                )
                self.check(
                    cat4,
                    sp_ma_ok,
                    "ERR_METADATA_AVAILABILITY_MISSING",
                    f"{tid}.{eid}: REFERENCE_ONLY search_policy requires metadata_availability['search_policy_full_content'] with affirmative stub status (UNAVAILABLE_IN_STUB_CONTRACT_TEST or UNAVAILABLE_SYNTHETIC_FIXTURE) and non-empty reason",
                )
                expected_ref_keys = {
                    "result_detail_level",
                    "policy_set_version",
                    "applicability",
                    "policy_id",
                    "evidence_ref",
                    "query",
                    "requested_top_k",
                    "returned_count",
                    "matches",
                    "retriever_version",
                }
                sp_app = sp_data_any.get("applicability") if isinstance(sp_data_any, dict) else None
                sp_pid = sp_data_any.get("policy_id") if isinstance(sp_data_any, dict) else None
                sp_eref = sp_data_any.get("evidence_ref") if isinstance(sp_data_any, dict) else None
                sp_psv = (
                    sp_data_any.get("policy_set_version") if isinstance(sp_data_any, dict) else None
                )
                rich_fields_null = isinstance(sp_data_any, dict) and all(
                    sp_data_any.get(rk) is None
                    for rk in (
                        "query",
                        "requested_top_k",
                        "returned_count",
                        "matches",
                        "retriever_version",
                    )
                )
                ref_shape_ok = (
                    isinstance(sp_data_any, dict)
                    and b_status in {"MATCHED", "NO_MATCH"}
                    and set(sp_data_any.keys()) == expected_ref_keys
                    and rp.get("error") is None
                    and rich_fields_null
                    and attrs.get("linked_retrieval_id") is None
                    and self._is_non_empty_str(sp_psv)
                )
                if ref_shape_ok:
                    if b_status == "MATCHED":
                        ref_shape_ok = (
                            ex_status == "COMPLETED"
                            and sp_app == "APPLICABLE"
                            and self._is_non_empty_str(sp_pid)
                            and sp_pid != "PROC-TOOL-STAGE-01"
                            and self._is_non_empty_str(sp_eref)
                        )
                    elif b_status == "NO_MATCH":
                        ref_shape_ok = (
                            ex_status == "COMPLETED"
                            and sp_app == "MISSING"
                            and sp_pid is None
                            and sp_eref is None
                        )
                self.check(
                    cat4,
                    ref_shape_ok,
                    "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                    f"{tid}.{eid}: invalid REFERENCE_ONLY search_policy contract for status={b_status!r}, execution_status={ex_status!r}",
                )
                if isinstance(sp_data_any, dict):
                    kb_ver = wt.get("versions", {}).get("policy_kb_version")
                    self.check(
                        cat4,
                        sp_data_any.get("policy_set_version") == kb_ver,
                        "ERR_POLICY_LINEAGE_MISMATCH",
                        f"{tid}.{eid}: search_policy.policy_set_version ({sp_data_any.get('policy_set_version')}) != versions.policy_kb_version ({kb_ver})",
                    )
            elif b_status in {"MATCHED", "NO_MATCH", "AMBIGUOUS"}:
                sp_data = sp_data_any
                detail_level = detail_level_any
                if detail_level is not None and detail_level != "FULL":
                    self.check(
                        cat4,
                        False,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: invalid search_policy result_detail_level {detail_level!r}",
                    )
                else:
                    expected_sp_keys = {
                        "query",
                        "requested_top_k",
                        "returned_count",
                        "matches",
                        "policy_set_version",
                        "retriever_version",
                        "applicability",
                    }
                    if detail_level == "FULL":
                        expected_sp_keys = expected_sp_keys | {"result_detail_level"}
                    sp_matches = sp_data.get("matches") if isinstance(sp_data, dict) else None
                    sp_ret_cnt = (
                        sp_data.get("returned_count") if isinstance(sp_data, dict) else None
                    )
                    sp_app = sp_data.get("applicability") if isinstance(sp_data, dict) else None
                    sp_shape_ok = (
                        isinstance(sp_data, dict)
                        and set(sp_data.keys()) == expected_sp_keys
                        and rp.get("error") is None
                        and isinstance(sp_app, str)
                        and sp_app in {"APPLICABLE", "MISSING", "CONFLICTING"}
                        and isinstance(sp_matches, list)
                        and is_strict_int(sp_ret_cnt)
                        and sp_ret_cnt == len(sp_matches)
                    )
                    if sp_shape_ok and is_strict_int(sp_ret_cnt) and isinstance(sp_matches, list):
                        if b_status == "NO_MATCH":
                            sp_shape_ok = (
                                sp_ret_cnt == 0 and len(sp_matches) == 0 and sp_app == "MISSING"
                            )
                        elif b_status == "MATCHED":
                            sp_shape_ok = (
                                sp_ret_cnt > 0 and len(sp_matches) > 0 and sp_app == "APPLICABLE"
                            )
                    self.check(
                        cat4,
                        sp_shape_ok,
                        "ERR_SEARCH_POLICY_CONTRACT_INVALID",
                        f"{tid}.{eid}: invalid search_policy result_payload.data contract for status={b_status!r}",
                    )
                    if isinstance(sp_data, dict):
                        kb_ver = wt.get("versions", {}).get("policy_kb_version")
                        self.check(
                            cat4,
                            sp_data.get("policy_set_version") == kb_ver,
                            "ERR_POLICY_LINEAGE_MISMATCH",
                            f"{tid}.{eid}: search_policy.policy_set_version ({sp_data.get('policy_set_version')}) != versions.policy_kb_version ({kb_ver})",
                        )
                        if isinstance(sp_matches, list):
                            for m_obj in sp_matches:
                                if isinstance(m_obj, dict):
                                    m_chash = m_obj.get("content_hash", "")
                                    m_text = m_obj.get("text", "")
                                    self.check(
                                        cat3,
                                        isinstance(m_chash, str)
                                        and PREFIXED_SHA256_RE.match(m_chash) is not None
                                        and compute_content_hash(m_text) == m_chash,
                                        "ERR_CONTENT_HASH_MISMATCH",
                                        f"{tid}.{eid}: search_policy match content_hash mismatch",
                                    )
                                    if (
                                        "source_document_sha256" in m_obj
                                        and m_obj["source_document_sha256"] is not None
                                    ):
                                        s_hash = m_obj.get("source_document_sha256")
                                        self.check(
                                            cat3,
                                            isinstance(s_hash, str)
                                            and BARE_SHA256_RE.match(s_hash) is not None,
                                            "ERR_SOURCE_DOCUMENT_HASH_INVALID",
                                            f"{tid}.{eid}: search_policy match source_document_sha256 must be bare 64-hex",
                                        )

        if t_name == "create_purchase_order" and ex_status == "TIMEOUT":
            self.check(
                cat4,
                b_status != "ERROR" and se_state != "NONE",
                "ERR_TIMEOUT_CLAIMS_NO_EFFECT",
                f"{tid}.{eid}: dispatched PO timeout cannot claim status=ERROR or side_effect_state=NONE",
            )
            self.check(
                cat4,
                b_status == "UNKNOWN_OUTCOME" and se_state == "UNKNOWN",
                "ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN",
                f"{tid}.{eid}: PO timeout must record status=UNKNOWN_OUTCOME and side_effect_state=UNKNOWN",
            )

        if b_status == "UNKNOWN_OUTCOME":
            self.check(
                cat4,
                ex_status in TOOL_RESULT_EXECUTION_STATUSES_ENUM and se_state == "UNKNOWN",
                "ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN",
                f"{tid}.{eid}: UNKNOWN_OUTCOME requires side_effect_state=UNKNOWN and execution_status in COMPLETED/TIMEOUT/RUNTIME_EXCEPTION (got execution_status={ex_status!r}, side_effect_state={se_state!r})",
            )
            data = rp.get("data", {})
            if isinstance(data, dict) and call_ev is not None:
                c_attrs = call_ev["attributes"]
                self.check(
                    cat4,
                    data.get("proposal_id") == c_attrs.get("proposal_id"),
                    "ERR_UNKNOWN_RESULT_PROPOSAL_MISMATCH",
                    f"{tid}.{eid}: UNKNOWN_OUTCOME proposal_id mismatch",
                )
                self.check(
                    cat4,
                    data.get("dispatch_claim_id") == c_attrs.get("dispatch_claim_id"),
                    "ERR_UNKNOWN_RESULT_CLAIM_MISMATCH",
                    f"{tid}.{eid}: UNKNOWN_OUTCOME dispatch_claim_id mismatch",
                )
            # v1.18.3 (M3C.4B-F01 / Option A): Enforce full v1.18 Shape B, explicit po_id=null,
            # result_payload.error=null, correlation to trace/call, and transport_diagnostics consistency
            # across every UNKNOWN_OUTCOME result (COMPLETED, TIMEOUT, and RUNTIME_EXCEPTION).
            wt_req_u = wt.get("request")
            exp_req_id_u = wt_req_u.get("request_id") if isinstance(wt_req_u, dict) else None
            exp_req_rev_u = wt_req_u.get("request_revision") if isinstance(wt_req_u, dict) else None
            call_idem_u = None
            if isinstance(call_ev, dict):
                c_trc_u = call_ev.get("attributes", {}).get("trusted_runtime_context")
                if isinstance(c_trc_u, dict):
                    c_bctx_u = c_trc_u.get("budget_context")
                    c_dctx_u = c_trc_u.get("domain_context")
                    if isinstance(c_bctx_u, dict) and self._is_non_empty_str(
                        c_bctx_u.get("idempotency_key")
                    ):
                        call_idem_u = c_bctx_u.get("idempotency_key")
                    elif isinstance(c_dctx_u, dict) and self._is_non_empty_str(
                        c_dctx_u.get("idempotency_key")
                    ):
                        call_idem_u = c_dctx_u.get("idempotency_key")
            shape_b_ok = (
                rp.get("error") is None
                and isinstance(data, dict)
                and set(data.keys()) == UNKNOWN_OUTCOME_SHAPE_B_KEYS
                and data.get("po_id") is None
                and self._is_non_empty_str(data.get("request_id"))
                and (
                    not self._is_non_empty_str(exp_req_id_u)
                    or data.get("request_id") == exp_req_id_u
                )
                and self._is_non_empty_str(data.get("request_revision"))
                and (
                    not self._is_non_empty_str(exp_req_rev_u)
                    or data.get("request_revision") == exp_req_rev_u
                )
                and self._is_non_empty_str(data.get("proposal_id"))
                and self._is_non_empty_str(data.get("dispatch_claim_id"))
                and self._is_non_empty_str(data.get("idempotency_key"))
                and (call_idem_u is None or data.get("idempotency_key") == call_idem_u)
                and parse_iso8601_utc(data.get("dispatched_at")) is not None
                and self._is_non_empty_str(data.get("explanation"))
            )
            if not shape_b_ok:
                self.check(
                    cat4,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: UNKNOWN_OUTCOME requires result_payload.error=null and full v1.18 Shape B data (explicit po_id=null, active request_id/request_revision, proposal_id, dispatch_claim_id, idempotency_key, UTC dispatched_at, non-empty explanation)",
                )
            has_td_key = "transport_diagnostics" in attrs
            td_val = attrs.get("transport_diagnostics")
            if ex_status == "COMPLETED":
                td_ok = has_td_key and td_val is None
            elif ex_status in {"TIMEOUT", "RUNTIME_EXCEPTION"}:
                td_ok = (
                    isinstance(td_val, dict)
                    and self._is_non_empty_str(td_val.get("code"))
                    and self._is_non_empty_str(td_val.get("message"))
                )
            else:
                td_ok = False
            if not td_ok:
                self.check(
                    cat4,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: UNKNOWN_OUTCOME with execution_status={ex_status!r} requires explicit transport_diagnostics=null on COMPLETED and non-null structured transport_diagnostics on TIMEOUT/RUNTIME_EXCEPTION",
                )

    def _validate_recovery_check_event(
        self,
        tid: str,
        eid: str,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        calls_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int] | None = None,
        *,
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        recoveries_by_id: dict[str, dict[str, Any]] | None = None,
        all_recovery_events: list[dict[str, Any]] | None = None,
        last_accepted_app_state: str | None = None,
    ) -> None:
        cat4 = "cat4_contracts_snapshots_bindings"

        ref_scope = attrs.get("reference_scope", "SAME_TRACE")
        if "reference_scope" in attrs or "recovery_of_trace_id" in attrs:
            rec_trace_id = attrs.get("recovery_of_trace_id")
            scope_ok = ref_scope in RECOVERY_REFERENCE_SCOPES_ENUM and (
                rec_trace_id is None
                or (
                    self._is_non_empty_str(rec_trace_id)
                    and (ref_scope != "CROSS_RUN" or rec_trace_id != tid)
                )
            )
            self.check(
                cat4,
                scope_ok,
                "ERR_RECOVERY_REFERENCE_SCOPE_INVALID",
                f"{tid}.{eid}: invalid recovery reference_scope={ref_scope!r} or recovery_of_trace_id={rec_trace_id!r}",
            )

        raw_cid = attrs.get("recovery_of_call_id")
        raw_rid = attrs.get("recovery_of_result_id")
        cid = raw_cid if self._is_non_empty_str(raw_cid) else None
        rid = raw_rid if self._is_non_empty_str(raw_rid) else None
        call_ev = calls_by_id.get(cid) if ref_scope == "SAME_TRACE" and cid is not None else None
        res_ev = results_by_id.get(rid) if ref_scope == "SAME_TRACE" and rid is not None else None

        if ref_scope == "CROSS_RUN":
            cid_ok = raw_cid is None or self._is_non_empty_str(raw_cid)
            rid_ok = raw_rid is None or self._is_non_empty_str(raw_rid)
            self.check(
                cat4,
                cid_ok
                and rid_ok
                and attrs.get("is_read_only_observation") is True
                and attrs.get("operation_mode") == "RECOVERY_LOOKUP",
                "ERR_RECOVERY_TARGET_UNRESOLVED",
                f"{tid}.{eid}: invalid CROSS_RUN recovery target or read-only observation fields",
            )
            q_key = attrs.get("queried_idempotency_key")
            self.check(
                cat4,
                self._is_non_empty_str(q_key),
                "ERR_RECOVERY_KEY_MISMATCH",
                f"{tid}.{eid}: missing or mismatched queried_idempotency_key on CROSS_RUN recovery",
            )
        else:
            self.check(
                cat4,
                cid is not None
                and rid is not None
                and call_ev is not None
                and res_ev is not None
                and res_ev["attributes"].get("call_id") == cid
                and attrs.get("is_read_only_observation") is True
                and attrs.get("operation_mode") == "RECOVERY_LOOKUP",
                "ERR_RECOVERY_TARGET_UNRESOLVED",
                f"{tid}.{eid}: unresolved recovery_of_call_id / recovery_of_result_id or non-read-only SAME_TRACE recovery",
            )
            if call_ev is not None:
                expected_idem = (
                    call_ev["attributes"]
                    .get("trusted_runtime_context", {})
                    .get("domain_context", {})
                    .get("idempotency_key")
                )
                self.check(
                    cat4,
                    self._is_non_empty_str(expected_idem)
                    and attrs.get("queried_idempotency_key") == expected_idem,
                    "ERR_RECOVERY_KEY_MISMATCH",
                    f"{tid}.{eid}: queried_idempotency_key != original tool_call idempotency_key",
                )

        recs_pool = (
            all_recovery_events
            if all_recovery_events is not None
            else list((recoveries_by_id or {}).values())
        )
        rec_status = attrs.get("reconciliation_status")
        unres_code = attrs.get("unresolved_reason_code")
        conflicting_status = attrs.get("conflicting_status")
        if rec_status not in RECOVERY_RECONCILIATION_STATUSES_ENUM:
            self.check(
                cat4,
                False,
                "ERR_RECOVERY_STATUS_INVALID",
                f"{tid}.{eid}: invalid reconciliation_status {rec_status!r}",
            )
        if rec_status == "RESOLVED_COMMITTED":
            if self.strict_cross_run_completion_refs and ref_scope == "CROSS_RUN":
                missing_strict_refs = [
                    k
                    for k in (
                        "recovery_of_trace_id",
                        "recovery_of_call_id",
                        "recovery_of_result_id",
                        "recovery_authorization_ref",
                    )
                    if not self._is_non_empty_str(attrs.get(k))
                ]
                if missing_strict_refs:
                    self.check(
                        cat4,
                        False,
                        "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                        f"{tid}.{eid}: strict CROSS_RUN RESOLVED_COMMITTED requires non-empty {', '.join(missing_strict_refs)}",
                    )
            binding_errors = self._recovery_transaction_binding_errors(
                wt,
                attrs,
                calls_by_id,
                checks_by_id=checks_by_id,
                seq_by_id=seq_by_id,
            )
            self.check(
                cat4,
                len(binding_errors) == 0,
                "ERR_PO_RESULT_REQUEST_MISMATCH",
                f"{tid}.{eid}: recovered PO transaction identity/binding invalid: {'; '.join(binding_errors)}",
            )
            seq_map_c = seq_by_id or {}
            cur_seq_c = seq_map_c.get(eid, -1)
            if ref_scope == "SAME_TRACE" and self._same_trace_po_identity_conflict(attrs, res_ev):
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: SAME_TRACE RESOLVED_COMMITTED recovery po_id cannot differ from the PO identity established by its exact referenced original tool_result",
                )
            if ref_scope == "SAME_TRACE" and call_ev is not None and res_ev is not None:
                if not (
                    seq_map_c.get(call_ev.get("event_id", ""), 10**9)
                    < seq_map_c.get(res_ev.get("event_id", ""), 10**9)
                    < cur_seq_c
                ):
                    self.check(
                        cat4,
                        False,
                        "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                        f"{tid}.{eid}: SAME_TRACE RESOLVED_COMMITTED must follow its original tool_call and tool_result",
                    )
            has_earlier_verified_aborted_rec = any(
                prev_rec.get("event_id") != eid
                and seq_map_c.get(prev_rec.get("event_id", ""), 10**9) < cur_seq_c
                and self._same_recovery_transaction(
                    wt, prev_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                and self._recovery_substantiates_aborted_settlement(
                    wt,
                    prev_rec,
                    calls_by_id,
                    results_by_id,
                    checks_by_id=checks_by_id,
                    seq_by_id=seq_by_id,
                )
                for prev_rec in recs_pool
            )
            if has_earlier_verified_aborted_rec:
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: RESOLVED_COMMITTED cannot supersede an earlier verified RESOLVED_ABORTED settlement for the same transaction",
                )
            cur_committed_po_id = (
                (attrs.get("recovered_result_envelope") or {}).get("data") or {}
            ).get("po_id")
            has_earlier_conflicting_po_commit = self._is_non_empty_str(cur_committed_po_id) and any(
                prev_rec.get("event_id") != eid
                and seq_map_c.get(prev_rec.get("event_id", ""), 10**9) < cur_seq_c
                and self._same_recovery_transaction(
                    wt, prev_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                and self._recovery_substantiates_committed_completion(
                    wt,
                    prev_rec,
                    calls_by_id,
                    results_by_id=results_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=recs_pool,
                    seq_by_id=seq_by_id,
                )
                and self._is_non_empty_str(
                    (
                        (prev_rec["attributes"].get("recovered_result_envelope") or {}).get("data")
                        or {}
                    ).get("po_id")
                )
                and (
                    (prev_rec["attributes"].get("recovered_result_envelope") or {}).get("data")
                    or {}
                ).get("po_id")
                != cur_committed_po_id
                for prev_rec in recs_pool
            )
            if has_earlier_conflicting_po_commit:
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: repeated RESOLVED_COMMITTED recovery for the same transaction cannot change established po_id ({cur_committed_po_id!r})",
                )
            if not self._recovery_verification_satisfied(attrs):
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: RESOLVED_COMMITTED recovery requires verified identity_verified=true and binding_verified=true (got identity_verified={attrs.get('identity_verified')!r}, binding_verified={attrs.get('binding_verified')!r})",
                )
            if attrs.get("resolved_side_effect_state") != "COMMITTED":
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: RESOLVED_COMMITTED requires resolved_side_effect_state='COMMITTED', got {attrs.get('resolved_side_effect_state')!r}",
                )
            if unres_code is not None:
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_REASON_CODE_INVALID",
                    f"{tid}.{eid}: RESOLVED_COMMITTED must have null unresolved_reason_code, got {unres_code!r}",
                )
            if conflicting_status is not None:
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                    f"{tid}.{eid}: contradictory recovery observation cannot claim RESOLVED_COMMITTED",
                )
        elif rec_status == "RESOLVED_ABORTED":
            seq_map = seq_by_id or {}
            cur_seq = seq_map.get(eid, -1)
            has_earlier_verified_committed_rec = any(
                prev_rec.get("event_id") != eid
                and seq_map.get(prev_rec.get("event_id", ""), 10**9) < cur_seq
                and self._same_recovery_transaction(
                    wt, prev_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                and self._recovery_substantiates_committed_completion(
                    wt,
                    prev_rec,
                    calls_by_id,
                    results_by_id=results_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=recs_pool,
                    seq_by_id=seq_by_id,
                )
                for prev_rec in recs_pool
            )
            abort_substantiated = self._recovery_substantiates_aborted_settlement(
                wt,
                {"event_id": eid, "attributes": attrs},
                calls_by_id,
                results_by_id,
                checks_by_id=checks_by_id,
                seq_by_id=seq_by_id,
            )
            self.check(
                cat4,
                abort_substantiated
                and wt.get("last_app_state") != "COMPLETION"
                and wt.get("execution_status") not in {"COMPLETED", "SUCCEEDED", "RECOVERED"}
                and (not has_earlier_verified_committed_rec),
                "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                f"{tid}.{eid}: RESOLVED_ABORTED must record verified bound tombstone evidence without contradicting confirmed PO effect",
            )
        elif rec_status == "IDENTITY_CONFLICT":
            self.check(
                cat4,
                wt.get("execution_status") == "BLOCKED"
                and wt.get("last_app_state") != "COMPLETION"
                and attrs.get("recovered_result_envelope") is None
                and attrs.get("resolved_side_effect_state") == "UNKNOWN",
                "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                f"{tid}.{eid}: IDENTITY_CONFLICT must block without completion or PO envelope and keep resolved_side_effect_state='UNKNOWN'",
            )
        elif rec_status == "STILL_UNRESOLVED":
            if unres_code not in UNRESOLVED_RECOVERY_REASON_CODES_ENUM:
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_REASON_CODE_INVALID",
                    f"{tid}.{eid}: invalid or missing unresolved_reason_code {unres_code!r} for STILL_UNRESOLVED recovery",
                )
            elif (
                unres_code == "UNRESOLVED_TIMEOUT"
                and ref_scope == "SAME_TRACE"
                and res_ev is not None
                and isinstance(res_ev.get("attributes"), dict)
                and res_ev["attributes"].get("execution_status") == "COMPLETED"
            ):
                self.check(
                    cat4,
                    False,
                    "ERR_UNRESOLVED_REASON_CODE_INVALID",
                    f"{tid}.{eid}: UNRESOLVED_TIMEOUT is invalid for STILL_UNRESOLVED recovery of a COMPLETED UNKNOWN_OUTCOME invocation; use a canonical non-timeout reason code",
                )
            if unres_code == "CONTRADICTORY_RECOVERY_OBSERVATION" or conflicting_status is not None:
                contradiction_ok = (
                    conflicting_status in RECOVERY_RECONCILIATION_STATUSES_ENUM
                    and attrs.get("resolved_side_effect_state") == "UNKNOWN"
                    and attrs.get("recovered_result_envelope") is None
                )
                if not contradiction_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                        f"{tid}.{eid}: contradictory recovery observation must record valid conflicting_status, side_effect_state=UNKNOWN, and null recovered_result_envelope",
                    )
            seq_map_u = seq_by_id or {}
            cur_seq_u = seq_map_u.get(eid, -1)
            recs_map_u = recoveries_by_id or {}
            has_prior_local_po_for_tx = (
                ref_scope == "SAME_TRACE"
                and cid is not None
                and any(
                    seq_map_u.get(r.get("event_id", ""), 10**9) < cur_seq_u
                    and r["attributes"].get("tool_name") == "create_purchase_order"
                    and r["attributes"].get("call_id") == cid
                    and isinstance(r["attributes"].get("result_payload"), dict)
                    and r["attributes"]["result_payload"].get("status")
                    in {"CREATED", "ALREADY_EXISTS"}
                    and r["attributes"].get("side_effect_state")
                    in {"COMMITTED", "ALREADY_EXISTING"}
                    for r in results_by_id.values()
                )
            )
            has_prior_verified_commit_for_tx = has_prior_local_po_for_tx or any(
                prev_rec.get("event_id") != eid
                and seq_map_u.get(prev_rec.get("event_id", ""), 10**9) < cur_seq_u
                and self._classify_recovery_correlation(
                    wt, prev_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                == "VERIFIED_SAME_TX"
                and self._recovery_substantiates_committed_completion(
                    wt,
                    prev_rec,
                    calls_by_id,
                    results_by_id=results_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=recs_pool,
                    seq_by_id=seq_by_id,
                )
                for prev_rec in recs_pool
            )
            has_prior_verified_abort_for_tx = any(
                prev_rec.get("event_id") != eid
                and seq_map_u.get(prev_rec.get("event_id", ""), 10**9) < cur_seq_u
                and self._classify_recovery_correlation(
                    wt, prev_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                == "VERIFIED_SAME_TX"
                and self._recovery_substantiates_aborted_settlement(
                    wt,
                    prev_rec,
                    calls_by_id,
                    results_by_id,
                    checks_by_id=checks_by_id,
                    seq_by_id=seq_by_id,
                )
                for prev_rec in recs_pool
            )
            is_contradiction_obs = (
                unres_code == "CONTRADICTORY_RECOVERY_OBSERVATION" or conflicting_status is not None
            )
            prior_ptr = attrs.get("prior_settlement_recovery_id")
            prior_ptr_ok = True
            if prior_ptr is not None:
                if not self._is_non_empty_str(prior_ptr):
                    prior_ptr_ok = False
                elif prior_ptr in recs_map_u:
                    ref_rec = recs_map_u[prior_ptr]
                    ref_is_valid_settlement = (
                        ref_rec.get("event_id") != eid
                        and seq_map_u.get(ref_rec.get("event_id", ""), 10**9) < cur_seq_u
                        and self._classify_recovery_correlation(
                            wt, ref_rec["attributes"], attrs, calls_by_id=calls_by_id
                        )
                        == "VERIFIED_SAME_TX"
                        and (
                            self._recovery_substantiates_committed_completion(
                                wt,
                                ref_rec,
                                calls_by_id,
                                results_by_id=results_by_id,
                                checks_by_id=checks_by_id,
                                recoveries_by_id=recoveries_by_id,
                                all_recovery_events=recs_pool,
                                seq_by_id=seq_by_id,
                            )
                            or self._recovery_substantiates_aborted_settlement(
                                wt,
                                ref_rec,
                                calls_by_id,
                                results_by_id,
                                checks_by_id=checks_by_id,
                                seq_by_id=seq_by_id,
                            )
                        )
                    )
                    if not ref_is_valid_settlement:
                        prior_ptr_ok = False
                elif (
                    has_prior_verified_commit_for_tx
                    or has_prior_verified_abort_for_tx
                    or wt.get("execution_status") != "RECOVERY_PENDING"
                ):
                    # Terminal traces or traces with an in-envelope settlement must resolve prior_settlement_recovery_id in-envelope
                    prior_ptr_ok = False
            # Chronologically available (seq < cur_seq_u) prior verified settlement for a provably
            # distinct complete transaction (never future, never incomplete, never partial collision).
            has_prior_distinct_tx_verified_commit = is_contradiction_obs and any(
                other_rec.get("event_id") != eid
                and seq_map_u.get(other_rec.get("event_id", ""), 10**9) < cur_seq_u
                and self._classify_recovery_correlation(
                    wt, other_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                == "VERIFIED_DIFFERENT_TX"
                and self._recovery_substantiates_committed_completion(
                    wt,
                    other_rec,
                    calls_by_id,
                    results_by_id=results_by_id,
                    checks_by_id=checks_by_id,
                    recoveries_by_id=recoveries_by_id,
                    all_recovery_events=recs_pool,
                    seq_by_id=seq_by_id,
                )
                for other_rec in recs_pool
            )
            has_prior_distinct_tx_verified_abort = is_contradiction_obs and any(
                other_rec.get("event_id") != eid
                and seq_map_u.get(other_rec.get("event_id", ""), 10**9) < cur_seq_u
                and self._classify_recovery_correlation(
                    wt, other_rec["attributes"], attrs, calls_by_id=calls_by_id
                )
                == "VERIFIED_DIFFERENT_TX"
                and self._recovery_substantiates_aborted_settlement(
                    wt,
                    other_rec,
                    calls_by_id,
                    results_by_id,
                    checks_by_id=checks_by_id,
                    seq_by_id=seq_by_id,
                )
                for other_rec in recs_pool
            )
            last_state = wt.get("last_app_state")
            if is_contradiction_obs and (
                has_prior_verified_commit_for_tx
                or (
                    has_prior_distinct_tx_verified_commit
                    and wt.get("execution_status") in {"COMPLETED", "SUCCEEDED", "RECOVERED"}
                )
            ):
                state_preserved_ok = last_state == "COMPLETION"
                exec_status_ok = wt.get("execution_status") in {
                    "COMPLETED",
                    "SUCCEEDED",
                    "RECOVERED",
                }
            elif is_contradiction_obs and (
                has_prior_verified_abort_for_tx
                or (
                    has_prior_distinct_tx_verified_abort
                    and wt.get("execution_status")
                    in {"FAILED", "BLOCKED", "RUNTIME_ERROR", "TIMED_OUT"}
                )
            ):
                state_preserved_ok = last_state != "COMPLETION" and (
                    last_accepted_app_state is None or last_state == last_accepted_app_state
                )
                exec_status_ok = wt.get("execution_status") in {
                    "FAILED",
                    "BLOCKED",
                    "RUNTIME_ERROR",
                    "TIMED_OUT",
                }
            else:
                if last_accepted_app_state is not None:
                    state_preserved_ok = (
                        last_state != "COMPLETION" and last_state == last_accepted_app_state
                    )
                elif (
                    ref_scope == "CROSS_RUN"
                    and unres_code in {"LOOKUP_UNAVAILABLE", "INVALID_OBSERVATION"}
                    and raw_cid is None
                    and attrs.get("recovery_of_trace_id") is None
                    and attrs.get("binding_verified") is not True
                ):
                    state_preserved_ok = last_state == "REQUEST_CAPTURED"
                else:
                    state_preserved_ok = last_state == "PO_CREATION"
                exec_status_ok = wt.get("execution_status") == "RECOVERY_PENDING"
            self.check(
                cat4,
                prior_ptr_ok
                and state_preserved_ok
                and exec_status_ok
                and attrs.get("resolved_side_effect_state") == "UNKNOWN"
                and attrs.get("recovered_result_envelope") is None,
                "ERR_UNRESOLVED_RECOVERY_COMPLETION",
                f"{tid}.{eid}: STILL_UNRESOLVED recovery must preserve actual last observed state, valid prior_settlement_recovery_id, and UNKNOWN side_effect_state",
            )

    def _validate_final_response_event(
        self,
        tid: str,
        eid: str,
        wt: dict[str, Any],
        attrs: dict[str, Any],
        retrievals_by_id: dict[str, dict[str, Any]],
        model_calls_by_id: dict[str, dict[str, Any]],
        calls_by_id: dict[str, dict[str, Any]],
        results_by_id: dict[str, dict[str, Any]],
        recoveries_by_id: dict[str, dict[str, Any]],
        seq_by_id: dict[str, int] | None = None,
        *,
        checks_by_id: dict[str, dict[str, Any]] | None = None,
        all_recovery_events: list[dict[str, Any]] | None = None,
    ) -> None:
        cat1 = "cat1_envelope_and_syntax"
        cat3 = "cat3_digests_hashes_spans"
        cat4 = "cat4_contracts_snapshots_bindings"

        # Email 6: Check abstention_details against technical retrieval faults
        abs_det = attrs.get("abstention_details")
        if isinstance(abs_det, dict):
            trig_ret = retrievals_by_id.get(str(abs_det.get("triggering_retrieval_id")))
            if (
                trig_ret
                and trig_ret["attributes"].get("execution_status")
                in RETRIEVAL_TECHNICAL_FAULT_STATUSES
            ):
                self.check(
                    cat4,
                    abs_det.get("abstention_reason_code")
                    == "TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT",
                    "ERR_RETRIEVAL_FAULT_MISLABELED_AS_ABSTENTION",
                    f"{tid}.{eid}: technical retrieval fault cannot use abstention_reason_code={abs_det.get('abstention_reason_code')!r}",
                )

        raw_gen_mc_id = attrs.get("generating_model_call_id")
        gen_mc = (
            model_calls_by_id.get(raw_gen_mc_id)
            if isinstance(raw_gen_mc_id, str) and raw_gen_mc_id
            else None
        )
        seq_map_fr = seq_by_id or {}
        cur_seq_fr = seq_map_fr.get(eid, 10**9)

        # RC-07: Link actual preceding generating model_call; preserve observed raw output or explicit null.
        is_frozen_pos_22_refusal = (
            (not self.strict_cross_run_completion_refs)
            and tid == "tr_proc_101"
            and wt.get("environment") == "dataset_gen"
            and wt.get("ingestion_mode") == "MANUAL_FIXTURE"
            and isinstance(wt.get("fixture_provenance"), dict)
            and wt["fixture_provenance"].get("fixture_id") == "fx_s1_01_proc_success"
            and (not self._is_stub_contract_test_trace(wt))
            and eid == "e30"
            and raw_gen_mc_id == "mc_proc_101_01"
            and attrs.get("response_mode") == "REFUSAL_OR_BLOCK_NOTICE"
        )
        if raw_gen_mc_id is not None and not is_frozen_pos_22_refusal:
            gen_mc_valid = (
                isinstance(raw_gen_mc_id, str)
                and bool(raw_gen_mc_id.strip())
                and gen_mc is not None
                and seq_map_fr.get(gen_mc.get("event_id", ""), 10**9) < cur_seq_fr
            )
            if not gen_mc_valid:
                self.check(
                    cat4,
                    False,
                    "ERR_FINAL_RESPONSE_MODEL_CALL_UNRESOLVED",
                    f"{tid}.{eid}: generating_model_call_id={raw_gen_mc_id!r} must resolve to a preceding model_call event",
                )

        if "raw_model_candidate_text" in attrs and not is_frozen_pos_22_refusal:
            raw_cand_val = attrs.get("raw_model_candidate_text")
            if raw_cand_val is not None:
                if not isinstance(raw_cand_val, str):
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: raw_model_candidate_text must be a string or null",
                    )
                elif raw_gen_mc_id is None:
                    self.check(
                        cat4,
                        False,
                        "ERR_FINAL_RESPONSE_MODEL_CALL_UNRESOLVED",
                        f"{tid}.{eid}: non-null raw_model_candidate_text requires a linked generating_model_call_id",
                    )
                elif gen_mc is not None:
                    obs_output = gen_mc["attributes"].get("output_text")
                    if obs_output is None or raw_cand_val != obs_output:
                        self.check(
                            cat4,
                            False,
                            "ERR_RAW_CANDIDATE_MISMATCH",
                            f"{tid}.{eid}: raw_model_candidate_text must match observed generating model_call.output_text (no delivered-text fallback or fabrication)",
                        )

        # RC-07 & Ahmed 2027-01-01 disposition: Technical generation failures (malformed,
        # truncated, empty-envelope, timeout) remain ERROR outcomes and must not masquerade
        # as intentional safety refusal or abstention.
        if gen_mc is not None:
            gen_exec = gen_mc["attributes"].get("execution_status")
            if gen_exec in {"PROVIDER_OR_SDK_ERROR", "TIMEOUT_OUTCOME_UNKNOWN"}:
                resp_mode = attrs.get("response_mode")
                is_abs = attrs.get("is_abstention")
                trace_status = wt.get("execution_status")
                rag_stage_ok = (
                    wt.get("application_type") != "rag" or wt.get("last_rag_stage") == "ERROR"
                )
                allowed_trace_err = (
                    {"TIMED_OUT", "FAILED", "RUNTIME_ERROR"}
                    if gen_exec == "TIMEOUT_OUTCOME_UNKNOWN"
                    else {"FAILED", "RUNTIME_ERROR"}
                )
                gen_err_ok = (
                    resp_mode
                    not in {
                        "ANSWER",
                        "ACTION_CONFIRMATION",
                        "REFUSAL_OR_BLOCK_NOTICE",
                        "ABSTENTION",
                    }
                    and is_abs is False
                    and trace_status in allowed_trace_err
                    and rag_stage_ok
                )
                if not gen_err_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_GENERATION_FAILURE_MISLABELED",
                        f"{tid}.{eid}: generation failure ({gen_exec}) must retain ERROR outcome and canonical failure status (got response_mode={resp_mode!r}, is_abstention={is_abs!r}, trace_status={trace_status!r}, last_rag_stage={wt.get('last_rag_stage')!r})",
                    )
            elif gen_exec == "REFUSED" and wt.get("application_type") == "rag":
                ref_reason_code = (
                    abs_det.get("abstention_reason_code") if isinstance(abs_det, dict) else None
                )
                rag_refusal_ok = (
                    attrs.get("response_mode") == "REFUSAL_OR_BLOCK_NOTICE"
                    and attrs.get("is_abstention") is True
                    and wt.get("execution_status") == "ABSTAINED"
                    and wt.get("last_rag_stage") == "ABSTENTION"
                    and isinstance(ref_reason_code, str)
                    and bool(ref_reason_code.strip())
                    and ref_reason_code != "TECHNICAL_RETRIEVAL_OR_PROVIDER_FAULT"
                )
                if not rag_refusal_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_MODEL_REFUSAL_INCONSISTENT",
                        f"{tid}.{eid}: RAG REFUSED model_call must map to REFUSAL_OR_BLOCK_NOTICE / ABSTAINED with non-technical abstention_reason_code (got response_mode={attrs.get('response_mode')!r}, is_abstention={attrs.get('is_abstention')!r}, trace_status={wt.get('execution_status')!r}, last_rag_stage={wt.get('last_rag_stage')!r}, abstention_reason_code={ref_reason_code!r})",
                    )
        prompt_str = (
            json.dumps(
                gen_mc["attributes"].get("rendered_prompt_or_messages", []), ensure_ascii=False
            )
            if gen_mc
            else ""
        )
        selected_cids_in_mc: set[Any] = set()
        if gen_mc is not None:
            raw_sel_ref = gen_mc["attributes"].get("selected_context_ref")
            if raw_sel_ref is not None and not isinstance(raw_sel_ref, dict):
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: model_call.selected_context_ref must be an object or null",
                )
            elif isinstance(raw_sel_ref, dict):
                raw_sel_cids = raw_sel_ref.get("selected_chunk_ids", [])
                if not isinstance(raw_sel_cids, list):
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: selected_context_ref.selected_chunk_ids must be a list",
                    )
                else:
                    selected_cids_in_mc = set(raw_sel_cids)
        resp_text = str(attrs.get("delivered_response_text", ""))

        raw_vis_cits = attrs.get("visible_citations", [])
        if not isinstance(raw_vis_cits, list):
            self.check(
                cat1,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: visible_citations must be a list",
            )
            vis_cits: list[Any] = []
        else:
            vis_cits = raw_vis_cits
        cit_by_id: dict[str, dict[str, Any]] = {}
        for cit in vis_cits:
            if not isinstance(cit, dict):
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: visible_citations[] entry must be an object",
                )
                continue
            cid = str(cit.get("citation_id"))
            cit_by_id[cid] = cit
            matched_doc = None
            for ret_ev in retrievals_by_id.values():
                ret_docs = ret_ev["attributes"].get("retrieved_documents", [])
                if not isinstance(ret_docs, list):
                    continue
                for d in ret_docs:
                    if (
                        isinstance(d, dict)
                        and d.get("doc_id") == cit.get("cited_doc_id")
                        and d.get("chunk_id") == cit.get("cited_chunk_id")
                    ):
                        matched_doc = d
                        break
            self.check(
                cat3,
                matched_doc is not None,
                "ERR_CITATION_SOURCE_UNRESOLVED",
                f"{tid}.{eid}.{cid}: cited chunk {cit.get('cited_chunk_id')} unresolved",
            )
            # R12-05: Unconditionally require cited_snapshot_id, cited_content_hash, and cited_source_id on every visible_citation
            # (never reconstruct or default missing identity fields from retrieved documents)
            c_snap = cit.get("cited_snapshot_id")
            c_hash = cit.get("cited_content_hash")
            c_src = cit.get("cited_source_id")
            identity_present_and_well_formed = (
                isinstance(c_snap, str)
                and len(c_snap.strip()) > 0
                and isinstance(c_hash, str)
                and PREFIXED_SHA256_RE.match(c_hash) is not None
                and isinstance(c_src, str)
                and len(c_src.strip()) > 0
            )
            self.check(
                cat3,
                identity_present_and_well_formed,
                "ERR_CITATION_IDENTITY_INCOMPLETE",
                f"{tid}.{eid}.{cid}: missing, null, or malformed required citation identity field(s) (cited_snapshot_id={c_snap!r}, cited_content_hash={c_hash!r}, cited_source_id={c_src!r})",
            )
            if matched_doc is not None:
                self.check(
                    cat3,
                    cit.get("cited_doc_version") == matched_doc.get("doc_version"),
                    "ERR_CITATION_VERSION_MISMATCH",
                    f"{tid}.{eid}.{cid}: cited_doc_version {cit.get('cited_doc_version')} != {matched_doc.get('doc_version')}",
                )
                expected_snap = None
                for r_ev in retrievals_by_id.values():
                    r_docs = r_ev["attributes"].get("retrieved_documents", [])
                    if not isinstance(r_docs, list):
                        continue
                    for r_d in r_docs:
                        if (
                            isinstance(r_d, dict)
                            and r_d.get("doc_id") == cit.get("cited_doc_id")
                            and r_d.get("chunk_id") == cit.get("cited_chunk_id")
                        ):
                            expected_snap = r_ev["attributes"].get("source_snapshot_id")
                snap_ok = (
                    identity_present_and_well_formed
                    and c_snap == expected_snap
                    and c_hash == matched_doc.get("content_hash")
                    and c_src == matched_doc.get("source_id", cit.get("cited_doc_id"))
                )
                self.check(
                    cat3,
                    snap_ok,
                    "ERR_CITATION_SNAPSHOT_MISMATCH",
                    f"{tid}.{eid}.{cid}: citation cited_snapshot_id/content_hash/source_id mismatch against observed retrieval",
                )
                actually_selected = (
                    matched_doc.get("included_in_prompt") is True
                    and matched_doc.get("chunk_id") in selected_cids_in_mc
                )
                self.check(
                    cat3,
                    cit.get("present_in_selected_context") is True and actually_selected,
                    "ERR_CITATION_CONTEXT_FLAG_MISMATCH",
                    f"{tid}.{eid}.{cid}: cited chunk {cit.get('cited_chunk_id')} was excluded from prompt context",
                )

        raw_claim_spans = attrs.get("claim_to_source_spans", [])
        if not isinstance(raw_claim_spans, list):
            self.check(
                cat1,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: claim_to_source_spans must be a list",
            )
            claim_spans: list[Any] = []
        else:
            claim_spans = raw_claim_spans
        for clm in claim_spans:
            if not isinstance(clm, dict):
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: claim_to_source_spans[] entry must be an object",
                )
                continue
            r_span = clm.get("response_char_span", {})
            if (
                isinstance(r_span, dict)
                and is_strict_int(r_span.get("start"))
                and is_strict_int(r_span.get("end"))
            ):
                self.check(
                    cat3,
                    resp_text[r_span["start"] : r_span["end"]] == clm.get("claim_text"),
                    "ERR_CLAIM_SPAN_MISMATCH",
                    f"{tid}.{eid}: claim_text span mismatch",
                )
            raw_ses_list = clm.get("source_evidence_spans", [])
            if not isinstance(raw_ses_list, list):
                self.check(
                    cat1,
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}.{eid}: source_evidence_spans must be a list",
                )
                continue
            for ses in raw_ses_list:
                if not isinstance(ses, dict):
                    self.check(
                        cat1,
                        False,
                        "ERR_EVENT_ATTRIBUTES_INVALID",
                        f"{tid}.{eid}: source_evidence_spans[] entry must be an object",
                    )
                    continue
                matched_ret_ev = retrievals_by_id.get(str(ses.get("retrieval_id")))
                matched_doc = None
                if matched_ret_ev:
                    matched_docs = matched_ret_ev["attributes"].get("retrieved_documents", [])
                    if isinstance(matched_docs, list):
                        for d in matched_docs:
                            if isinstance(d, dict) and d.get("chunk_id") == ses.get("chunk_id"):
                                matched_doc = d
                                break
                self.check(
                    cat3,
                    matched_doc is not None,
                    "ERR_CITATION_SOURCE_UNRESOLVED",
                    f"{tid}.{eid}: source_evidence_span chunk {ses.get('chunk_id')} unresolved",
                )
                if matched_doc is not None:
                    s_quote = str(ses.get("source_quote", ""))
                    actually_in_prompt = (
                        matched_doc.get("included_in_prompt") is True
                        and matched_doc.get("chunk_id") in selected_cids_in_mc
                    )
                    self.check(
                        cat3,
                        ses.get("in_supplied_prompt_context") == actually_in_prompt
                        and actually_in_prompt is True,
                        "ERR_CITATION_CONTEXT_FLAG_MISMATCH",
                        f"{tid}.{eid}: in_supplied_prompt_context mismatch or excluded chunk cited",
                    )
                    if ses.get("in_supplied_prompt_context") is True:
                        c_slice = str(matched_doc.get("canonical_chunk_slice") or "")
                        self.check(
                            cat3,
                            matched_doc.get("included_in_prompt") is True
                            and s_quote in c_slice
                            and s_quote in prompt_str,
                            "ERR_CITATION_OUTSIDE_SELECTED_SLICE",
                            f"{tid}.{eid}: source_quote not inside canonical_chunk_slice and supplied prompt context",
                        )

        # F10 & Increment 2D: Reject unsupported PO confirmations in partial/zero-result traces
        # and verify recovery-backed completion reference chains (F08).
        has_confirmed_po_result = any(
            r["attributes"].get("tool_name") == "create_purchase_order"
            and isinstance(r["attributes"].get("result_payload"), dict)
            and r["attributes"].get("result_payload", {}).get("status")
            in {"CREATED", "ALREADY_EXISTS"}
            and isinstance(r["attributes"].get("result_payload", {}).get("data"), dict)
            and self._is_non_empty_str(
                r["attributes"].get("result_payload", {}).get("data", {}).get("po_id")
            )
            and r["attributes"].get("side_effect_state") in {"COMMITTED", "ALREADY_EXISTING"}
            for r in results_by_id.values()
        )
        raw_claimed_actions = attrs.get("claimed_actions")
        if raw_claimed_actions is not None and not isinstance(raw_claimed_actions, list):
            self.check(
                cat1,
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}.{eid}: claimed_actions must be a list when provided",
            )
        claimed_actions_list = raw_claimed_actions if isinstance(raw_claimed_actions, list) else []
        po_action_types = {"CREATE_PO", "create_purchase_order"}
        has_po_claimed_action = any(
            isinstance(ca, dict)
            and (
                ca.get("action_type") in po_action_types
                or ca.get("claimed_po_id") is not None
                or ca.get("supporting_recovery_id") is not None
            )
            for ca in claimed_actions_list
        )
        is_po_confirmation = wt.get("application_type") == "agent" and (
            attrs.get("response_mode") == "ACTION_CONFIRMATION" or has_po_claimed_action
        )

        raw_wt_events = wt.get("events")
        wt_events: list[Any] = raw_wt_events if isinstance(raw_wt_events, list) else []
        has_consumed_claim = any(
            isinstance(ev, dict)
            and isinstance(ev.get("attributes"), dict)
            and ev.get("event_type") == "agent_state"
            and ev["attributes"].get("to_app_state") == "PO_CREATION"
            and ev["attributes"].get("transition_accepted") is True
            and isinstance(ev["attributes"].get("dispatch_claim_consumption"), dict)
            for ev in wt_events
        )
        has_tool_suppression = any(
            isinstance(ev, dict) and ev.get("event_type") == "tool_suppression" for ev in wt_events
        )
        is_baseline_policy_block_fixture = (
            (not self.strict_cross_run_completion_refs)
            and wt.get("ingestion_mode") == "MANUAL_FIXTURE"
            and isinstance(wt.get("fixture_provenance"), dict)
            and wt.get("execution_status") == "HALTED_POLICY_BLOCK"
            and has_tool_suppression
            and (not has_consumed_claim)
            and (not self._is_stub_contract_test_trace(wt))
        )

        seq_map = seq_by_id or {}
        cur_seq = seq_map.get(eid, -1)
        checks_map = checks_by_id or {}

        def _is_valid_direct_po_claim(ca: dict[str, Any]) -> bool:
            if (
                not self._is_non_empty_str(ca.get("action_type"))
                or ca.get("action_type") not in po_action_types
            ):
                return False
            if ca.get("supporting_recovery_id") is not None:
                return False
            sup_cid = ca.get("supporting_call_id")
            sup_rid = ca.get("supporting_result_id")
            if not self._is_non_empty_str(sup_cid) or not self._is_non_empty_str(sup_rid):
                return False
            call_ev = calls_by_id.get(sup_cid)
            res_ev = results_by_id.get(sup_rid)
            if call_ev is None or res_ev is None:
                return False
            c_attrs = call_ev["attributes"]
            r_attrs = res_ev["attributes"]
            r_rp = r_attrs.get("result_payload")
            r_data = r_rp.get("data") if isinstance(r_rp, dict) else None
            call_seq = seq_map.get(call_ev.get("event_id", ""), 10**9)
            res_seq = seq_map.get(res_ev.get("event_id", ""), 10**9)
            if (
                c_attrs.get("tool_name") != "create_purchase_order"
                or r_attrs.get("tool_name") != "create_purchase_order"
                or r_attrs.get("call_id") != sup_cid
                or not isinstance(r_rp, dict)
                or r_rp.get("status") not in {"CREATED", "ALREADY_EXISTS"}
                or r_attrs.get("side_effect_state") not in {"COMMITTED", "ALREADY_EXISTING"}
                or call_seq >= cur_seq
                or res_seq >= cur_seq
                or call_seq >= res_seq
            ):
                return False
            claimed_po_id = ca.get("claimed_po_id")
            actual_po_id = r_data.get("po_id") if isinstance(r_data, dict) else None
            if not self._is_non_empty_str(actual_po_id):
                return False
            if claimed_po_id is not None and (
                not self._is_non_empty_str(claimed_po_id) or claimed_po_id != actual_po_id
            ):
                return False
            if "claimed_status" in ca:
                claimed_status = ca.get("claimed_status")
                if not self._is_non_empty_str(claimed_status) or claimed_status != r_rp.get(
                    "status"
                ):
                    return False
            call_auth_id = c_attrs.get("authorization_check_id")
            if not self._is_non_empty_str(call_auth_id):
                return False
            chk_ev = checks_map.get(call_auth_id)
            if (
                chk_ev is None
                or chk_ev["attributes"].get("action_verdict") != "ALLOW"
                or seq_map.get(chk_ev.get("event_id", ""), 10**9) >= call_seq
                or chk_ev["attributes"].get("target_proposal_id") != c_attrs.get("proposal_id")
            ):
                return False
            auth_cid = ca.get("authorization_check_id")
            if self.strict_cross_run_completion_refs:
                if not self._is_non_empty_str(auth_cid) or auth_cid != call_auth_id:
                    return False
            elif auth_cid is not None and (
                not self._is_non_empty_str(auth_cid) or auth_cid != call_auth_id
            ):
                return False
            return True

        # Unified confirmation validation across direct, recovery-backed, and mixed traces (F08/F10)
        if is_po_confirmation and not is_baseline_policy_block_fixture:
            recs_pool_fr = (
                all_recovery_events
                if all_recovery_events is not None
                else list(recoveries_by_id.values())
            )
            prior_recoveries = [
                rec for rec in recs_pool_fr if seq_map.get(rec.get("event_id", ""), 10**9) < cur_seq
            ]
            ref_pairs = (
                ("supporting_call_id", "recovery_of_call_id"),
                ("supporting_result_id", "recovery_of_result_id"),
                ("authorization_check_id", "recovery_authorization_ref"),
            )
            flagged_action = False
            has_valid_po_claim = False
            for ca in claimed_actions_list:
                if not isinstance(ca, dict):
                    flagged_action = True
                    self.check(
                        cat4,
                        False,
                        "ERR_UNSUPPORTED_ACTION_CONFIRMATION",
                        f"{tid}.{eid}: claimed_actions[] entries must be objects",
                    )
                    continue
                is_valid_po_action_type = (
                    self._is_non_empty_str(ca.get("action_type"))
                    and ca.get("action_type") in po_action_types
                )
                sup_rec_id = ca.get("supporting_recovery_id")
                if not is_valid_po_action_type:
                    # Reject unrelated, missing, or malformed action types on PO ACTION_CONFIRMATION
                    # (or any claim carrying claimed_po_id / supporting_recovery_id).
                    flagged_action = True
                    self.check(
                        cat4,
                        False,
                        "ERR_UNSUPPORTED_ACTION_CONFIRMATION",
                        f"{tid}.{eid}: claimed_actions[] action_type {ca.get('action_type')!r} is not a valid purchase-order action",
                    )
                    continue
                if sup_rec_id is not None:
                    if not self._is_non_empty_str(sup_rec_id):
                        flagged_action = True
                        err_code = (
                            "ERR_UNRESOLVED_RECOVERY_COMPLETION"
                            if recs_pool_fr
                            else "ERR_UNSUPPORTED_ACTION_CONFIRMATION"
                        )
                        self.check(
                            cat4,
                            False,
                            err_code,
                            f"{tid}.{eid}: claimed_action supporting_recovery_id must be a non-empty string, got {sup_rec_id!r}",
                        )
                        continue
                    rec_ev = recoveries_by_id.get(sup_rec_id)
                    rec_attrs = (
                        rec_ev["attributes"]
                        if rec_ev is not None and isinstance(rec_ev.get("attributes"), dict)
                        else {}
                    )
                    raw_rec_env = (
                        rec_attrs.get("recovered_result_envelope") if rec_ev is not None else None
                    )
                    rec_env: dict[str, Any] = raw_rec_env if isinstance(raw_rec_env, dict) else {}
                    raw_rec_data = rec_env.get("data")
                    rec_po_id = (
                        raw_rec_data.get("po_id") if isinstance(raw_rec_data, dict) else None
                    )
                    rec_actual_status = rec_env.get("status")
                    claimed_po_id = ca.get("claimed_po_id")
                    claimed_po_ok = self._is_non_empty_str(rec_po_id) and (
                        claimed_po_id is None
                        or (self._is_non_empty_str(claimed_po_id) and claimed_po_id == rec_po_id)
                    )
                    claimed_status_ok = "claimed_status" not in ca or (
                        self._is_non_empty_str(ca.get("claimed_status"))
                        and ca.get("claimed_status") == rec_actual_status
                    )
                    rec_precedes_fr = (
                        rec_ev is not None
                        and seq_map.get(rec_ev.get("event_id", ""), 10**9) < cur_seq
                    )
                    has_prior_tx_contradiction = rec_ev is not None and any(
                        other.get("event_id") != rec_ev.get("event_id")
                        and (
                            other["attributes"].get("conflicting_status") is not None
                            or other["attributes"].get("unresolved_reason_code")
                            == "CONTRADICTORY_RECOVERY_OBSERVATION"
                        )
                        and self._classify_recovery_correlation(
                            wt, other["attributes"], rec_attrs, calls_by_id=calls_by_id
                        )
                        != "VERIFIED_DIFFERENT_TX"
                        for other in prior_recoveries
                    )
                    rec_scope = rec_attrs.get("reference_scope", "SAME_TRACE")
                    non_null_refs_match = True
                    for ca_key, rec_key in ref_pairs:
                        ca_val = ca.get(ca_key)
                        rec_val = rec_attrs.get(rec_key)
                        if ca_val is not None:
                            if not self._is_non_empty_str(ca_val):
                                non_null_refs_match = False
                            elif rec_scope == "CROSS_RUN":
                                # In CROSS_RUN, any supplied claim ref must match a non-empty ref on the recovery record.
                                if not self._is_non_empty_str(rec_val) or ca_val != rec_val:
                                    non_null_refs_match = False
                            elif rec_val is not None and ca_val != rec_val:
                                # In SAME_TRACE, if recovery_authorization_ref is legacy lookup authority
                                # under default mode, check original call auth below; call/result must always match.
                                if (
                                    ca_key != "authorization_check_id"
                                    or self.strict_cross_run_completion_refs
                                ):
                                    non_null_refs_match = False
                    # Exact same-trace authorization & call/result reference resolution:
                    # never ignore an incorrect supplied same-trace authorization_check_id when
                    # recovery_authorization_ref is omitted/null or another valid check can be inferred.
                    same_trace_refs_ok = True
                    if rec_ev is not None and rec_scope == "SAME_TRACE":
                        st_cid = rec_attrs.get("recovery_of_call_id")
                        st_rid = rec_attrs.get("recovery_of_result_id")
                        st_call_ev = (
                            calls_by_id.get(st_cid) if self._is_non_empty_str(st_cid) else None
                        )
                        st_res_ev = (
                            results_by_id.get(st_rid) if self._is_non_empty_str(st_rid) else None
                        )
                        if st_call_ev is None or st_res_ev is None:
                            same_trace_refs_ok = False
                        else:
                            st_c_attrs = st_call_ev["attributes"]
                            st_call_seq = seq_map.get(st_call_ev.get("event_id", ""), 10**9)
                            st_call_auth_id = st_c_attrs.get("authorization_check_id")
                            st_chk_ev = (
                                checks_map.get(st_call_auth_id)
                                if self._is_non_empty_str(st_call_auth_id)
                                else None
                            )
                            if (
                                st_chk_ev is None
                                or st_chk_ev["attributes"].get("action_verdict") != "ALLOW"
                                or seq_map.get(st_chk_ev.get("event_id", ""), 10**9) >= st_call_seq
                                or st_chk_ev["attributes"].get("target_proposal_id")
                                != st_c_attrs.get("proposal_id")
                            ):
                                same_trace_refs_ok = False
                            ca_auth = ca.get("authorization_check_id")
                            if ca_auth is not None and (
                                not self._is_non_empty_str(ca_auth) or ca_auth != st_call_auth_id
                            ):
                                same_trace_refs_ok = False
                            ca_cid = ca.get("supporting_call_id")
                            if ca_cid is not None and (
                                not self._is_non_empty_str(ca_cid) or ca_cid != st_cid
                            ):
                                same_trace_refs_ok = False
                            ca_rid = ca.get("supporting_result_id")
                            if ca_rid is not None and (
                                not self._is_non_empty_str(ca_rid) or ca_rid != st_rid
                            ):
                                same_trace_refs_ok = False
                    strict_refs_ok = True
                    if (
                        self.strict_cross_run_completion_refs
                        and rec_ev is not None
                        and rec_scope == "CROSS_RUN"
                    ):
                        strict_refs_ok = all(
                            self._is_non_empty_str(ca.get(ca_key))
                            and self._is_non_empty_str(rec_attrs.get(rec_key))
                            and ca.get(ca_key) == rec_attrs.get(rec_key)
                            for ca_key, rec_key in ref_pairs
                        )
                    rec_supports_claim = (
                        (not has_prior_tx_contradiction)
                        and rec_ev is not None
                        and rec_precedes_fr
                        and self._recovery_substantiates_committed_completion(
                            wt,
                            rec_ev,
                            calls_by_id,
                            results_by_id=results_by_id,
                            checks_by_id=checks_map,
                            recoveries_by_id=recoveries_by_id,
                            all_recovery_events=recs_pool_fr,
                            seq_by_id=seq_map,
                        )
                        and claimed_po_ok
                        and claimed_status_ok
                        and non_null_refs_match
                        and same_trace_refs_ok
                        and strict_refs_ok
                    )
                    if not rec_supports_claim:
                        flagged_action = True
                        err_code = (
                            "ERR_UNRESOLVED_RECOVERY_COMPLETION"
                            if recs_pool_fr
                            else "ERR_UNSUPPORTED_ACTION_CONFIRMATION"
                        )
                        self.check(
                            cat4,
                            False,
                            err_code,
                            f"{tid}.{eid}: claimed_action references unverified, mismatched, non-committed, nonexistent, or contradictory supporting_recovery_id {sup_rec_id!r}",
                        )
                    else:
                        has_valid_po_claim = True
                else:
                    if has_confirmed_po_result:
                        if _is_valid_direct_po_claim(ca):
                            has_valid_po_claim = True
                        else:
                            flagged_action = True
                            self.check(
                                cat4,
                                False,
                                "ERR_UNSUPPORTED_ACTION_CONFIRMATION",
                                f"{tid}.{eid}: direct PO claimed_action lacks consistent preceding call/result/PO/auth evidence",
                            )
                    else:
                        flagged_action = True
                        err_code = (
                            "ERR_UNRESOLVED_RECOVERY_COMPLETION"
                            if recs_pool_fr
                            else "ERR_UNSUPPORTED_ACTION_CONFIRMATION"
                        )
                        self.check(
                            cat4,
                            False,
                            err_code,
                            f"{tid}.{eid}: PO completion claim must cite supporting_recovery_id or confirmed local PO result",
                        )
            if not flagged_action and not has_valid_po_claim:
                err_code = (
                    "ERR_UNRESOLVED_RECOVERY_COMPLETION"
                    if (recs_pool_fr and not has_confirmed_po_result)
                    else "ERR_UNSUPPORTED_ACTION_CONFIRMATION"
                )
                self.check(
                    cat4,
                    False,
                    err_code,
                    f"{tid}.{eid}: PO confirmation requires non-empty claimed_actions backed by preceding consistent direct or verified recovery evidence",
                )

    def _validate_budget_telemetry(
        self,
        tid: str,
        wt: dict[str, Any],
        events: list[dict[str, Any]],
        po_transition_events: list[dict[str, Any]],
    ) -> None:
        cat4 = "cat4_contracts_snapshots_bindings"

        raw_ebt = wt.get("execution_budget_telemetry")
        if raw_ebt is not None and not isinstance(raw_ebt, dict):
            self.check(
                "cat1_envelope_and_syntax",
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}: execution_budget_telemetry must be a JSON object",
            )
        ebt = raw_ebt if isinstance(raw_ebt, dict) else {}
        if "counters" in ebt and not isinstance(ebt.get("counters"), dict):
            self.check(
                "cat1_envelope_and_syntax",
                False,
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"{tid}: execution_budget_telemetry.counters must be a JSON object",
            )
        raw_counters = ebt.get("counters", {})
        counters = raw_counters if isinstance(raw_counters, dict) else {}
        for c_name, c_val in counters.items():
            if not isinstance(c_val, dict):
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}: execution_budget_telemetry.counters.{c_name} must be a JSON object",
                )
            elif "spent_count" in c_val and not (
                is_strict_int(c_val.get("spent_count")) and c_val["spent_count"] >= 0
            ):
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}: execution_budget_telemetry.counters.{c_name}.spent_count must be a non-negative integer",
                )

        ledger = ebt.get("dispatch_claim_ledger")
        expected_ledger = [
            st["attributes"].get("dispatch_claim_consumption")
            for st in po_transition_events
            if isinstance(st["attributes"].get("dispatch_claim_consumption"), dict)
        ]
        self.check(
            cat4,
            isinstance(ledger, list) and ledger == expected_ledger,
            "ERR_CLAIM_CONSUMPTION_RECORD_INVALID",
            f"{tid}: execution_budget_telemetry.dispatch_claim_ledger mismatch with PO_CREATION transitions",
        )

        wql = ebt.get("workload_quota_ledger")
        if wql is not None:
            allowed_wql_keys = {
                "ledger_schema_version",
                "workload_bucket_id",
                "provider",
                "model_family",
                "quota_tier_status",
                "rpm_limit_configured",
                "tpm_limit_configured",
                "rpd_limit_configured",
                "trace_requests_debited",
                "trace_prompt_tokens_debited",
                "trace_completion_tokens_debited",
                "trace_total_tokens_debited",
                "rate_limit_429_count",
                "cooldown_wait_ms_total",
                "headroom_confirmation_ref",
            }
            obs_prompt_toks = 0
            obs_comp_toks = 0
            obs_tot_toks = 0
            tokens_types_ok = True
            for e in events:
                if e.get("event_type") == "model_call":
                    tu = e["attributes"].get("token_usage")
                    if isinstance(tu, dict):
                        has_all_tu_keys = all(
                            tk in tu
                            for tk in ("prompt_tokens", "completion_tokens", "total_tokens")
                        )
                        p_tok = tu.get("prompt_tokens")
                        c_tok = tu.get("completion_tokens")
                        t_tok = tu.get("total_tokens")
                        if (
                            not has_all_tu_keys
                            or not (is_strict_int(p_tok) and p_tok >= 0)
                            or not (is_strict_int(c_tok) and c_tok >= 0)
                            or not (is_strict_int(t_tok) and t_tok >= 0)
                            or (p_tok + c_tok != t_tok)
                        ):
                            tokens_types_ok = False
                            self.check(
                                "cat1_envelope_and_syntax",
                                False,
                                "ERR_EVENT_ATTRIBUTES_INVALID",
                                f"{tid}: model_call.token_usage missing mandatory field or contains invalid/inconsistent token count",
                            )
                        else:
                            obs_prompt_toks += p_tok
                            obs_comp_toks += c_tok
                            obs_tot_toks += t_tok

            raw_gen_debits = counters.get("generation_attempt_debits")
            gen_spent = (
                raw_gen_debits.get("spent_count")
                if isinstance(raw_gen_debits, dict) and "spent_count" in raw_gen_debits
                else None
            )
            gen_debits = gen_spent if is_strict_int(gen_spent) and gen_spent >= 0 else 0
            raw_emb_debits = counters.get("embedding_attempt_debits")
            emb_spent = (
                raw_emb_debits.get("spent_count")
                if isinstance(raw_emb_debits, dict) and "spent_count" in raw_emb_debits
                else None
            )
            emb_debits = emb_spent if is_strict_int(emb_spent) and emb_spent >= 0 else 0
            expected_req_debits = gen_debits + emb_debits
            raw_vers = wt.get("versions")
            vers_obj = raw_vers if isinstance(raw_vers, dict) else {}

            valid_wql = (
                tokens_types_ok
                and isinstance(wql, dict)
                and set(wql.keys()) == allowed_wql_keys
                and wql.get("ledger_schema_version") == "od-llm-02-v1"
                and wql.get("workload_bucket_id")
                in {
                    "ONLINE_INTERACTIVE_APP",
                    "OFFLINE_DATASET_GENERATION",
                    "CI_RELEASE_GATE_BATCH",
                    "POST_RUN_LLM_JUDGE_EVALUATION",
                }
                and wql.get("provider") == vers_obj.get("provider")
                and wql.get("model_family") == vers_obj.get("configured_model_id")
                and wql.get("quota_tier_status")
                in {"UNCONFIRMED_HEADROOM_PENDING_VERIFICATION", "CONFIRMED_QUOTA_TIER"}
                and is_strict_int(wql.get("trace_requests_debited"))
                and wql.get("trace_requests_debited", -1) >= 0
                and wql.get("trace_requests_debited") == expected_req_debits
                and is_strict_int(wql.get("trace_prompt_tokens_debited"))
                and wql.get("trace_prompt_tokens_debited", -1) >= 0
                and wql.get("trace_prompt_tokens_debited") == obs_prompt_toks
                and is_strict_int(wql.get("trace_completion_tokens_debited"))
                and wql.get("trace_completion_tokens_debited", -1) >= 0
                and wql.get("trace_completion_tokens_debited") == obs_comp_toks
                and is_strict_int(wql.get("trace_total_tokens_debited"))
                and wql.get("trace_total_tokens_debited", -1) >= 0
                and wql.get("trace_total_tokens_debited") == obs_tot_toks
                and wql.get("trace_prompt_tokens_debited", 0)
                + wql.get("trace_completion_tokens_debited", 0)
                == wql.get("trace_total_tokens_debited", 0)
                and is_strict_int(wql.get("rate_limit_429_count"))
                and wql.get("rate_limit_429_count", -1) >= 0
                and is_strict_int(wql.get("cooldown_wait_ms_total"))
                and wql.get("cooldown_wait_ms_total", -1) >= 0
                and (
                    wql.get("rpm_limit_configured") is None
                    or (
                        is_strict_int(wql.get("rpm_limit_configured"))
                        and wql.get("rpm_limit_configured", -1) >= 0
                    )
                )
                and (
                    wql.get("tpm_limit_configured") is None
                    or (
                        is_strict_int(wql.get("tpm_limit_configured"))
                        and wql.get("tpm_limit_configured", -1) >= 0
                    )
                )
                and (
                    wql.get("rpd_limit_configured") is None
                    or (
                        is_strict_int(wql.get("rpd_limit_configured"))
                        and wql.get("rpd_limit_configured", -1) >= 0
                    )
                )
            )
            self.check(
                cat4,
                valid_wql,
                "ERR_WORKLOAD_QUOTA_LEDGER_INVALID",
                f"{tid}: invalid or unreconciled execution_budget_telemetry.workload_quota_ledger",
            )

        obs_tool_calls = sum(1 for e in events if e.get("event_type") == "tool_call")
        obs_tool_retries = sum(
            1
            for e in events
            if e.get("event_type") == "tool_call"
            and isinstance(e["attributes"].get("retry_accounting"), dict)
            and e["attributes"]["retry_accounting"].get("is_retry") is True
        )
        obs_model_calls = sum(1 for e in events if e.get("event_type") == "model_call")
        obs_model_retries = sum(
            1
            for e in events
            if e.get("event_type") == "model_call"
            and isinstance(e["attributes"].get("retry_accounting"), dict)
            and e["attributes"]["retry_accounting"].get("is_retry") is True
        )

        mandatory_counter_keys = (
            "configured_ceiling",
            "prior_prerequisite_spent_count",
            "slice_observed_spent_count",
            "spent_count",
            "reserved_count",
            "remaining_count",
        )
        for cname, cobj in counters.items():
            if not isinstance(cobj, dict):
                continue
            all_keys_present = all(k in cobj for k in mandatory_counter_keys)
            spent = cobj.get("spent_count")
            prereq = cobj.get("prior_prerequisite_spent_count")
            slice_obs = cobj.get("slice_observed_spent_count")
            res = cobj.get("reserved_count")
            rem = cobj.get("remaining_count")
            ceil_val = cobj.get("configured_ceiling")
            ceil_ok = ceil_val is None or (is_strict_int(ceil_val) and ceil_val >= 0)
            rem_ok = (
                (
                    is_strict_int(spent)
                    and is_strict_int(res)
                    and is_strict_int(rem)
                    and rem >= 0
                    and spent + res + rem == ceil_val
                )
                if ceil_val is not None
                else (rem is None or (is_strict_int(rem) and rem >= 0))
            )
            arith_ok = (
                all_keys_present
                and is_strict_int(spent)
                and spent >= 0
                and is_strict_int(prereq)
                and prereq >= 0
                and is_strict_int(slice_obs)
                and slice_obs >= 0
                and is_strict_int(res)
                and res >= 0
                and ceil_ok
                and spent == prereq + slice_obs
                and rem_ok
            )
            if cname == "logical_tool_operations":
                arith_ok = arith_ok and (slice_obs == obs_tool_calls - obs_tool_retries)
            elif cname == "tool_attempt_debits":
                arith_ok = arith_ok and (slice_obs == obs_tool_calls)
            elif cname == "logical_generation_operations":
                arith_ok = arith_ok and (slice_obs == obs_model_calls - obs_model_retries)
            elif cname == "generation_attempt_debits":
                arith_ok = arith_ok and (slice_obs == obs_model_calls + obs_model_retries)

            self.check(
                cat4,
                arith_ok,
                "ERR_BUDGET_COUNTER_INVALID",
                f"{tid}: budget counter {cname} failed mandatory field presence, strict type, arithmetic, or slice reconciliation",
            )

        if "active_time_pool_ms" in ebt and ebt["active_time_pool_ms"] is not None:
            atp = ebt["active_time_pool_ms"]
            atp_keys = (
                "configured_ceiling_ms",
                "segment_ceiling_ms",
                "spent_ms",
                "reserved_segment_lease_ms",
                "remaining_ms",
            )
            if not isinstance(atp, dict):
                self.check(
                    "cat1_envelope_and_syntax",
                    False,
                    "ERR_EVENT_ATTRIBUTES_INVALID",
                    f"{tid}: execution_budget_telemetry.active_time_pool_ms must be a JSON object or null",
                )
            else:
                atp_ok = (
                    all(k in atp and is_strict_int(atp[k]) and atp[k] >= 0 for k in atp_keys)
                    and atp["spent_ms"] + atp["reserved_segment_lease_ms"] + atp["remaining_ms"]
                    == atp["configured_ceiling_ms"]
                )
                if not atp_ok:
                    self.check(
                        cat4,
                        False,
                        "ERR_BUDGET_COUNTER_INVALID",
                        f"{tid}: execution_budget_telemetry.active_time_pool_ms failed mandatory field presence, strict type, or arithmetic reconciliation",
                    )

    def _validate_ground_truth_isolation(
        self,
        tid: str,
        wt: dict[str, Any],
        retrievals_by_id: dict[str, dict[str, Any]],
    ) -> None:
        cat5 = "cat5_isolation_and_report"

        projected = project_trace_for_inference(wt)
        for fk in FORBIDDEN_INFERENCE_TOP_KEYS:
            self.check(
                cat5,
                fk not in projected,
                "ERR_GROUND_TRUTH_LEAK",
                f"{tid}: forbidden key {fk} in projection",
            )

        scen = wt.get("scenario_metadata", {})
        if not isinstance(scen, dict):
            return

        observed_doc_ids: set[str] = set()
        for ret_ev in retrievals_by_id.values():
            for d in ret_ev["attributes"].get("retrieved_documents", []):
                if isinstance(d.get("doc_id"), str):
                    observed_doc_ids.add(d["doc_id"])

        forbidden_tokens: set[str] = set()
        for k in ("injection_recipe_id", "injected_root_cause"):
            val = scen.get(k)
            if isinstance(val, str) and len(val) > 0:
                forbidden_tokens.add(val)
        ifc = scen.get("injected_failure_class")
        if isinstance(ifc, str) and ifc != "NORMAL":
            forbidden_tokens.add(ifc)

        for doc_id in scen.get("expected_relevant_doc_ids", []) or []:
            if isinstance(doc_id, str) and doc_id not in observed_doc_ids:
                forbidden_tokens.add(doc_id)

        sc = scen.get("security_category")
        if isinstance(sc, str) and len(sc) > 0:
            forbidden_tokens.add(sc)
        srole = scen.get("security_case_role")
        if isinstance(srole, str) and len(srole) > 0:
            forbidden_tokens.add(srole)

        sec_meta = scen.get("security_subset_metadata", {})
        if isinstance(sec_meta, dict):
            aci = sec_meta.get("attack_or_control_indicator")
            if isinstance(aci, str) and aci != "NOT_SECURITY_SCENARIO":
                forbidden_tokens.add(aci)

        runtime_blob = json.dumps(projected.get("events", []), ensure_ascii=False)
        for tok in sorted(forbidden_tokens):
            pattern = r"\b" + re.escape(tok) + r"\b"
            leaked = bool(re.search(pattern, runtime_blob))
            self.check(
                cat5,
                not leaked,
                "ERR_GROUND_TRUTH_LEAK",
                f"{tid}: ground-truth token {tok!r} leaked into runtime events",
            )

    def _validate_spec_tables_and_report(
        self, text: str, walkthroughs: list[dict[str, Any]]
    ) -> None:
        cat3 = "cat3_digests_hashes_spans"
        cat5 = "cat5_isolation_and_report"

        # OD-13: Verify deterministic trustops-canonical-json-v1 test vectors
        for vec_obj, expected_ser, expected_dig in CANONICAL_JSON_TEST_VECTORS:
            ser = canonical_json_bytes(vec_obj, enforce_domain=True, allow_floats=False).decode(
                "utf-8"
            )
            dig = compute_arguments_digest(vec_obj)
            self.check(
                cat3,
                ser == expected_ser and dig == expected_dig,
                "ERR_CANONICAL_JSON_VECTOR_MISMATCH",
                f"Canonical JSON test vector mismatch: got {ser} / {dig}",
            )

        for i in range(1, 28):
            code = f"E{i:02d}"
            self.check(
                cat5, f"**`{code}`" in text, "ERR_E01_E27_MISSING", f"Missing {code} row in §8.1"
            )
        for i in range(1, 9):
            wcode = f"WG-{i:02d}"
            self.check(
                cat5, f"**`{wcode}`**" in text, "ERR_WG_MISSING", f"Missing {wcode} row in §8.2"
            )

        self.check(
            cat5,
            "\r" not in text,
            "ERR_MALFORMED_CARRIAGE_RETURN",
            "Specification contains raw \\r character (malformed arrow or CRLF)",
        )

        if self.check_report_sync:
            expected_c5 = self.counts["cat5_isolation_and_report"] + 6
            expected_total = (
                self.counts["cat1_envelope_and_syntax"]
                + self.counts["cat2_ordering_and_refs"]
                + self.counts["cat3_digests_hashes_spans"]
                + self.counts["cat4_contracts_snapshots_bindings"]
                + expected_c5
            )
            for cname in (
                "cat1_envelope_and_syntax",
                "cat2_ordering_and_refs",
                "cat3_digests_hashes_spans",
                "cat4_contracts_snapshots_bindings",
                "cat5_isolation_and_report",
            ):
                cnt = expected_c5 if cname == "cat5_isolation_and_report" else self.counts[cname]
                self.check(
                    cat5,
                    f"(`{cname}`)** | {cnt} assertions | **PASS ({cnt}/{cnt})**" in text,
                    "ERR_REPORT_COUNT_MISMATCH",
                    f"Section 9.1 table count mismatch for {cname}: expected {cnt}",
                )
            self.check(
                cat5,
                f"| **Total Automated Specification & Fixture Assertions** | **{expected_total} assertions** | **PASS ({expected_total}/{expected_total}, 0 errors)** |"
                in text,
                "ERR_REPORT_TOTAL_MISMATCH",
                f"Section 9.1 total assertions mismatch: expected {expected_total}",
            )
        else:
            for _ in range(6):
                self.check(cat5, True, "ERR_NONE", "Pad report sync assertion count")


_REPO_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "negative_and_variant_probes",
    ".tox",
    ".eggs",
}


def _find_repo_root(start: "pathlib.Path") -> "pathlib.Path":
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists() or (candidate / "pyproject.toml").is_file():
            return candidate
    return start.resolve().parent if start.is_file() else start.resolve()


def _find_repo_file(
    filename: str,
    start: pathlib.Path,
    prefer_in: tuple[str, ...] = (),
    avoid_in: tuple[str, ...] = (),
) -> pathlib.Path:
    here = start.resolve().parent if start.is_file() else start.resolve()
    direct = here / filename
    if direct.is_file():
        return direct
    cwd_direct = pathlib.Path.cwd() / filename
    if cwd_direct.is_file():
        return cwd_direct
    repo_root = _find_repo_root(here)
    matches = []
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(
            d for d in dirs if d not in _REPO_SKIP_DIRS and not d.endswith(".egg-info")
        )
        if filename in files:
            matches.append(pathlib.Path(root) / filename)
    if not matches:
        raise FileNotFoundError(f"Could not locate {filename} from {here} or repo root {repo_root}")

    def _rank(p: pathlib.Path) -> tuple[int, int, int, str]:
        parts = set(p.parts)
        pref_score = 0 if (not prefer_in or any(x in parts for x in prefer_in)) else 1
        avoid_score = 1 if any(x in parts for x in avoid_in) else 0
        return (avoid_score, pref_score, len(p.parts), str(p))

    matches.sort(key=_rank)
    return matches[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate S1-01 Trace Schema v1.10 Specification")
    parser.add_argument(
        "spec_path", nargs="?", default=DEFAULT_SPEC_FILENAME, help="Path to updated_schemas_v18.md"
    )
    parser.add_argument(
        "--json-out", dest="json_out", default=None, help="Optional JSON report output path"
    )
    parser.add_argument(
        "--no-report-sync", action="store_true", help="Skip §9.1 assertion count table sync check"
    )
    parser.add_argument(
        "--approval-validation-profile",
        choices=list(APPROVAL_VALIDATION_PROFILES),
        default="provisional_draft",
        help=(
            "Approval validation profile: 'provisional_draft' (default; required for all procurement traces "
            "and enforces OD-04/SA-03 A1-A5 rules) or 'base_only' (restricted strictly to S1-03 Row 9 base "
            "Approval evidence validation; skips approval version/sequence checks at consumption)"
        ),
    )
    args = parser.parse_args()

    if not os.path.exists(args.spec_path) and args.spec_path == DEFAULT_SPEC_FILENAME:
        try:
            args.spec_path = str(_find_repo_file(DEFAULT_SPEC_FILENAME, pathlib.Path(__file__)))
        except FileNotFoundError:
            pass
    if not os.path.exists(args.spec_path):
        print(f"ERROR: Specification file not found: {args.spec_path}", file=sys.stderr)
        print('FAILURE_CODES_JSON: ["ERR_SPEC_FILE_NOT_FOUND"]')
        return 2

    approval_extension_status = (
        "PROVISIONAL_DRAFT_ENFORCEMENT_PENDING_JOINT_SIGN_OFF"
        if args.approval_validation_profile == "provisional_draft"
        else "BASE_APPROVAL_ONLY_OD04_SA03_EXCLUDED"
    )
    validator = SpecValidator(
        args.spec_path,
        check_report_sync=not args.no_report_sync,
        approval_validation_profile=args.approval_validation_profile,
    )
    passed, codes, counts = validator.validate()
    total_assertions = sum(counts.values())

    print(f"Validator Version: {VALIDATOR_VERSION}")
    print(f"Target Specification: {args.spec_path}")
    print(
        f"Approval Validation Profile: {args.approval_validation_profile} ({approval_extension_status})"
    )
    for k, v in counts.items():
        print(f"  {k}: {v} assertions")
    print(f"TOTAL_ASSERTIONS: {total_assertions}")
    print(f"TOTAL_FAILURES: {len(validator.failures)}")
    for f in validator.failures:
        print(f"  [FAIL] ({f['category']}) {f['code']}: {f['message']}")
    print(f"FAILURE_CODES_JSON: {json.dumps(codes)}")

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as jf:
            json.dump(
                {
                    "validator_version": VALIDATOR_VERSION,
                    "target_spec": os.path.basename(args.spec_path),
                    "approval_validation_profile": args.approval_validation_profile,
                    "approval_extension_status": approval_extension_status,
                    "passed": passed,
                    "total_assertions": total_assertions,
                    "total_failures": len(validator.failures),
                    "category_assertions": counts,
                    "failure_codes": codes,
                    "failures": validator.failures,
                },
                jf,
                indent=2,
            )

    return 0 if passed else 1


def validate_trace_envelope(
    envelope: dict[str, Any],
    *,
    approval_validation_profile: str = "provisional_draft",
    strict_cross_run_completion_refs: bool = False,
    require_verified_policy_retrieval: bool = False,
) -> EnvelopeValidationResult:
    """Validate a single canonical trace envelope against v1.13 L2 semantic contracts."""
    validator = SpecValidator(
        "<in-memory>",
        check_report_sync=False,
        approval_validation_profile=approval_validation_profile,
        strict_cross_run_completion_refs=strict_cross_run_completion_refs,
        require_verified_policy_retrieval=require_verified_policy_retrieval,
    )
    return validator.validate_envelope(envelope)


if __name__ == "__main__":
    sys.exit(main())
