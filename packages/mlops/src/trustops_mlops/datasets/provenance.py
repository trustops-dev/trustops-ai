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
from typing import Any, Dict, List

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


@dataclass
class ProvenanceIssue:
    trace_id: str
    missing_top_level: List[str] = field(default_factory=list)
    missing_version_fields: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "missing_top_level": sorted(self.missing_top_level),
            "missing_version_fields": sorted(self.missing_version_fields),
            "reason": self.reason,
        }


def check_provenance(trace: Dict[str, Any]) -> ProvenanceIssue | None:
    """Returns a ProvenanceIssue if `trace` is missing required provenance, else None.
    Never fills in a default — absence is reported, not guessed."""
    trace_id = str(trace.get("trace_id", "<unknown>"))

    missing_top = sorted(f for f in REQUIRED_TOP_LEVEL_FIELDS if trace.get(f) in (None, "", {}))

    app_type = trace.get("application_type")
    state_field = STATE_FIELD_BY_APP_TYPE.get(app_type)
    if state_field is None:
        missing_top.append(f"application_type:unrecognized({app_type!r})")
    elif trace.get(state_field) in (None, ""):
        missing_top.append(state_field)

    versions = trace.get("versions") or {}
    required_version_fields = set(REQUIRED_VERSION_FIELDS_COMMON)
    if app_type in REQUIRED_VERSION_FIELDS_BY_APP_TYPE:
        required_version_fields |= REQUIRED_VERSION_FIELDS_BY_APP_TYPE[app_type]
    missing_versions = sorted(
        f for f in required_version_fields if versions.get(f) in (None, "")
    )

    if not missing_top and not missing_versions:
        return None

    reason_parts = []
    if missing_top:
        reason_parts.append(f"missing top-level fields: {', '.join(missing_top)}")
    if missing_versions:
        reason_parts.append(f"missing versions.* lineage fields: {', '.join(missing_versions)}")

    return ProvenanceIssue(
        trace_id=trace_id,
        missing_top_level=missing_top,
        missing_version_fields=missing_versions,
        reason="; ".join(reason_parts),
    )


def build_provenance_report(traces: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Partitions `traces` into (accepted, excluded), with an explicit report for every
    exclusion. SCOPE item 4: this is the artifact a release gate reads to fail closed —
    any non-empty `excluded` list means the release is not clean."""
    accepted: List[Dict[str, Any]] = []
    issues: List[ProvenanceIssue] = []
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
