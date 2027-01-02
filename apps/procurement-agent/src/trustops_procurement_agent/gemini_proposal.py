"""Gemini-oriented mock adapter. The SDK and live wire mapping are pending approval."""

import re
from collections.abc import Callable
from threading import Lock
from typing import Protocol

from .proposal import (
    PO_TOOL,
    PROPOSAL_MODEL,
    ProposalContext,
    ProposalReply,
    ProviderFailure,
)


def is_mock_context(context: ProposalContext) -> bool:
    """Allow only reviewed 2C and local scenario values, irrespective of caller labels."""
    if (
        type(context) is not ProposalContext
        or type(context.quantity) is not int
        or context.quantity != 1
        or any(
            type(v) is not str
            for v in (
                context.request_id,
                context.request_revision,
                context.supplier_id,
                context.currency,
                context.item_description,
                context.total_amount,
            )
        )
        or context.request_revision != "rev-1"
        or context.supplier_id not in ("SUP-088", "SUP-099")
        or context.currency != "USD"
    ):
        return False
    if context.request_id == "mock-request":
        return context.item_description == "Desktop" and context.total_amount == "7500.00"
    return (
        re.fullmatch(r"req-[0-9a-f]{32}", context.request_id) is not None
        and context.item_description == "Office equipment"
        and re.fullmatch(r"(?:6000|7500)(?:[.]00?)?", context.total_amount) is not None
    )


class MockGeminiTransport(Protocol):
    """Return a serialized local mock envelope for a native function-call proposal."""

    def __call__(self, *, model: str, tool: str, context: ProposalContext) -> str | None: ...


class GeminiProposalProvider:
    """Invoke one explicitly supplied mock transport without retries or fallback."""

    def __init__(
        self, transport: MockGeminiTransport | None = None, *, attempt_limit: int | None = None
    ) -> None:
        if attempt_limit is not None and (type(attempt_limit) is not int or attempt_limit < 0):
            raise ValueError("Mock attempt limit must be a nonnegative integer")
        self._transport = transport
        self._remaining_attempts = attempt_limit
        self._budget_lock = Lock()

    def propose(self, context: ProposalContext) -> ProposalReply | ProviderFailure:
        return self.propose_observed(context, lambda: None)

    def propose_observed(
        self, context: ProposalContext, on_attempt: Callable[[], None]
    ) -> ProposalReply | ProviderFailure:
        if not is_mock_context(context):
            raise ValueError("Unverified mock proposal input")
        transport = self._transport
        if transport is None:
            return ProviderFailure.CONFIGURATION_UNAVAILABLE
        with self._budget_lock:
            if self._remaining_attempts == 0:
                return ProviderFailure.BUDGET_EXHAUSTED
            if self._remaining_attempts is not None:
                self._remaining_attempts -= 1
        on_attempt()
        try:
            output = transport(model=PROPOSAL_MODEL, tool=PO_TOOL, context=context)
        except TimeoutError:
            return ProviderFailure.TIMEOUT
        except Exception:
            return ProviderFailure.UNAVAILABLE
        if output is None or (type(output) is str and not output.strip()):
            return ProviderFailure.EMPTY_RESPONSE
        return ProposalReply(output)
