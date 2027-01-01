"""Where the source records a check is judged against come from (GD-24, evidence source records §1).

Governance defines this port; the platform implements it (in Week 4 an in-memory adapter over
synthetic fixtures, with no database). The adapter only finds records. It never judges them:
governance decides whether a lookup found exactly one readable record, and never picks one of
several.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Protocol


class RecordKind(StrEnum):
    """The six record kinds of evidence source records §3. Each has exactly one source."""

    REQUEST = "request"
    SUPPLIER_RESULT = "supplier_result"
    CALCULATION_RESULT = "calculation_result"
    APPROVAL_EVENT = "approval_event"
    APPROVAL_RECORD = "approval_record"
    PROPOSAL_EVENT = "proposal_event"


class EvidenceSourceUnavailable(Exception):
    """The source of a record kind cannot be read. Governance reports the lookup as unreadable."""


class EvidenceResolver(Protocol):
    def lookup(self, kind: RecordKind, reference: Mapping[str, str]) -> Sequence[Mapping[str, Any]]:
        """Every record of ``kind`` filed under exactly ``reference``, as stored, unjudged.

        An empty sequence when there is none. Duplicates are returned, not removed. Raise
        ``EvidenceSourceUnavailable`` when the source cannot be read.
        """
        ...
