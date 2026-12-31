"""Trace completeness measurement and TRD-82 gap detection for Procurement and RAG traces."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from .trace_aggregate import TraceRecord

EvidenceCompleteness = Literal["COMPLETE", "INCOMPLETE", "INCONCLUSIVE"]


@dataclass(frozen=True)
class MissingEventEntry:
    """Single missing-event record aligned with dashboard contract TRD-82."""

    sequence_number: int | None
    event_type: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sequence_number": self.sequence_number,
            "event_type": self.event_type,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class TraceCompletenessReport:
    """Measured completeness evidence for a single persisted or in-memory trace."""

    trace_id: str
    application_id: str
    application_type: Literal["agent", "rag"]
    execution_status: str
    evidence_completeness: EvidenceCompleteness
    received_event_count: int
    expected_event_count: int | None
    highest_sequence_number: int
    sequence_contiguous: bool
    internal_gap_sequences: tuple[int, ...]
    trailing_gap_sequences: tuple[int, ...]
    missing_events: tuple[MissingEventEntry, ...] | None
    required_event_types: tuple[str, ...]
    observed_event_types: tuple[str, ...]
    missing_required_event_types: tuple[str, ...]
    parent_link_valid: bool
    broken_parent_event_ids: tuple[str, ...]
    has_application_version: bool
    missing_version_keys: tuple[str, ...]
    inconsistent_expected_count: bool


@dataclass(frozen=True)
class BatchCompletenessReport:
    """Aggregate Week-4 / Section AA completeness and vertical-slice metrics across traces."""

    total_traces: int
    complete_count: int
    incomplete_count: int
    inconclusive_count: int
    completeness_rate: float | None
    parent_integrity_rate: float | None
    version_provenance_rate: float | None
    required_event_type_coverage: dict[str, float]
    attempted_ingestions: int | None = None
    successful_ingestions: int | None = None
    ingestion_success_rate: float | None = None
    dashboard_retrievable_count: int | None = None
    trace_to_dashboard_availability_rate: float | None = None
    mean_sdk_overhead_ms: float | None = None
    max_sdk_overhead_ms: float | None = None


def _is_strict_non_neg_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _required_event_types_for(
    application_type: Literal["agent", "rag"],
    execution_status: str,
) -> tuple[str, ...]:
    if application_type == "rag":
        if execution_status == "COMPLETED":
            return ("retrieval", "model_call", "final_response")
        if execution_status == "ABSTAINED":
            return ("retrieval", "final_response")
        return ("retrieval",)

    # Procurement / agent application
    if execution_status in {"COMPLETED", "SUCCEEDED", "RECOVERED"}:
        return ("agent_state", "final_response")
    return ("agent_state",)


def _recommended_version_keys_for(application_type: Literal["agent", "rag"]) -> tuple[str, ...]:
    if application_type == "rag":
        return ("application_version", "retriever_version", "corpus_version")
    return ("application_version",)


def _parse_declared_missing_events(raw: object) -> tuple[MissingEventEntry, ...] | None:
    if not isinstance(raw, list):
        return None
    entries: list[MissingEventEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            entries.append(
                MissingEventEntry(
                    sequence_number=None,
                    event_type=None,
                    reason="Declared missing event entry",
                )
            )
            continue
        seq_raw = item.get("sequence_number")
        seq = (
            seq_raw
            if isinstance(seq_raw, int) and not isinstance(seq_raw, bool) and seq_raw >= 1
            else None
        )
        ev_type_raw = item.get("event_type")
        ev_type = ev_type_raw if isinstance(ev_type_raw, str) and ev_type_raw.strip() else None
        reason_raw = item.get("reason")
        reason = (
            reason_raw.strip()
            if isinstance(reason_raw, str) and reason_raw.strip()
            else "Expected event was not received"
        )
        entries.append(MissingEventEntry(sequence_number=seq, event_type=ev_type, reason=reason))
    return tuple(entries)


def _check_parent_integrity(trace: TraceRecord) -> tuple[bool, tuple[str, ...]]:
    if not trace.events:
        return True, ()
    ordered = sorted(trace.events, key=lambda ev: ev.sequence_number)
    event_ids = {ev.event_id for ev in ordered}
    parent_by_id = {ev.event_id: ev.parent_event_id for ev in ordered}
    broken: list[str] = []

    if ordered[0].parent_event_id is not None:
        broken.append(ordered[0].event_id)

    for ev in ordered:
        pid = ev.parent_event_id
        if pid is None:
            continue
        if pid == ev.event_id or pid not in event_ids:
            if ev.event_id not in broken:
                broken.append(ev.event_id)
            continue
        # Detect cycles in parent references
        visited: set[str] = {ev.event_id}
        curr: str | None = pid
        while curr is not None:
            if curr in visited:
                if ev.event_id not in broken:
                    broken.append(ev.event_id)
                break
            visited.add(curr)
            curr = parent_by_id.get(curr)

    return len(broken) == 0, tuple(broken)


def measure_trace_completeness(trace: TraceRecord) -> TraceCompletenessReport:
    """Measure event, sequence, parent-link, and version completeness for one trace."""
    ordered = sorted(trace.events, key=lambda ev: ev.sequence_number)
    received_count = len(ordered)
    observed_seqs = {ev.sequence_number for ev in ordered}
    highest_seq = max(observed_seqs) if observed_seqs else 0

    raw_expected = trace.execution_budget_telemetry.get("expected_event_count")
    expected_count: int | None = raw_expected if _is_strict_non_neg_int(raw_expected) else None
    inconsistent_expected_count = expected_count is not None and expected_count < highest_seq

    internal_gaps = tuple(seq for seq in range(1, highest_seq + 1) if seq not in observed_seqs)
    trailing_gaps: tuple[int, ...] = ()
    if expected_count is not None and expected_count > highest_seq:
        trailing_gaps = tuple(range(highest_seq + 1, expected_count + 1))

    declared_missing = _parse_declared_missing_events(
        trace.execution_budget_telemetry.get("missing_events")
    )

    # Preserve absent-vs-recorded semantics (TRD-82):
    # Return None when no expectation was declared and no internal sequence gaps exist.
    missing_events: tuple[MissingEventEntry, ...] | None
    if declared_missing is not None:
        by_seq: dict[int, MissingEventEntry] = {
            entry.sequence_number: entry
            for entry in declared_missing
            if entry.sequence_number is not None
        }
        merged: list[MissingEventEntry] = list(declared_missing)
        for seq in (*internal_gaps, *trailing_gaps):
            if seq not in by_seq:
                merged.append(
                    MissingEventEntry(
                        sequence_number=seq,
                        event_type=None,
                        reason="Sequence gap detected",
                    )
                )
        missing_events = tuple(merged)
    elif internal_gaps or trailing_gaps:
        entries = [
            MissingEventEntry(
                sequence_number=seq,
                event_type=None,
                reason="Internal sequence gap detected",
            )
            for seq in internal_gaps
        ] + [
            MissingEventEntry(
                sequence_number=seq,
                event_type=None,
                reason="Expected trailing event not received",
            )
            for seq in trailing_gaps
        ]
        missing_events = tuple(entries)
    elif expected_count is not None and not inconsistent_expected_count:
        missing_events = ()
    else:
        missing_events = None

    required_types = _required_event_types_for(trace.application_type, trace.execution_status)
    observed_types_set = {ev.event_type for ev in ordered}
    observed_types = tuple(sorted(observed_types_set))
    missing_required = tuple(et for et in required_types if et not in observed_types_set)

    parent_valid, broken_parents = _check_parent_integrity(trace)

    app_ver = trace.versions.get("application_version")
    has_app_ver = isinstance(app_ver, str) and bool(app_ver.strip())
    missing_ver_keys = tuple(
        k
        for k in _recommended_version_keys_for(trace.application_type)
        if not isinstance(trace.versions.get(k), str) or not str(trace.versions.get(k)).strip()
    )

    sequence_contiguous = received_count > 0 and len(internal_gaps) == 0 and len(trailing_gaps) == 0

    has_missing_entries = missing_events is not None and len(missing_events) > 0
    completeness: EvidenceCompleteness
    if (
        received_count == 0
        or bool(missing_required)
        or bool(internal_gaps)
        or bool(trailing_gaps)
        or has_missing_entries
        or not parent_valid
    ):
        completeness = "INCOMPLETE"
    elif trace.is_partial_walkthrough or inconsistent_expected_count or not has_app_ver:
        completeness = "INCONCLUSIVE"
    else:
        completeness = "COMPLETE"

    return TraceCompletenessReport(
        trace_id=trace.trace_id,
        application_id=trace.application_id,
        application_type=trace.application_type,
        execution_status=trace.execution_status,
        evidence_completeness=completeness,
        received_event_count=received_count,
        expected_event_count=expected_count,
        highest_sequence_number=highest_seq,
        sequence_contiguous=sequence_contiguous,
        internal_gap_sequences=internal_gaps,
        trailing_gap_sequences=trailing_gaps,
        missing_events=missing_events,
        required_event_types=required_types,
        observed_event_types=observed_types,
        missing_required_event_types=missing_required,
        parent_link_valid=parent_valid,
        broken_parent_event_ids=broken_parents,
        has_application_version=has_app_ver,
        missing_version_keys=missing_ver_keys,
        inconsistent_expected_count=inconsistent_expected_count,
    )


def measure_batch_completeness(
    traces: Sequence[TraceRecord],
    *,
    attempted_ingestions: int | None = None,
    successful_ingestions: int | None = None,
    dashboard_retrievable_count: int | None = None,
    sdk_overhead_ms_samples: Sequence[float] | None = None,
) -> BatchCompletenessReport:
    """Aggregate completeness, ingestion success, dashboard availability, and SDK overhead."""
    reports = [measure_trace_completeness(trace) for trace in traces]
    total = len(reports)
    complete_cnt = sum(1 for r in reports if r.evidence_completeness == "COMPLETE")
    incomplete_cnt = sum(1 for r in reports if r.evidence_completeness == "INCOMPLETE")
    inconclusive_cnt = sum(1 for r in reports if r.evidence_completeness == "INCONCLUSIVE")

    required_counts: dict[str, int] = {}
    present_counts: dict[str, int] = {}
    for report in reports:
        observed = set(report.observed_event_types)
        for req_type in report.required_event_types:
            required_counts[req_type] = required_counts.get(req_type, 0) + 1
            if req_type in observed:
                present_counts[req_type] = present_counts.get(req_type, 0) + 1

    coverage = {
        et: round(present_counts.get(et, 0) / denom, 4)
        for et, denom in sorted(required_counts.items())
        if denom > 0
    }

    ingestion_rate: float | None = None
    if (
        attempted_ingestions is not None
        and successful_ingestions is not None
        and attempted_ingestions > 0
    ):
        ingestion_rate = round(successful_ingestions / attempted_ingestions, 4)

    availability_rate: float | None = None
    if dashboard_retrievable_count is not None and total > 0:
        availability_rate = round(dashboard_retrievable_count / total, 4)

    mean_overhead: float | None = None
    max_overhead: float | None = None
    if sdk_overhead_ms_samples:
        samples = [float(s) for s in sdk_overhead_ms_samples]
        mean_overhead = round(sum(samples) / len(samples), 3)
        max_overhead = round(max(samples), 3)

    return BatchCompletenessReport(
        total_traces=total,
        complete_count=complete_cnt,
        incomplete_count=incomplete_cnt,
        inconclusive_count=inconclusive_cnt,
        completeness_rate=round(complete_cnt / total, 4) if total > 0 else None,
        parent_integrity_rate=(
            round(sum(1 for r in reports if r.parent_link_valid) / total, 4) if total > 0 else None
        ),
        version_provenance_rate=(
            round(sum(1 for r in reports if r.has_application_version) / total, 4)
            if total > 0
            else None
        ),
        required_event_type_coverage=coverage,
        attempted_ingestions=attempted_ingestions,
        successful_ingestions=successful_ingestions,
        ingestion_success_rate=ingestion_rate,
        dashboard_retrievable_count=dashboard_retrievable_count,
        trace_to_dashboard_availability_rate=availability_rate,
        mean_sdk_overhead_ms=mean_overhead,
        max_sdk_overhead_ms=max_overhead,
    )
