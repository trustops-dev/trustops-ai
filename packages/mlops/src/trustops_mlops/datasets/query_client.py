"""
query_client.py — S2-02 Trace Query Client (S1-05/S2-02-dependent pilot dataset snapshot)

IMPORTANT STATUS NOTE (do not remove): as of 2026-11-29, there is NO live shared PostgreSQL
instance and NO deployed `GET /api/v1/traces` service. This was independently verified by
re-running `trustops_sdk.py`'s own self-test against the frozen v1.18/PR #32 package, which
still reports:
    "interface_status": "DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT"
and confirmed directly by Mohab (reply, 23 & 28 Nov 2026).

This module therefore ships TWO backends behind one interface (`TraceQueryClient`):

  - `FixtureQueryClient`  (ACTIVE today): sources "accepted" traces from the canonical WT1
    (procurement/agent) and WT4 (RAG) walkthrough fixtures embedded in the frozen
    `updated_schemas_v18.md` spec, standing in for real accepted traces until S2-02 actually
    delivers live data. Deterministic and reproducible by construction.

  - `PostgresQueryClient`  (NOT ACTIVE): a stub matching the documented contract
    (`GET /api/v1/traces`, `docs/architecture/schemas/week_2.md` §8.1 — filters:
    application_id, application_type, execution_status, failure_class, decision, from_ts,
    to_ts, limit [1..100], keyset cursor pagination on (started_at DESC, trace_id ASC)).
    It raises `PostgresNotLiveError` until Mohab confirms a live host/auth/environment.

When S2-02 actually goes live, swap `get_default_query_client()` to return
`PostgresQueryClient(...)` with real connection details — nothing else in this package
(manifest.py, registry.py) needs to change, since both backends implement the same
`list_accepted_traces()` contract.
"""

from __future__ import annotations

import abc
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional


class PostgresNotLiveError(RuntimeError):
    """Raised when code tries to reach the live Postgres-backed query API before it exists."""


class TraceQueryClient(abc.ABC):
    """Common interface both backends implement, so callers never know which one is active."""

    @abc.abstractmethod
    def list_accepted_traces(
        self,
        application_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Return accepted trace envelopes (full, raw — callers must still apply
        project_trace_for_inference / provenance checks themselves). Must be deterministic:
        same inputs -> same traces in the same order, for the reproducibility test."""
        raise NotImplementedError

    @abc.abstractmethod
    def source_label(self) -> str:
        """Short machine-readable label identifying the data source, recorded in the manifest
        so nobody mistakes a fixture-backed pilot snapshot for one built from live data."""
        raise NotImplementedError


class FixtureQueryClient(TraceQueryClient):
    """
    ACTIVE backend (2026-11-29). Reads the four canonical WT1-WT4 walkthrough traces straight
    out of the frozen `updated_schemas_v18.md` spec — the same fixtures Mohab's own
    `run_s1_01_regression_suite.py` baseline validation (113/113 cases, 2,788 assertions,
    independently re-verified) runs against. These are schema-valid, baseline-accepted traces,
    not invented data — just not *live* Postgres data.

    Only WT1 (procurement/agent) and WT4 (RAG) are exposed here: WT2/WT3 in the spec are
    partial-walkthrough fragments used for recovery/timeout regression probes, not standalone
    "accepted" full traces, so they're excluded from the pilot's trace pool by design.
    """

    EXPECTED_BLOCK_COUNT = 13
    WT1_INDEX = 9   # procurement / agent
    WT4_INDEX = 12  # RAG

    def __init__(self, spec_path: str) -> None:
        self.spec_path = Path(spec_path)
        if not self.spec_path.is_file():
            raise FileNotFoundError(f"Schema spec not found: {self.spec_path}")

    def _load_blocks(self) -> List[Dict[str, Any]]:
        text = self.spec_path.read_text(encoding="utf-8")
        raw = [m.group(1) for m in re.finditer(r"```json\n(.*?)\n```", text, re.DOTALL)]
        if len(raw) < self.EXPECTED_BLOCK_COUNT:
            raise ValueError(
                f"Expected at least {self.EXPECTED_BLOCK_COUNT} JSON blocks in "
                f"{self.spec_path}, found {len(raw)} — spec may be a different/older draft."
            )
        return [json.loads(b) for b in raw]

    def list_accepted_traces(
        self,
        application_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        blocks = self._load_blocks()
        wt1 = blocks[self.WT1_INDEX]
        wt4 = blocks[self.WT4_INDEX]
        pool = [wt1, wt4]

        if application_type is not None:
            pool = [t for t in pool if t.get("application_type") == application_type]

        # Deterministic ordering: (started_at, trace_id) ascending — mirrors the documented
        # live API's keyset pagination order ((started_at DESC, trace_id ASC)) just reversed
        # for stable, reproducible snapshot membership regardless of call order.
        pool = sorted(pool, key=lambda t: (t.get("started_at", ""), t.get("trace_id", "")))
        return pool[:limit]

    def source_label(self) -> str:
        return f"FIXTURE:{self.spec_path.name}:WT1+WT4"


class PostgresQueryClient(TraceQueryClient):
    """
    NOT ACTIVE — matches the documented contract in week_2.md §8.1 but has nowhere to connect
    to yet. Wire up `host`/`auth` once Mohab confirms a live instance; until then every call
    raises `PostgresNotLiveError` rather than silently falling back to fixtures.
    """

    def __init__(self, host: Optional[str] = None, auth_token: Optional[str] = None) -> None:
        self.host = host
        self.auth_token = auth_token

    def list_accepted_traces(
        self,
        application_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        raise PostgresNotLiveError(
            "No live Postgres/API instance is deployed yet (confirmed via trustops_sdk.py "
            "self-test: DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT, and directly by "
            "Mohab). Do not point this client at anything until a real host/auth/environment "
            "is confirmed — see alaa_question_mohab_query_api_status.md."
        )

    def source_label(self) -> str:
        return f"POSTGRES:{self.host or 'UNCONFIRMED'}"


def get_default_query_client(spec_path: str) -> TraceQueryClient:
    """Single switch point: today returns FixtureQueryClient. Change this one line (and only
    this line) to return a configured PostgresQueryClient once S2-02 is actually live."""
    return FixtureQueryClient(spec_path)
