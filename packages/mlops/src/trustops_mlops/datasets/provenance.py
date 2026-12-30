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

import re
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

# --- Identifier contract -----------------------------------------------------------------
# Per the schema spec (updated_schemas_v18.md §3): `trace_id` is a "globally unique,
# immutable identifier" (string; UUIDv4 or a prefixed ID such as `tr_proc_...`),
# `application_id` is a string drawn from exactly two allowed values, `schema_version` is a
# semantic-version-shaped string (e.g. `"1.10.0-draft"`, `"1.0"`, `"v1.0"`), and `event_id`
# is a string identifier unique within the trace. None of these is "present or absent" —
# each has a documented type/format a value must satisfy to count as a valid identifier, and
# a value that merely isn't `None`/`""`/`{}` (an int, a whitespace-only string, a list) can
# still fail that contract. These checks are deliberately separate from the generic
# presence-only falsy check below and from `_is_malformed_events`'s field-presence check:
# they reject on failure, and never coerce or normalize a malformed value into one that
# looks like a valid identifier — a failing value is excluded, not "fixed up".
ALLOWED_APPLICATION_IDS = {"procurement-agent", "enterprise-rag"}
SCHEMA_VERSION_RE = re.compile(r"^v?\d+(\.\d+){1,2}(-draft)?$")


def _is_malformed_identifier_string(value: Any) -> bool:
    """A required identifier must be a `str` and non-empty once surrounding whitespace is
    stripped. Rejects a missing value (`None`), the wrong type entirely (an int, a list, a
    dict — anything that isn't already a `str`), an empty string, and a whitespace-only
    string (`"   "`), which the simple `value in (None, "", {})` check would let through."""
    return not isinstance(value, str) or len(value.strip()) == 0


def _is_malformed_application_id(value: Any) -> bool:
    """`application_id` must additionally be one of the two documented values — any other
    string (a typo, a stale/retired app id) is a format violation, not merely "present"."""
    return _is_malformed_identifier_string(value) or value not in ALLOWED_APPLICATION_IDS


def _is_malformed_schema_version(value: Any) -> bool:
    """`schema_version` must additionally match the documented semantic-version shape."""
    return _is_malformed_identifier_string(value) or SCHEMA_VERSION_RE.match(value) is None


def _is_malformed_request(request: Any) -> bool:
    """`request` must be a non-empty mapping — not missing, not `{}`, not a list/string/etc."""
    return not isinstance(request, dict) or len(request) == 0


def _is_malformed_events(events: Any) -> bool:
    """`events` must be a non-empty list of well-formed event dicts: every entry is a dict
    carrying all of `REQUIRED_EVENT_FIELDS`, with `event_id` satisfying the identifier
    contract above and the remaining fields non-null. Catches empty evidence (`[]`), the
    wrong container type (a dict/string instead of a list), and malformed entries (non-dict
    items, dicts missing required event fields, or an `event_id` that is absent, blank,
    whitespace-only, or not a string)."""
    if not isinstance(events, list) or len(events) == 0:
        return True
    for event in events:
        if not isinstance(event, dict):
            return True
        if not REQUIRED_EVENT_FIELDS.issubset(event.keys()):
            return True
        if _is_malformed_identifier_string(event.get("event_id")):
            return True
        other_fields = REQUIRED_EVENT_FIELDS - {"event_id"}
        if any(event.get(key) in (None, "") for key in other_fields):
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

    # For the report's own `trace_id` label, never coerce a malformed value (a dict, a list,
    # an int) into a string with `str()` — that would print a confusing label and, worse, is
    # exactly the "normalize a malformed input into something that looks like an accepted
    # identity" pattern this check exists to avoid. A trace_id that isn't already a valid
    # identifier string is reported under a placeholder; the raw value is still evaluated and
    # rejected by the identifier check below, never silently accepted or rewritten.
    raw_trace_id = trace.get("trace_id")
    trace_id = (
        raw_trace_id if isinstance(raw_trace_id, str) and raw_trace_id.strip() else "<unknown>"
    )

    # `request` and `events` need structural validation beyond simple presence, and
    # `trace_id`/`schema_version`/`application_id` need identifier-contract validation
    # (type + non-blank +, where documented, a fixed format/allowed-value check) beyond
    # simple presence too — see the helpers above. All five are excluded from the generic
    # falsy-value check and handled explicitly instead.
    structural_fields = {"request", "events"}
    identifier_fields = {"trace_id", "schema_version", "application_id"}
    checked_explicitly = structural_fields | identifier_fields
    missing_top = sorted(
        f for f in REQUIRED_TOP_LEVEL_FIELDS - checked_explicitly if trace.get(f) in (None, "", {})
    )

    if _is_malformed_request(trace.get("request")):
        missing_top.append("request")
    if _is_malformed_events(trace.get("events")):
        missing_top.append("events")
    if _is_malformed_identifier_string(trace.get("trace_id")):
        missing_top.append("trace_id")
    if _is_malformed_schema_version(trace.get("schema_version")):
        missing_top.append("schema_version")
    if _is_malformed_application_id(trace.get("application_id")):
        missing_top.append("application_id")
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


def partition_traces(
    traces: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Partitions `traces` into (accepted, report) in a single pass, with an explicit report
    entry for every exclusion. SCOPE item 4: the report is the artifact a release gate reads
    to fail closed — any non-empty `excluded` list means the release is not clean.

    `accepted` holds the actual trace objects selected *by identity* during this same pass —
    it is never re-derived afterward by matching a `trace_id` value against the excluded
    report's own `trace_id` field. That re-derivation is exactly what this function exists to
    avoid: a trace excluded for having a missing/malformed `trace_id` is reported under a
    safe `"<unknown>"` placeholder (see `check_provenance`), not whatever broken value (an
    int, `None`, a duplicate of another trace's id) it actually carried — matching on that
    value would either crash or, worse, silently let the malformed-identifier trace right
    back into `accepted` because its real value never matches the placeholder. Callers that
    need the accepted traces (e.g. `manifest.py`) must use this function's `accepted` return
    value directly, not re-filter `traces` against `report["excluded"]`.
    """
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

    report = {
        "total_input_traces": len(traces),
        "accepted_count": len(accepted),
        "excluded_count": len(issues),
        "excluded": [i.to_dict() for i in issues],
        "release_clean": len(issues) == 0,
    }
    return accepted, report


def build_provenance_report(traces: list[dict[str, Any]]) -> dict[str, Any]:
    """Report-only convenience wrapper around `partition_traces`, kept for callers that only
    need the report and not the accepted traces themselves. Any caller that also needs the
    accepted traces (e.g. to build a manifest) must call `partition_traces` directly and use
    its `accepted` return value — see that function's docstring for why re-deriving accepted
    traces from this report's `excluded` list by matching on `trace_id` is unsafe."""
    _, report = partition_traces(traces)
    return report
