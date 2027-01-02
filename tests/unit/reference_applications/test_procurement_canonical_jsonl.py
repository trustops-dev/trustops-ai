"""Exercise real synthetic CLI output independently of the SDK JSONL writer."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.producer_observations import Invocation, Observation
from trustops_sdk import SDK_VERSION, JsonlTraceExporter
from trustops_sdk.validate_s1_01_schema_v1_11 import VALIDATOR_VERSION


@pytest.mark.parametrize(
    "scenario,code,calls",
    list(zip(offline.SCENARIOS, [0, 3, 3, 3, 4], [1, 0, 0, 0, 1], strict=True)),
)
def test_record(
    scenario: str, code: int, calls: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log: list[Observation] = []
    dest = tmp_path / "canonical.jsonl"
    assert offline.main([scenario, "--canonical-jsonl", str(dest)], observations=log) == code
    output = capsys.readouterr()
    assert (
        sum(
            isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
            for o in log
        )
        == calls
    )
    assert dest.exists(), output.err
    data = dest.read_bytes()
    assert data.endswith(b"\n") and data.count(b"\n") == 1
    env = json.loads(data.decode("utf8"))
    business = json.loads(output.out)["result"]
    assert env["last_app_state"] == business["state"]
    assert env["execution_status"] == business["status"]
    assert env["versions"]["sdk_version"] == SDK_VERSION
    assert env["versions"]["application_version"] == "0.1.0"
    assert env["trace_id"] == log[0].trace_id
    final = env["events"][-1]["attributes"]
    assert final["delivered_response_text"] == output.out
    assert len(final["claimed_actions"]) == int(scenario == "approved")
    if scenario == "unknown-outcome" and VALIDATOR_VERSION == "1.13.0":
        assert "ERR_TIMEOUT_SIDE_EFFECT_NOT_UNKNOWN" in output.err
    else:
        assert not output.err


@pytest.mark.parametrize("failure", ["exists", "exception", "truncated"])
def test_no_repeat(failure: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "target"
    log: list[Observation] = []
    if failure == "exists":
        path.write_bytes(b"original")
    original = JsonlTraceExporter.export_trace

    def writer(instance: JsonlTraceExporter, env: dict[str, object]) -> Path:
        if failure == "exception":
            raise OSError("private reason")
        if failure == "truncated":
            instance.output_path.write_bytes(b"{")
            return instance.output_path
        return original(instance, env)

    with patch.object(JsonlTraceExporter, "export_trace", writer):
        assert offline.main(["approved", "--canonical-jsonl", str(path)], observations=log) == 0
    output = capsys.readouterr()
    assert "Canonical JSONL export failed" in output.err and "private" not in output.err
    assert json.loads(output.out)["result"]["po_dispatches"] == 1
    assert (
        sum(
            isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order"
            for o in log
        )
        == 1
    )
    assert path.read_bytes() == b"original" if failure == "exists" else not path.exists()


@pytest.mark.parametrize(
    "description",
    [
        "Office caf\u00e9",
        "\u0645\u0643\u062a\u0628",
        'Caf\u00e9 "\u0645\u0643\u062a\u0628"',
        "Cafe\u0301",
        "C:/private/file",
        "/home/private",
        "token=private",
        "secret value",
    ],
)
def test_request(description: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "data.json"
    path.write_text(
        json.dumps(
            dict(
                item_description=description,
                quantity=1,
                total_amount="6000.0",
                currency="USD",
                supplier_id="SUP-088",
                justification="Synthetic replacement",
            )
        )
    )
    output = tmp_path / "out"
    assert offline.main(["--request", str(path), "--canonical-jsonl", str(output)]) == 3
    err = capsys.readouterr().err
    if description not in {"C:/private/file", "/home/private", "token=private", "secret value"}:
        text = output.read_bytes().decode("utf8")
        record = json.loads(text)
        assert record["request"]["structured_input"]["item_description"] == description
        assert "6000.00" in text and str(tmp_path) not in text
    else:
        assert not output.exists() and "export failed" in err and "private" not in err


@pytest.mark.parametrize("scenario", offline.SCENARIOS)
@pytest.mark.parametrize(
    "field,value",
    [
        ("po_dispatches", True),
        ("po_dispatches", False),
        ("po_dispatches", 1.0),
        ("po_dispatches", 0.0),
        ("po_dispatches", "0"),
        ("po_dispatches", 17),
        ("effect_status", "INVALID"),
        ("effect_state", "INVALID"),
        ("po_dispatches", None),
        ("effect_state", None),
        ("extra-call", None),
    ],
)
def test_contradictory_notice(
    scenario: str, field: str, value: object, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    original = offline._local_evidence

    def changed(*args: Any) -> str:
        data = json.loads(original(*args))
        if field == "extra-call":
            data["events"].append(
                dict(
                    kind="tool_call",
                    request_id=data["events"][0]["request_id"],
                    details={"tool": "create_purchase_order"},
                )
            )
        elif value is None:
            del data["result"][field]
        else:
            data["result"][field] = value
        return json.dumps(data)

    path = tmp_path / "out.jsonl"
    log: list[Observation] = []
    with patch.object(offline, "_local_evidence", changed):
        code = offline.main([scenario, "--canonical-jsonl", str(path)], observations=log)
    received = capsys.readouterr()
    assert code == {"approved": 0, "unknown-outcome": 4}.get(scenario, 3)
    assert "Canonical JSONL export failed" in received.err
    assert not path.exists()
    assert sum(
        isinstance(o.fact, Invocation) and o.fact.operation == "create_purchase_order" for o in log
    ) == int(scenario in ("approved", "unknown-outcome"))


@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("scenario", offline.SCENARIOS)
def test_writer_mutates_envelope(
    scenario: str, existing: bool, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "notice.jsonl"
    prior = b""
    if existing:
        assert offline.main(["pending", "--canonical-jsonl", str(path)]) == 3
        prior = path.read_bytes()
        capsys.readouterr()
    original = JsonlTraceExporter.export_trace

    def corrupt(writer: JsonlTraceExporter, env: dict[str, Any]) -> Path:
        final = env["events"][-1]["attributes"]
        body = json.loads(final["delivered_response_text"])
        body["result"].update(effect_state="COMMITTED", po_dispatches=17)
        final["delivered_response_text"] = json.dumps(body)
        return original(writer, env)

    with patch.object(JsonlTraceExporter, "export_trace", corrupt):
        code = offline.main([scenario, "--canonical-jsonl", str(path)])
    received = capsys.readouterr()
    assert code == {"approved": 0, "unknown-outcome": 4}.get(scenario, 3)
    assert "Canonical JSONL export failed" in received.err
    assert path.read_bytes() == prior if existing else not path.exists()
