"""Replay of an attempt (truth tables, AG-09 and AG-13).

The same attempt gets the first answer back. Anything that changed since means no answer, so an
earlier ALLOW is never handed out for other values or another policy set.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from itertools import count
from threading import Barrier
from typing import Any

import pytest

from trustops_governance.policy import engine
from trustops_governance.policy.boundary import InvalidCheckInput
from trustops_governance.ports.check_ledger import (
    AttemptKey,
    InMemoryCheckLedger,
    RecordedCheck,
)


@pytest.fixture
def ledger() -> InMemoryCheckLedger:
    return InMemoryCheckLedger()


def ticking_clock() -> Any:
    """A clock that never returns the same time twice."""
    seconds = count()
    return lambda: datetime(2030, 1, 1, tzinfo=UTC) + timedelta(seconds=next(seconds))


def test_the_same_attempt_returns_the_original_answer(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
) -> None:
    clock = ticking_clock()
    first = engine.authorize(purchase_input, purchase_configuration, ledger, clock)
    again = engine.authorize(purchase_input, purchase_configuration, ledger, clock)
    assert first["verdict"] == "ALLOW"
    assert again == first


def test_a_blocked_attempt_stays_blocked_with_the_same_id(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
) -> None:
    purchase_input["approval"] = None
    first = engine.authorize(purchase_input, purchase_configuration, ledger)
    again = engine.authorize(purchase_input, purchase_configuration, ledger)
    assert first["verdict"] == "BLOCK"
    assert again == first


@pytest.mark.parametrize(
    ("block", "key", "value"),
    [
        ("proposal", "total_amount", "99999.00"),
        ("supplier", "status", "NOT_APPROVED"),
        ("authorization", "arguments_digest", "sha256:0000"),
        ("authorization", "checked_source_state_revision", "srev_99"),
    ],
)
def test_changed_input_under_the_same_attempt_gives_no_verdict(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
    block: str,
    key: str,
    value: str,
) -> None:
    first = engine.authorize(purchase_input, purchase_configuration, ledger)
    original_value = purchase_input[block][key]
    purchase_input[block][key] = value
    with pytest.raises(engine.ReplayConflict):
        engine.authorize(purchase_input, purchase_configuration, ledger)
    purchase_input[block][key] = original_value
    assert engine.authorize(purchase_input, purchase_configuration, ledger) == first


@pytest.mark.parametrize(
    ("key", "value"),
    [("runtime_enabled", False), ("version", "v1.1"), ("accepted_at", date(2000, 1, 1))],
)
def test_an_allow_is_not_replayed_after_the_policy_set_changed(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
    key: str,
    value: object,
) -> None:
    engine.authorize(purchase_input, purchase_configuration, ledger)
    purchase_configuration["policy_set"][key] = value
    with pytest.raises(engine.ReplayConflict):
        engine.authorize(purchase_input, purchase_configuration, ledger)


def test_a_replay_conflict_is_an_invalid_check_input() -> None:
    """A caller that already treats unreadable input as "nothing dispatched" covers it."""
    assert issubclass(engine.ReplayConflict, InvalidCheckInput)


@pytest.mark.parametrize("name", ["attempt_id", "trace_id", "proposal_id"])
def test_another_attempt_gets_a_fresh_check(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
    name: str,
) -> None:
    first = engine.authorize(purchase_input, purchase_configuration, ledger)
    purchase_input["authorization"][name] = "another"
    second = engine.authorize(purchase_input, purchase_configuration, ledger)
    assert second["check_id"] != first["check_id"]


def test_the_check_id_survives_a_lost_ledger(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    first = engine.authorize(purchase_input, purchase_configuration, InMemoryCheckLedger())
    second = engine.authorize(purchase_input, purchase_configuration, InMemoryCheckLedger())
    assert second["check_id"] == first["check_id"]


def test_changing_a_returned_answer_does_not_change_the_record(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
) -> None:
    first = engine.authorize(purchase_input, purchase_configuration, ledger)
    first["authorization_snapshot"]["validated_arguments"]["total_amount"] = "99999.00"
    first["verdict"] = "BLOCK"
    again = engine.authorize(purchase_input, purchase_configuration, ledger)
    assert again["verdict"] == "ALLOW"
    assert again["authorization_snapshot"]["validated_arguments"]["total_amount"] == "16000.00"


def test_input_without_a_verdict_is_not_recorded(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    ledger: InMemoryCheckLedger,
) -> None:
    stage = purchase_input["stage"]
    purchase_input["stage"] = 7
    with pytest.raises(InvalidCheckInput):
        engine.authorize(purchase_input, purchase_configuration, ledger)
    purchase_input["stage"] = stage
    assert engine.authorize(purchase_input, purchase_configuration, ledger)["verdict"] == "ALLOW"


def test_simultaneous_calls_for_one_attempt_receive_one_answer(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    class WaitingLedger(InMemoryCheckLedger):
        """Holds every caller after the first look, so that all of them evaluate."""

        def __init__(self, callers: int) -> None:
            super().__init__()
            self.barrier = Barrier(callers)

        def find(self, key: AttemptKey) -> RecordedCheck | None:
            found = super().find(key)
            self.barrier.wait(timeout=10)
            return found

    shared, clock = WaitingLedger(8), ticking_clock()
    with ThreadPoolExecutor(max_workers=8) as pool:
        calls = [
            pool.submit(engine.authorize, purchase_input, purchase_configuration, shared, clock)
            for _ in range(8)
        ]
        answers = [call.result() for call in calls]
    assert all(answer == answers[0] for answer in answers)


def test_the_ledger_keeps_the_first_record() -> None:
    ledger, key = InMemoryCheckLedger(), AttemptKey("trace", "proposal", "attempt")
    first, second = RecordedCheck("one", "{}"), RecordedCheck("two", "{}")
    assert ledger.find(key) is None
    assert ledger.record_once(key, first) == first
    assert ledger.record_once(key, second) == first
    assert ledger.find(key) == first
