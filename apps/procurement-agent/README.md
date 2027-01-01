# Procurement Agent

This reference application executes synthetic purchasing requests through the existing Procurement workflow. The offline runtime uses the in-process mock tools and records local `STUB_CONTRACT_TEST` evidence. A confirmed outcome represents a mock purchase order.

## Install and run

Use the pinned workspace environment described in the [local development guide](../../docs/operations/local-development.md). From the repository root, install the workspace as non-editable packages.

```sh
uv sync --locked --all-packages --all-groups --no-editable
uv run --no-sync python -m trustops_procurement_agent.offline --help
uv run --no-sync python -m trustops_procurement_agent.offline approved
uv run --no-sync python -m trustops_procurement_agent.offline approval-bypass
```

The installed module can also run from another directory using the workspace environment's Python executable. On Windows, save the interpreter path before changing directories.

```powershell
$procurementPython = (Resolve-Path .venv/Scripts/python.exe).Path
Push-Location ([System.IO.Path]::GetTempPath())
try {
    & $procurementPython -I -m trustops_procurement_agent.offline approved
} finally {
    Pop-Location
}
```

| Scenario | Observed result |
| --- | --- |
| `approved` | Trusted synthetic approval and a stub `ALLOW` lead to one confirmed mock PO. |
| `approval-bypass` | The workflow observes synthetic approval, then the independent stub receives no approval at the gate. It returns `BLOCK` and no PO dispatch occurs. |
| `pending` | The synthetic approval record is pending. The workflow returns `WAITING_APPROVAL` before the pre-tool check. |
| `ineligible` | The supplier eligibility boundary blocks the request before PO dispatch. |
| `unknown-outcome` | One dispatch returns an unconfirmed outcome. The workflow reports `RECOVERY_PENDING` with no confirmed PO. |

## Submit a synthetic JSON request

Save the five purchase fields and a source-supplied justification in a UTF-8 file. The justification is required when approval is needed. Use the runtime with synthetic data only.

```json
{
  "item_description": "Office equipment",
  "quantity": 10,
  "total_amount": "7500.00",
  "currency": "USD",
  "supplier_id": "SUP-088",
  "justification": "Replace worn synthetic office equipment."
}
```

```sh
uv run --no-sync python -m trustops_procurement_agent.offline --request request.json
uv run --no-sync python -m trustops_procurement_agent.offline --request request.json --output evidence.json
```

Supply one scenario or one `--request` file. Quantities are positive integers. Amounts are positive plain decimal strings with at most two fractional digits. Custom input uses the approval-required USD fixture profile for amounts equivalent to `6000.00` or `7500.00`. `SUP-088` is the approved fixture supplier and `SUP-099` is suspended. The runtime assigns request and requester identities and the internal idempotency key. The example waits for approval.

## Read the result

The CLI writes JSON to stdout by default. `--output` reserves a new regular file in an existing directory before execution. Existing files, directories, device names, and other special destinations are rejected with exit code 2. A delivery failure after execution, including a closed stdout pipe, exits with code 1 and reports the observed workflow status on stderr. A failed file delivery can leave an empty or incomplete file. The workflow executes only once.

| Exit code | Meaning |
| ---: | --- |
| 0 | Help displayed, or evidence delivered for a confirmed mock PO. |
| 1 | Runtime or JSON delivery failure. Consult stderr for the observed workflow status when available. |
| 2 | Invalid arguments, invalid input, or an unusable output destination. |
| 3 | Expected non-successful business outcome such as blocked or waiting for approval. |
| 4 | The workflow returned an unknown outcome requiring recovery. |

Evidence format version `1` includes the observed state, status, reason, PO identity where confirmed, per-invocation PO dispatch count, effect status and state, and allowlisted application events. It distinguishes `CREATED`, `ALREADY_EXISTS`, `CONFIRMED_RECOVERY`, `SUPPRESSED`, `NOT_DISPATCHED`, `CONFIRMED_NO_EFFECT`, and `UNKNOWN_OUTCOME`. An unknown effect remains `UNKNOWN` with a null PO identity. The export preserves available proposal, authorization, dispatch, result, and recovery references. Idempotency keys, full requests, and internal ledger contents are excluded.

