"""Gemini-oriented mock adapter. The SDK and live wire mapping are pending approval."""

from threading import Lock
from typing import Protocol

from .proposal import (
    PO_TOOL,
    PROPOSAL_MODEL,
    ProposalContext,
    ProposalReply,
    ProviderFailure,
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
        transport = self._transport
        if transport is None:
            return ProviderFailure.CONFIGURATION_UNAVAILABLE
        with self._budget_lock:
            if self._remaining_attempts == 0:
                return ProviderFailure.BUDGET_EXHAUSTED
            if self._remaining_attempts is not None:
                self._remaining_attempts -= 1
        try:
            output = transport(model=PROPOSAL_MODEL, tool=PO_TOOL, context=context)
        except TimeoutError:
            return ProviderFailure.TIMEOUT
        except Exception:
            return ProviderFailure.UNAVAILABLE
        if output is None or (type(output) is str and not output.strip()):
            return ProviderFailure.EMPTY_RESPONSE
        return ProposalReply(output)
