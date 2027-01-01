"""An in-memory evidence resolver over synthetic records, and ``authorize`` wired to it.

This plays the platform adapter of GD-24: it files each record under its key fields and returns
every record filed under a reference, unjudged. Test values only.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from tests.unit.governance_engine.source_records_data import (
    accepted_directory,
    approval_event,
    approval_record,
    calculation_result,
    proposal_event,
    request_record,
    supplier_result,
)

from trustops_governance.policy import engine
from trustops_governance.ports.check_ledger import CheckLedger, InMemoryCheckLedger
from trustops_governance.ports.evidence_resolver import EvidenceSourceUnavailable, RecordKind

Records = dict[RecordKind, list[Any]]


class FixtureResolver:
    """Returns the records of a kind whose key fields equal the reference."""

    def __init__(self, records: Mapping[RecordKind, Sequence[Any]]) -> None:
        self._records = {kind: list(matches) for kind, matches in records.items()}
        self.lookups: list[tuple[RecordKind, dict[str, str]]] = []

    def lookup(self, kind: RecordKind, reference: Mapping[str, str]) -> Sequence[Any]:
        self.lookups.append((kind, dict(reference)))
        return [
            record
            for record in self._records.get(kind, [])
            if not isinstance(record, Mapping)
            or all(record.get(name) == value for name, value in reference.items())
        ]


class UnreadableResolver(FixtureResolver):
    """A resolver whose source for one kind cannot be read."""

    def __init__(self, records: Mapping[RecordKind, Sequence[Any]], broken: RecordKind) -> None:
        super().__init__(records)
        self._broken = broken

    def lookup(self, kind: RecordKind, reference: Mapping[str, str]) -> Sequence[Any]:
        if kind == self._broken:
            raise EvidenceSourceUnavailable("test source offline")
        return super().lookup(kind, reference)


def walkthrough_records() -> Records:
    """One record of each kind, consistent with ``conftest.purchase_input``."""
    return {
        RecordKind.REQUEST: [request_record()],
        RecordKind.SUPPLIER_RESULT: [supplier_result()],
        RecordKind.CALCULATION_RESULT: [calculation_result()],
        RecordKind.APPROVAL_EVENT: [approval_event()],
        RecordKind.APPROVAL_RECORD: [approval_record()],
        RecordKind.PROPOSAL_EVENT: [proposal_event()],
    }


def authorize(
    check_input: dict[str, Any],
    configuration: Any,
    ledger: CheckLedger | None = None,
    clock: Callable[[], datetime] | None = None,
    *,
    records: Records | None = None,
    resolver: FixtureResolver | None = None,
    directory: Any = None,
) -> dict[str, Any]:
    """``engine.authorize`` over the walkthrough records and an accepted test directory."""
    source = resolver or FixtureResolver(walkthrough_records() if records is None else records)
    arguments: dict[str, Any] = {
        "resolver": source,
        "approver_directory": accepted_directory() if directory is None else directory,
    }
    if clock is not None:
        return engine.authorize(
            check_input, configuration, ledger or InMemoryCheckLedger(), clock, **arguments
        )
    return engine.authorize(
        check_input, configuration, ledger or InMemoryCheckLedger(), **arguments
    )