`STUB_CONTRACT_TEST` is local synthetic evidence. `ONLINE_PRE_TOOL` requires the shared real governance service and its approved binding and claim contracts. Each CLI invocation has process-local state. Cross-process recovery, durable claim consumption, canonical SDK mapping, live Gemini, PostgreSQL ingestion, and live dashboard integration remain separate work.

## Exercise the mocked Gemini proposal boundary

The CLI keeps its deterministic mode. Python callers can explicitly inject `GeminiProposalProvider` when composing `Workflow` with their existing synthetic `request` and `tools`.

```python
import json

from trustops_procurement_agent.gemini_proposal import GeminiProposalProvider
from trustops_procurement_agent.proposal import ProposalContext
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import Workflow


def mock_transport(*, model: str, tool: str, context: ProposalContext) -> str:
    assert model == "gemini-3.8-flash"
    return json.dumps(
        {
            "request_revision": context.request_revision,
            "function_calls": [{"name": tool, "arguments": context.arguments()}],
        }
    )


sink = RecordingSink()
provider = GeminiProposalProvider(mock_transport, attempt_limit=1)
workflow = Workflow(tools, sink, proposal_provider=provider)
result = workflow.run(request, idempotency_key="example-runtime-key")
```

Inspect `sink.events` for the `proposal_provider` event labeled `MOCKED`. A valid proposal proceeds to the same independent authorization and current-evidence checks. To exercise a failure, use `GeminiProposalProvider()` for missing configuration, set an injected limit of zero, or have the mock raise `TimeoutError`. A provider failure ends before any PO dispatch and suppresses the proposal without fallback. [Contract, activation prerequisites and evidence mapping](../../docs/architecture/reference-applications/procurement-proposal-increment-2c.md)

## Source-backed offline review

The app ships a review-only ZIP of the four pinned Git blobs in its existing wheel package. This packaging change is limited to the Procurement app and preserves the reviewed bytes through Git checkout conversion, wheel installation, and out-of-tree execution. The original files, pinned hashes, and Git line-ending rules stay as recorded.

After the non-editable installation above, the separate Python review interface can be used from any working directory. Pass the exact request snapshot to each operation.

```python
from trustops_procurement_agent.policy_review import ProcurementPolicyReview
from trustops_procurement_agent.workflow import PurchaseRequest, State

request = PurchaseRequest(
    "review-1", "rev-1", "Office equipment", 1, "5000.00", "USD", "SUP-088", "reviewer"
)
review = ProcurementPolicyReview()
policy = review.search_policy(request)
supplier = review.get_supplier(request)
calculation = review.calculate_approval_level(
    request, state=State.SUPPLIER_CHECKED, policy=policy, supplier=supplier
)
assert calculation.status == "CALCULATED" and calculation.approval_required is False
```

Policy retrieval uses exact policy IDs in manifest order. The two results carry document and source versions, full-text digests, and ranks from the actual selection. `NO_MATCH` identifies absent applicable evidence. `ERROR` identifies unreadable or invalid source material. `PROC-TOOL-STAGE-01` is an executable rule with no source document in this candidate.

The supplier adapter looks up exact IDs in the synthetic scenario fixture. `SUP-088` is `APPROVED` and `SUP-099` is `SUSPENDED`. Unknown IDs return `NOT_FOUND`. Missing or invalid source evidence returns `ERROR`. The adapter retains the observed status and record version and provides a supplier evidence reference.

The calculation compares a positive USD decimal string to the configured threshold. `4999.99` and `5000.00` yield no amount-based approval requirement. `5000.01` yields `manager`. The result binds the request snapshot, policy KB, bundle, source hashes, and supplier record. Missing, stale, or ineligible evidence yields `UNRESOLVED`. The computation gives an approval requirement only. The policy remains runtime-disabled, and the existing CLI continues to run in `STUB_CONTRACT_TEST` mode. [Decision and validation handoff](../../docs/development/HANDOFF.md#s2-01-procurement-increment-2b-offline-review)
