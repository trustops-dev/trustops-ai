"""Local contract for an untrusted, proposal-only Procurement model response."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, TypedDict, final

if TYPE_CHECKING:
    from .workflow import PurchaseRequest

PROPOSAL_MODEL = "gemini-3.8-flash"
PO_TOOL = "create_purchase_order"

_MONEY = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_CURRENCY = re.compile(r"[A-Z]{3}")


class PurchaseOrderArguments(TypedDict):
    """The six model-visible arguments in the Procurement tool contract."""

    request_id: str
    supplier_id: str
    item_description: str
    quantity: int
    total_amount: str
    currency: str


@dataclass(frozen=True, slots=True)
class ProposalContext:
    """Synthetic request projection. Keep revision in the envelope, outside tool arguments."""

    request_id: str
    request_revision: str
    supplier_id: str
    item_description: str
    quantity: int
    total_amount: str
    currency: str

    @classmethod
    def from_request(cls, request: "PurchaseRequest") -> "ProposalContext":
        return cls(
            request.request_id,
            request.request_revision,
            request.supplier_id,
            request.item_description,
            request.quantity,
            request.total_amount,
            request.currency,
        )

    def arguments(self) -> PurchaseOrderArguments:
        return {
            "request_id": self.request_id,
            "supplier_id": self.supplier_id,
            "item_description": self.item_description,
            "quantity": self.quantity,
            "total_amount": self.total_amount,
            "currency": self.currency,
        }


@dataclass(frozen=True, slots=True)
class ProposalReply:
    """Untrusted JSON in the local function-call envelope."""

    payload: str


class ProviderFailure(StrEnum):
    CONFIGURATION_UNAVAILABLE = "PROVIDER_CONFIGURATION_UNAVAILABLE"
    BUDGET_EXHAUSTED = "PROVIDER_BUDGET_EXHAUSTED"
    TIMEOUT = "PROVIDER_TIMEOUT"
    UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    EMPTY_RESPONSE = "EMPTY_RESPONSE"


class ProposalRejection(StrEnum):
    MALFORMED_RESPONSE = "MALFORMED_RESPONSE"
    EMPTY_RESPONSE = "EMPTY_RESPONSE"
    MULTIPLE_PROPOSALS = "MULTIPLE_PROPOSALS"
    UNSUPPORTED_TOOL = "UNSUPPORTED_TOOL"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    REQUEST_REVISION_MISMATCH = "REQUEST_REVISION_MISMATCH"


class ProposalProvider(Protocol):
    """An explicitly injected mock source of proposal data for the selected model profile."""

    def propose(self, context: ProposalContext) -> ProposalReply | ProviderFailure: ...


@final
@dataclass(frozen=True, slots=True)
class ValidatedProposal:
    """Validated data reconstructed from the trusted snapshot."""

    context: ProposalContext


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate proposal field")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Non-JSON numeric constant")


def validate_proposal(
    reply: object, context: ProposalContext
) -> ValidatedProposal | ProposalRejection:
    """Check the complete reply before the application can request authorization."""
    if type(reply) is not ProposalReply or type(reply.payload) is not str:
        return ProposalRejection.MALFORMED_RESPONSE
    if not reply.payload.strip():
        return ProposalRejection.EMPTY_RESPONSE
    try:
        envelope = json.loads(
            reply.payload, object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        return ProposalRejection.MALFORMED_RESPONSE

    if type(envelope) is not dict or envelope.keys() != {"request_revision", "function_calls"}:
        return ProposalRejection.MALFORMED_RESPONSE
    if type(envelope["request_revision"]) is not str:
        return ProposalRejection.MALFORMED_RESPONSE
    if (
        type(context.request_revision) is not str
        or envelope["request_revision"] != context.request_revision
    ):
        return ProposalRejection.REQUEST_REVISION_MISMATCH
    calls = envelope["function_calls"]
    if type(calls) is not list:
        return ProposalRejection.MALFORMED_RESPONSE
    if not calls:
        return ProposalRejection.EMPTY_RESPONSE
    if len(calls) != 1:
        return ProposalRejection.MULTIPLE_PROPOSALS

    call = calls[0]
    if (
        type(call) is not dict
        or call.keys() != {"name", "arguments"}
        or type(call["name"]) is not str
    ):
        return ProposalRejection.MALFORMED_RESPONSE
    if call["name"] != PO_TOOL:
        return ProposalRejection.UNSUPPORTED_TOOL
    arguments = call["arguments"]
    expected: Mapping[str, object] = context.arguments()
    if type(arguments) is not dict or arguments.keys() != expected.keys():
        return ProposalRejection.INVALID_ARGUMENTS
    quantity = arguments["quantity"]
    if type(quantity) is not int or quantity <= 0:
        return ProposalRejection.INVALID_ARGUMENTS
    if any(
        type(value) is not str or not value for key, value in arguments.items() if key != "quantity"
    ):
        return ProposalRejection.INVALID_ARGUMENTS
    if (
        _MONEY.fullmatch(arguments["total_amount"]) is None
        or _CURRENCY.fullmatch(arguments["currency"]) is None
        or any(
            type(expected[key]) is not type(value) or expected[key] != value
            for key, value in arguments.items()
        )
    ):
        return ProposalRejection.INVALID_ARGUMENTS
    return ValidatedProposal(context)
