"""Where the first answer to each attempt is kept, so that a replay returns that same answer.

``InMemoryCheckLedger`` serves one process and forgets on restart. A durable ledger is Sprint 3
work (S3-03).
"""

from dataclasses import dataclass
from threading import Lock
from typing import Protocol


@dataclass(frozen=True)
class AttemptKey:
    """One attempt of one proposal in one trace (truth tables, AG-09)."""

    trace_id: str
    proposal_id: str
    attempt_id: str


@dataclass(frozen=True)
class RecordedCheck:
    """The answer as JSON text, so no caller can change what was recorded."""

    fingerprint: str  # of the input and configuration the answer was computed from
    response_json: str


class CheckLedger(Protocol):
    def find(self, key: AttemptKey) -> RecordedCheck | None:
        """The record of this attempt, or None when it was never answered."""
        ...

    def record_once(self, key: AttemptKey, record: RecordedCheck) -> RecordedCheck:
        """Keep the first record for a key and return it. Later records are discarded.

        This must be atomic: two callers with one key receive the same record.
        """
        ...


class InMemoryCheckLedger:
    def __init__(self) -> None:
        self._records: dict[AttemptKey, RecordedCheck] = {}
        self._lock = Lock()

    def find(self, key: AttemptKey) -> RecordedCheck | None:
        with self._lock:
            return self._records.get(key)

    def record_once(self, key: AttemptKey, record: RecordedCheck) -> RecordedCheck:
        with self._lock:
            return self._records.setdefault(key, record)
