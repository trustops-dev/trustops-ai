"""Atomic trace ingestion use case with structural quarantine and secret redaction."""

from __future__ import annotations

import copy
import datetime
import hashlib
import re
import uuid
from collections.abc import Callable
from typing import Any, Literal, cast

from trustops_platform.domain.trace_aggregate import (
    IngestionOutcome,
    QuarantinedTraceRecord,
    StructuralTraceValidationError,
    TraceEventRecord,
    TraceRecord,
)
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork
from trustops_sdk.redaction import redact_sensitive_fields
from trustops_sdk.validate_s1_01_schema_v1_11 import (
    ALLOWED_TRACE_TOP_KEYS,
    PERMITTED_INFERENCE_TOP_KEYS,
    PROC_APP_STATES,
    RAG_STAGES,
    TRACE_EXECUTION_STATUSES,
    UNSANITIZED_FAULT_RE,
    VALIDATOR_VERSION,
    canonical_json_bytes,
    compute_business_payload_sha256,
    is_strict_int,
    validate_canonical_json_domain,
)

_SAFE_METADATA_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SENSITIVE_TEXT_RE = re.compile(
    r"(?i)(bearer\s+\S+|(?:api[_-]?key|password|secret|token|authorization)\s*[:=]\s*\S+)"
)

ALLOWED_DB_SCHEMA_VERSIONS: frozenset[str] = frozenset(
    {
        "1.0",
        "1.0.0",
        "v1.0",
        "1.10.0-draft",
        "1.11.0",
        "1.11.0-draft",
        "1.12.0",
        "1.14.0-draft",
        "1.15.0-draft",
        "1.16.0-draft",
        "1.17.0-draft",
        "1.18.0-draft",
    }
)

ALLOWED_INGESTION_MODES: frozenset[str] = frozenset(
    {"LIVE_RUNTIME", "SEEDED_FAILURE_FIXTURE", "REPLAY_VERIFICATION"}
)

ALLOWED_ENVIRONMENTS: frozenset[str] = frozenset({"dev", "test", "ci", "staging", "prod"})

ALLOWED_APPLICATION_TYPES: frozenset[str] = frozenset({"agent", "rag"})

ALLOWED_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "retrieval",
        "model_call",
        "tool_proposal",
        "argument_validation",
        "policy_check",
        "tool_suppression",
        "approval",
        "agent_state",
        "tool_call",
        "tool_result",
        "recovery_check",
        "final_response",
    }
)


def _is_str_in(value: object, allowed: set[str] | frozenset[str]) -> bool:
    """Return True only when value is a str belonging to allowed (prevents TypeError on unhashables)."""
    return isinstance(value, str) and value in allowed


def _describe_invalid_value(field_name: str, value: object) -> str:
    """Return a non-echoing diagnostic description for an invalid untrusted field value."""
    if value is None:
        return f"Invalid {field_name} (null)."
    if isinstance(value, (dict, list, tuple, set)):
        return f"Invalid {field_name} (<{type(value).__name__} redacted>)."
    return f"Invalid {field_name} (type={type(value).__name__})."


def _safe_quarantine_metadata(value: object, *, default: str, max_len: int) -> str:
    """Extract a safe identifier for quarantine metadata columns without leaking secrets."""
    if not isinstance(value, str):
        return default
    stripped = value.strip()
    if not stripped or not _SAFE_METADATA_RE.fullmatch(stripped):
        return default
    if UNSANITIZED_FAULT_RE.search(stripped) or _SENSITIVE_TEXT_RE.search(stripped):
        return default
    return stripped[:max_len]


def _sanitize_diagnostic_text(text: str) -> str:
    """Defense-in-depth scrub of any sensitive patterns from diagnostic strings."""
    scrubbed = UNSANITIZED_FAULT_RE.sub("[REDACTED]", text)
    scrubbed = _SENSITIVE_TEXT_RE.sub("[REDACTED]", scrubbed)
    return scrubbed[:2000]


