"""
coverage.py — Class/application/scenario coverage summary for Dataset v1
(Week-5 MLOps ticket, SCOPE item 3: "Implement class/application/scenario coverage
summaries").

Not one of the ticket's two named "Affected Repository Areas" (validation.py, checksums.py),
but required by SCOPE item 3 and the ticket's own report-back ask ("the coverage summary
showing all four seeded classes represented"); added alongside them rather than folded into
validation.py, to keep "build a record" and "summarize a batch of records" separate.

Per S1-05 §Section 4 (Ahmed's disposition): fixed per-class counts must not be invented
before scenarios are implemented/validated. This module therefore reports status buckets per
class — Planned / Generated / Validated / Quarantined / Adjudicated / Train-Validation-Test —
never a single target number. `CLASSES` is NORMAL plus the eight classes from S1-05 §3
(word-for-word match to Proposal §K); `COMMITTED_S3_01_CLASSES` are the four already committed
in Sprint 3 (S1-05 §4) — the only four this pipeline can actually report non-zero Generated/
Validated counts for until the remaining five land (HALLUCINATION/TOOL_SELECTION_ERROR/
POLICY_VIOLATION: proposed Week 7, approval PENDING; PROMPT_INJECTION: Sprint 5).
"""

from __future__ import annotations

from typing import Any

from .validation import DatasetRecord

CLASSES = (
    "NORMAL",
    "RETRIEVAL_FAILURE",
    "HALLUCINATION",
    "TOOL_SELECTION_ERROR",
    "INVALID_TOOL_ARGUMENTS",
    "WORKFLOW_VIOLATION",
    "POLICY_VIOLATION",
    "PROMPT_INJECTION",
    "UNSUPPORTED_COMPLETION",
)

# The four classes S1-05 §4 records as already committed in Sprint 3 (S3-01) — the only ones
# this build can be expected to show non-zero Generated/Validated counts for right now.
COMMITTED_S3_01_CLASSES = (
    "RETRIEVAL_FAILURE",
    "INVALID_TOOL_ARGUMENTS",
    "WORKFLOW_VIOLATION",
    "UNSUPPORTED_COMPLETION",
)

STATUS_BUCKETS = (
    "planned",
    "generated",
    "validated",
    "quarantined",
    "adjudicated",
    "train",
    "validation",
    "test",
)


def empty_class_summary() -> dict[str, int]:
    return {bucket: 0 for bucket in STATUS_BUCKETS}


def build_coverage_summary(
    accepted_records: list[DatasetRecord],
    quarantined: list[dict[str, Any]],
    *,
    split_assignment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Builds the per-class/application coverage summary. `split_assignment` is an optional
    {trace_id: "train"|"validation"|"test"} map — omitted (as it is before Dataset v1's split
    is frozen, see S1-05 §4) means every record's train/validation/test bucket stays at 0,
    which is the honest state, not a guess.

    This never invents a fixed target count (Ahmed's disposition, S1-05 §4): it only counts
    what's actually in `accepted_records`/`quarantined`, bucketed by class."""
    split_assignment = split_assignment or {}
    by_class: dict[str, dict[str, int]] = {cls: empty_class_summary() for cls in CLASSES}
    by_application: dict[str, dict[str, int]] = {}

    for record in accepted_records:
        # `.get(...)` on a `dict[str, Any]` ground_truth payload types as `Any | None` under
        # strict mypy; injected_failure_class is always set by build_dataset_record, but a
        # literal `None` here is itself the data-quality signal the comment below describes,
        # not something to let crash a dict-key lookup — `str(...)` keeps it a valid, visible
        # bucket key ("None") rather than raising.
        cls = str(record.ground_truth.get("injected_failure_class"))
        if cls not in by_class:
            # A class outside the approved nine is itself a data-quality signal, not
            # something to silently fold into an existing bucket.
            by_class[cls] = empty_class_summary()
        by_class[cls]["generated"] += 1
        by_class[cls]["validated"] += 1

        app_type = record.features.get("application_type", "<unknown>")
        by_application.setdefault(app_type, empty_class_summary())
        by_application[app_type]["generated"] += 1
        by_application[app_type]["validated"] += 1

        bucket = split_assignment.get(record.trace_id)
        if bucket in ("train", "validation", "test"):
            by_class[cls][bucket] += 1
            by_application[app_type][bucket] += 1

    # Quarantined records never carried a usable ground-truth class (that's why they were
    # quarantined), so they're counted only in `quarantined_total` below, never folded into
    # any per-class bucket — doing so would misattribute a structural rejection to a failure
    # class it never actually established.

    return {
        "classes": CLASSES,
        "committed_s3_01_classes": COMMITTED_S3_01_CLASSES,
        "by_class": by_class,
        "by_application": by_application,
        "quarantined_total": len(quarantined),
        "committed_classes_represented": sorted(
            cls for cls in COMMITTED_S3_01_CLASSES if by_class.get(cls, {}).get("generated", 0) > 0
        ),
    }
