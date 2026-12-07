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

Save exactly the five public fields in a UTF-8 file. Use the runtime with synthetic data only.

```json
{
  "item_description": "Office equipment",
  "quantity": 10,
  "total_amount": "7500.00",
  "currency": "USD",
  "supplier_id": "SUP-088"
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

`STUB_CONTRACT_TEST` is local synthetic evidence. `ONLINE_PRE_TOOL` requires the shared real governance service and its approved binding and claim contracts. Each CLI invocation has process-local state. Cross-process recovery, durable claim consumption, canonical SDK mapping, Gemini, PostgreSQL ingestion, and live dashboard integration remain separate work.