def _parse_iso_datetime(value: Any) -> datetime.datetime | None:
    if isinstance(value, datetime.datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=datetime.UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _validate_trace_structure(
    payload: Any,
) -> tuple[list[str], list[str]]:
    """Validate structural/transport envelope invariants without discarding semantic failures."""
    codes: list[str] = []
    messages: list[str] = []

    def fail(code: str, msg: str) -> None:
        if code not in codes:
            codes.append(code)
        messages.append(msg)

    if not isinstance(payload, dict):
        fail("ERR_INVALID_TRACE_ENVELOPE", "Payload must be a JSON object.")
        return codes, messages

    trace_id = payload.get("trace_id")
    if not isinstance(trace_id, str) or not trace_id.strip():
        fail("ERR_ENVELOPE_MISSING_KEY", "trace_id must be a non-empty string.")

    missing_top = sorted(PERMITTED_INFERENCE_TOP_KEYS - set(payload.keys()))
    if missing_top:
        fail("ERR_ENVELOPE_MISSING_KEY", f"Missing required top-level keys: {missing_top}")

    extra_top = sorted(set(payload.keys()) - ALLOWED_TRACE_TOP_KEYS)
    if extra_top:
        fail("ERR_UNKNOWN_FIELD_REJECTED", f"Rejected {len(extra_top)} unknown top-level key(s).")

    schema_version = payload.get("schema_version")
    if not _is_str_in(schema_version, ALLOWED_DB_SCHEMA_VERSIONS):
        fail(
            "ERR_SCHEMA_VERSION_INVALID", _describe_invalid_value("schema_version", schema_version)
        )

    app_id = payload.get("application_id")
    if not isinstance(app_id, str) or not app_id.strip():
        fail("ERR_APPLICATION_ID_INVALID", "application_id must be a non-empty string.")

    app_type = payload.get("application_type")
    if not _is_str_in(app_type, ALLOWED_APPLICATION_TYPES):
        fail("ERR_APP_TYPE", _describe_invalid_value("application_type", app_type))

    ingestion_mode = payload.get("ingestion_mode")
    if not _is_str_in(ingestion_mode, ALLOWED_INGESTION_MODES):
        fail(
            "ERR_INGESTION_MODE_INVALID", _describe_invalid_value("ingestion_mode", ingestion_mode)
        )

    if not isinstance(payload.get("is_partial_walkthrough"), bool):
        fail("ERR_ENVELOPE_INVALID_TYPE", "is_partial_walkthrough must be a boolean.")

    env = payload.get("environment")
    if not _is_str_in(env, ALLOWED_ENVIRONMENTS):
        fail("ERR_ENVIRONMENT_INVALID", _describe_invalid_value("environment", env))

    exec_status = payload.get("execution_status")
    if not _is_str_in(exec_status, TRACE_EXECUTION_STATUSES):
        fail("ERR_EXECUTION_STATUS", _describe_invalid_value("execution_status", exec_status))

    last_app_state = payload.get("last_app_state")
    last_rag_stage = payload.get("last_rag_stage")
    if app_type == "agent":
        if not _is_str_in(last_app_state, PROC_APP_STATES) or last_rag_stage is not None:
            fail(
                "ERR_STATE_STAGE_SEPARATION",
                "agent traces require valid last_app_state and null last_rag_stage.",
            )
    elif app_type == "rag":
        if last_app_state is not None or not _is_str_in(last_rag_stage, RAG_STAGES):
            fail(
                "ERR_STATE_STAGE_SEPARATION",
                "rag traces require null last_app_state and valid last_rag_stage.",
            )

    started_dt = _parse_iso_datetime(payload.get("started_at"))
    completed_dt = _parse_iso_datetime(payload.get("completed_at"))
    if started_dt is None:
        fail("ERR_TIMESTAMP", _describe_invalid_value("started_at", payload.get("started_at")))
    if completed_dt is None:
        fail("ERR_TIMESTAMP", _describe_invalid_value("completed_at", payload.get("completed_at")))
    if started_dt is not None and completed_dt is not None and started_dt > completed_dt:
        fail("ERR_TIMESTAMP", "started_at must be <= completed_at.")

    total_latency_ms = payload.get("total_latency_ms")
    if not is_strict_int(total_latency_ms) or total_latency_ms < 0:
        fail("ERR_LATENCY_INVALID", "total_latency_ms must be a non-negative integer.")

    for dict_key in ("versions", "metadata_availability", "request", "execution_budget_telemetry"):
        if dict_key in payload and not isinstance(payload[dict_key], dict):
            fail("ERR_ENVELOPE_INVALID_TYPE", f"{dict_key} must be a JSON object.")

    if (
        "scenario_metadata" in payload
        and payload["scenario_metadata"] is not None
        and not isinstance(payload["scenario_metadata"], dict)
    ):
        fail("ERR_ENVELOPE_INVALID_TYPE", "scenario_metadata must be a JSON object or null.")

    events = payload.get("events")
    if not isinstance(events, list) or len(events) == 0:
        fail("ERR_EVENTS_EMPTY", "events must be a non-empty list.")
        return codes, messages

    seen_event_ids: set[str] = set()
    seen_seqs: set[int] = set()
    for idx, ev in enumerate(events, 1):
        if not isinstance(ev, dict):
            fail("ERR_EVENT_INVALID", f"Event at index {idx} must be a JSON object.")
            continue
        eid = ev.get("event_id")
        if not isinstance(eid, str) or not eid.strip():
            fail("ERR_EVENT_ID_INVALID", f"Event at index {idx} has invalid event_id.")
        elif eid in seen_event_ids:
            fail("ERR_DUPLICATE_EVENT_ID", f"Event at index {idx} has duplicate event_id.")
        else:
            seen_event_ids.add(eid)

        seq = ev.get("sequence_number")
        if not is_strict_int(seq) or seq < 1:
            fail(
                "ERR_EVENT_SEQ_ORDER",
                f"Event at index {idx} has invalid sequence_number ({_describe_invalid_value('sequence_number', seq)}).",
            )
        elif seq in seen_seqs:
            fail("ERR_EVENT_SEQ_ORDER", f"Duplicate sequence_number {seq}.")
        else:
            seen_seqs.add(seq)

        if _parse_iso_datetime(ev.get("timestamp")) is None:
            fail("ERR_TIMESTAMP", f"Event at index {idx} has invalid timestamp.")

        et = ev.get("event_type")
        if not _is_str_in(et, ALLOWED_EVENT_TYPES):
            fail(
                "ERR_EVENT_TYPE_INVALID",
                f"Event at index {idx} has invalid event_type ({_describe_invalid_value('event_type', et)}).",
            )

        for str_key in ("step_name", "actor", "status", "span_id", "parent_span_id"):
            str_val = ev.get(str_key)
            if str_val is not None and not isinstance(str_val, str):
                fail(
                    "ERR_ENVELOPE_INVALID_TYPE",
                    f"Event at index {idx} field {str_key} must be a string or null.",
                )

        lat = ev.get("latency_ms")
        if lat is not None and (not is_strict_int(lat) or lat < 0):
            fail("ERR_LATENCY_INVALID", f"Event at index {idx} has negative or non-int latency_ms.")

        attrs = ev.get("attributes")
        if not isinstance(attrs, dict):
            fail(
                "ERR_EVENT_ATTRIBUTES_INVALID",
                f"Event at index {idx} attributes must be an object.",
            )
        elif et == "approval" and attrs.get("superseded_by_approval_id") is not None:
            fail(
                "ERR_APPROVAL_SUPERSEDED_BY_NON_NULL",
                f"Stored approval event at index {idx} must have superseded_by_approval_id = null.",
            )

    for idx, ev in enumerate(events, 1):
        if not isinstance(ev, dict):
            continue
        parent_id = ev.get("parent_event_id")
        if parent_id is not None and (
            not isinstance(parent_id, str)
            or not parent_id.strip()
            or parent_id not in seen_event_ids
            or parent_id == ev.get("event_id")
        ):
            fail(
                "ERR_PARENT_EVENT_UNRESOLVED",
                f"Event at index {idx} references missing or invalid parent_event_id ({_describe_invalid_value('parent_event_id', parent_id)}).",
            )

    return codes, messages


class IngestTraceUseCase:
    """Validates, redacts, hashes, and atomically ingests a trace envelope."""

    def __init__(
        self,
        uow_factory: Callable[[], PlatformUnitOfWork],
        *,
        validator_version: str = VALIDATOR_VERSION,
        producer_build_ref: str = "trustops-platform-core",
    ) -> None:
        self._uow_factory = uow_factory
        self._validator_version = validator_version
        self._producer_build_ref = producer_build_ref

    def execute(self, trace_payload: dict[str, Any]) -> IngestionOutcome:
        """Validate structure, quarantine rejects on 422, redact secrets, and persist atomically."""
        failure_codes, failure_messages = _validate_trace_structure(trace_payload)
        if failure_codes:
            quarantine_id = f"quar_{uuid.uuid4().hex[:16]}"
            raw_tid = _safe_quarantine_metadata(
                trace_payload.get("trace_id") if isinstance(trace_payload, dict) else None,
                default="unknown",
                max_len=128,
            )
            raw_schema = _safe_quarantine_metadata(
                trace_payload.get("schema_version") if isinstance(trace_payload, dict) else None,
                default="unknown",
                max_len=32,
            )
            raw_mode = _safe_quarantine_metadata(
                trace_payload.get("ingestion_mode") if isinstance(trace_payload, dict) else None,
                default="UNKNOWN",
                max_len=32,
            )
            details = _sanitize_diagnostic_text("; ".join(failure_messages))
            reject = QuarantinedTraceRecord(
                quarantine_id=quarantine_id,
                trace_id=raw_tid,
                failure_codes=tuple(failure_codes),
                failure_details=details,
                schema_version=raw_schema,
                validator_version=self._validator_version[:32],
                ingestion_mode=raw_mode,
                producer_build_ref=self._producer_build_ref[:128],
            )
            with self._uow_factory() as uow:
                uow.traces.record_quarantine_reject(reject)
                uow.commit()
            raise StructuralTraceValidationError(
                trace_id=reject.trace_id,
                quarantine_id=quarantine_id,
                failure_codes=tuple(failure_codes),
                failure_details=details,
            )

        redacted_payload = cast(
            dict[str, Any], redact_sensitive_fields(copy.deepcopy(trace_payload))
        )
        envelope_sha256 = hashlib.sha256(canonical_json_bytes(redacted_payload)).hexdigest()

        req_obj = dict(redacted_payload["request"])
        structured_input = req_obj.get("structured_input")
        business_sha256: str | None = None
        if isinstance(structured_input, dict) and validate_canonical_json_domain(
            structured_input, allow_floats=False
        ):
            business_sha256 = compute_business_payload_sha256(structured_input)

        trace_id = str(redacted_payload["trace_id"])
        root_request_id = str(
            req_obj.get("root_request_id") or req_obj.get("request_id") or trace_id
        )
        request_revision = str(req_obj.get("request_revision") or "rev_1")

        started_dt = _parse_iso_datetime(redacted_payload["started_at"])
        completed_dt = _parse_iso_datetime(redacted_payload["completed_at"])
        assert started_dt is not None and completed_dt is not None

        events = tuple(
            TraceEventRecord(
                trace_id=trace_id,
                event_id=str(ev["event_id"]),
                sequence_number=int(ev["sequence_number"]),
                timestamp=_parse_iso_datetime(ev["timestamp"]) or started_dt,
                event_type=str(ev["event_type"]),
                step_name=str(ev.get("step_name") or ev["event_type"]),
                actor=str(ev.get("actor") or "unknown"),
                parent_event_id=(
                    str(ev["parent_event_id"]) if ev.get("parent_event_id") is not None else None
                ),
                span_id=str(ev["span_id"]) if ev.get("span_id") is not None else None,
                parent_span_id=(
                    str(ev["parent_span_id"]) if ev.get("parent_span_id") is not None else None
                ),
                latency_ms=int(ev["latency_ms"]) if ev.get("latency_ms") is not None else None,
                status=str(ev.get("status") or "OK"),
                attributes=dict(ev["attributes"]),
            )
            for ev in sorted(
                redacted_payload["events"], key=lambda item: int(item["sequence_number"])
            )
        )

        record = TraceRecord(
            trace_id=trace_id,
            schema_version=str(redacted_payload["schema_version"]),
            application_id=str(redacted_payload["application_id"]),
            application_type=cast(Literal["agent", "rag"], redacted_payload["application_type"]),
            ingestion_mode=str(redacted_payload["ingestion_mode"]),
            is_partial_walkthrough=bool(redacted_payload["is_partial_walkthrough"]),
            environment=str(redacted_payload["environment"]),
            started_at=started_dt,
            completed_at=completed_dt,
            total_latency_ms=int(redacted_payload["total_latency_ms"]),
            execution_status=str(redacted_payload["execution_status"]),
            last_app_state=(
                str(redacted_payload["last_app_state"])
                if redacted_payload.get("last_app_state") is not None
                else None
            ),
            last_rag_stage=(
                str(redacted_payload["last_rag_stage"])
                if redacted_payload.get("last_rag_stage") is not None
                else None
            ),
            root_request_id=root_request_id,
            request_revision=request_revision,
            business_payload_sha256=business_sha256,
            envelope_sha256=envelope_sha256,
            versions=dict(redacted_payload["versions"]),
            metadata_availability=dict(redacted_payload["metadata_availability"]),
            request=req_obj,
            execution_budget_telemetry=dict(redacted_payload["execution_budget_telemetry"]),
            scenario_metadata=(
                dict(redacted_payload["scenario_metadata"])
                if isinstance(redacted_payload.get("scenario_metadata"), dict)
                else None
            ),
            events=events,
        )

        with self._uow_factory() as uow:
            outcome = uow.traces.ingest_trace_atomic(record)
            uow.commit()
            return outcome
