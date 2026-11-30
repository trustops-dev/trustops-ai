"""
provenance.py — Missing-provenance report for the S2-02 pilot dataset snapshot.

Per the ticket's SCOPE item 4: "Implement a missing-provenance report that fails release
rather than guessing values." A trace missing any required provenance field is EXCLUDED from
the snapshot and REPORTED by name and reason — it is never silently included with a guessed
or default value.

Required fields are derived directly from `validate_s1_01_schema_v1_11.py`'s own
`PERMITTED_INFERENCE_TOP_KEYS` (the inference-safe, ground-truth-stripped projection), plus
the subset of `versions` fields needed to reproduce *which* code/config/model/corpus produced
a trace — the lineage this ticket's SCOPE item 2 asks for.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Mirrors validate_s1_01_schema_v1_11.PERMITTED_INFERENCE_TOP_KEYS exactly (kept as a literal
# copy, not an import, so this report has no hidden dependency on validator internals changing
# shape out from under it — if the two ever drift, that's its own discrepancy to catch, not
# something this module should paper over).
REQUIRED_TOP_LEVEL_FIELDS = {
    "trace_id",
    "schema_version",
    "application_id",
    "application_type",
    "ingestion_mode",
    "environment",
    "started_at",
    "completed_at",
    "execution_status",
    "versions",
    "request",
    "events",
}

# application_type-specific: exactly one of these two must be present and non-null.
STATE_FIELD_BY_APP_TYPE = {
    "agent": "last_app_state",
    "rag": "last_rag_stage",
}

# Minimum "which code/config/model produced this" lineage fields inside `versions`, required
# for every trace regardless of application type (SCOPE item 2: code/config/env references).
REQUIRED_VERSION_FIELDS_COMMON = {
    "provider",
    "configured_model_id",
    "application_version",
    "effective_config_ref",
}

# Additional lineage fields required per application type.
REQUIRED_VERSION_FIELDS_BY_APP_TYPE = {
    "agent": {"policy_kb_version", "policy_bundle_version", "tool_schema_version"},
    "rag": {"retriever_version", "corpus_version", "index_version"},
}

# Structural contract for a single event entry — mirrors the same shape
# `trustops_sdk.py`'s `InMemoryIngestionGate.ingest_trace()` already enforces at ingestion
# (`events_struct_ok`), so a trace that was good enough to ingest is good enough to snapshot,
# and a trace that wouldn't have been ingested can't sneak into the pilot dataset either.
REQUIRED_EVENT_FIELDS = {"event_id", "sequence_number", "event_type", "timestamp", "attributes"}


def _is_malformed_request(request: Any) -> bool:
    """`request` must be a non-empty mapping — not missing, not `{}`, not a list/string/etc."""
    return not isinstance(request, dict) or len(request) == 0


def _is_malformed_events(events: Any) -> bool:
    """`events` must be a non-empty list of well-formed event dicts: every entry is a dict
    carrying all of `REQUIRED_EVENT_FIELDS` with a non-null value. Catches empty evidence
    (`[]`), the wrong container type (a dict/string instead of a list), and malformed entries
    (non-dict items, or dicts missing/blanking required event fields)."""
    if not isinstance(events, list) or len(events) == 0:
        return True
    for event in events:
        if not isinstance(event, dict):
            return True
        if not REQUIRED_EVENT_FIELDS.issubset(event.keys()):
            return True
        if any(event.get(key) in (None, "") for key in REQUIRED_EVENT_FIELDS):
            return True
    return False


@dataclass
class ProvenanceIssue:
    trace_id: str
    missing_top_level: list[str] = field(default_factory=list)
    missing_version_fields: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "missing_top_level": sorted(self.missing_top_level),
            "missing_version_fields": sorted(self.missing_version_fields),
            "reason": self.reason,
        }


def check_provenance(trace: dict[str, Any]) -> ProvenanceIssue | None:
    """Reject traces with missing, empty, or malformed provenance evidence."""
    if not isinstance(trace, dict):
        return ProvenanceIssue(
            trace_id="<unknown>",
            missing_top_level=["<trace>"],
            reason=f"trace evidence is not a mapping (got {type(trace).__name__})",
        )

    trace_id = str(trace.get("trace_id", "<unknown>"))

    # `request` and `events` need structural validation beyond simple presence (see
    # _is_malformed_request/_is_malformed_events below), so they're excluded from this
    # generic falsy-value check and handled explicitly.
    structural_fields = {"request", "events"}
    missing_top = sorted(
        f for f in REQUIRED_TOP_LEVEL_FIELDS - structural_fields if trace.get(f) in (None, "", {})
    )

    if _is_malformed_request(trace.get("request")):
        missing_top.append("request")
    if _is_malformed_events(trace.get("events")):
        missing_top.append("events")
    missing_top = sorted(missing_top)

    app_type = trace.get("application_type")
    state_field = STATE_FIELD_BY_APP_TYPE.get(app_type) if isinstance(app_type, str) else None

    if state_field is None:
        missing_top.append(f"application_type:unrecognized({app_type!r})")
    elif not isinstance(trace.get(state_field), str) or not trace[state_field].strip():
        missing_top.append(state_field)

    versions_raw = trace.get("versions")
    versions: dict[str, Any] = versions_raw if isinstance(versions_raw, dict) else {}

    required_version_fields = set(REQUIRED_VERSION_FIELDS_COMMON)
    if isinstance(app_type, str) and app_type in REQUIRED_VERSION_FIELDS_BY_APP_TYPE:
        required_version_fields |= REQUIRED_VERSION_FIELDS_BY_APP_TYPE[app_type]

    missing_versions = [
        field
        for field in required_version_fields
        if not isinstance(versions.get(field), str) or not versions[field].strip()
    ]

    if not isinstance(versions_raw, dict):
        missing_versions.append("versions")

    missing_versions = sorted(set(missing_versions))

    if not missing_top and not missing_versions:
        return None

    reason_parts: list[str] = []
    if missing_top:
        reason_parts.append(f"missing or malformed top-level fields: {', '.join(missing_top)}")
    if missing_versions:
        reason_parts.append(
            f"missing or malformed versions.* lineage fields: {', '.join(missing_versions)}"
        )

    return ProvenanceIssue(
        trace_id=trace_id,
        missing_top_level=missing_top,
        missing_version_fields=missing_versions,
        reason="; ".join(reason_parts),
    )


def build_provenance_report(traces: list[dict[str, Any]]) -> dict[str, Any]:
    """Partitions `traces` into (accepted, excluded), with an explicit report for every
    exclusion. SCOPE item 4: this is the artifact a release gate reads to fail closed —
    any non-empty `excluded` list means the release is not clean."""
    accepted: list[dict[str, Any]] = []
    issues: list[ProvenanceIssue] = []
    if not traces:
        issues.append(
            ProvenanceIssue(
                trace_id="<none>",
                reason="no trace evidence was provided",
            )
        )
    for t in traces:
        issue = check_provenance(t)
        if issue is None:
            accepted.append(t)
        else:
            issues.append(issue)

    return {
        "total_input_traces": len(traces),
        "accepted_count": len(accepted),
        "excluded_count": len(issues),
        "excluded": [i.to_dict() for i in issues],
        "release_clean": len(issues) == 0,
    }
