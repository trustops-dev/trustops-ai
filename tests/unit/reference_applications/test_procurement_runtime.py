"""Exercise the installed synthetic runtime and its evidence and delivery boundaries."""

import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path, PureWindowsPath
from typing import Any
from unittest.mock import patch

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.mock_tools import MockTools
from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import RunResult, State, Workflow

REQUEST = {
    "item_description": "Office equipment",
    "quantity": 10,
    "total_amount": "7500.00",
    "currency": "USD",
    "supplier_id": "SUP-088",
    "justification": "Replace worn synthetic office equipment.",
}


def _saved_request(tmp_path: Path, raw: str) -> Path:
    request = tmp_path / "request.json"
    request.write_text(raw, encoding="utf-8")
    return request


def _cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-m", "trustops_procurement_agent.offline", *args],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_installed_entry_point_help_and_valid_output(tmp_path: Path) -> None:
    help_result = _cli(tmp_path, "--help")
    assert help_result.returncode == 0
    assert all(part in help_result.stdout for part in ("--request", "--output", "approval-bypass"))
    assert not help_result.stderr

    run = _cli(tmp_path, "approved")
    assert run.returncode == 0
    assert not run.stderr
    evidence = json.loads(run.stdout)
    assert evidence["evidence_version"] == 1
    assert evidence["evidence_mode"] == "STUB_CONTRACT_TEST"
    assert evidence["result"] == {
        "state": "COMPLETION",
        "status": "SUCCEEDED",
        "reason": None,
        "po_id": "mock-po-1",
        "effect_status": "CREATED",
        "effect_state": "COMMITTED",
        "po_dispatches": 1,
    }


def test_custom_json_waits_for_approval_and_writes_only_to_requested_file(tmp_path: Path) -> None:
    path = _saved_request(tmp_path, json.dumps(REQUEST))
    output = tmp_path / "evidence.json"
    run = _cli(tmp_path, "--request", str(path), "--output", str(output))
    assert (run.returncode, run.stdout, run.stderr) == (3, "", "")
    evidence = json.loads(output.read_text(encoding="utf-8"))
    assert evidence["result"] == {
        "state": "APPROVAL_PENDING",
        "status": "WAITING_APPROVAL",
        "reason": "APPROVAL_PENDING",
        "po_id": None,
        "effect_status": "NOT_DISPATCHED",
        "effect_state": "NONE",
        "po_dispatches": 0,
    }
    assert "Office equipment" not in output.read_text(encoding="utf-8")
    assert all(
        event["kind"] not in {"policy_check", "tool_call", "final_response"}
        for event in evidence["events"]
    )


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "null",
        json.dumps({k: value for k, value in REQUEST.items() if k != "item_description"}),
        json.dumps(REQUEST | {"extra": "value"}),
        json.dumps(REQUEST).replace('"quantity": 10', '"quantity": 1, "quantity": 10'),
        *(
            json.dumps(REQUEST | {key: val})
            for key, val in (
                ("quantity", True),
                ("quantity", 0),
                ("quantity", -1),
                ("quantity", 1.5),
                ("quantity", "10"),
                ("quantity", None),
                ("total_amount", 7500),
                ("total_amount", "0.00"),
                ("total_amount", "-7500.00"),
                ("total_amount", "9e9"),
                ("total_amount", "NaN"),
                ("total_amount", "Infinity"),
                ("total_amount", "7500.000"),
                ("total_amount", " 7500.00"),
                ("total_amount", "5000.00"),
                ("item_description", ""),
                ("item_description", " \n "),
                ("item_description", 1),
                ("currency", "EUR"),
                ("currency", ""),
                ("supplier_id", ""),
                ("supplier_id", "OTHER"),
                ("supplier_id", ["SUP-088"]),
                ("approval_status", "APPROVED"),
                ("authorization", "ALLOW"),
                ("policy_check", {"verdict": "ALLOW"}),
                ("trusted_supplier", True),
                ("requester_ref", "admin"),
                ("idempotency_key", "caller-key"),
                ("recovery_settlement", "COMMITTED"),
                ("side_effect_state", "COMMITTED"),
            )
        ),
    ],
)
def test_invalid_input_fails_before_workflow(
    raw: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with patch.object(Workflow, "run", autospec=True) as workflow, pytest.raises(SystemExit) as exc:
        offline.main(["--request", str(_saved_request(tmp_path, raw))])
    assert exc.value.code == 2
    workflow.assert_not_called()
    captured = capsys.readouterr()
    assert not captured.out
    assert "error:" in captured.err


@pytest.mark.parametrize("args", [[], ["invalid"], ["approved", "--request", "unused.json"]])
def test_invalid_cli_arguments(tmp_path: Path, args: list[str]) -> None:
    run = _cli(tmp_path, *args)
    assert run.returncode == 2
    assert not run.stdout
    assert "error:" in run.stderr


@pytest.mark.parametrize(
    (
        "scenario",
        "code",
        "status",
        "reason",
        "effect_status",
        "effect_state",
        "verdict",
        "dispatches",
    ),
    [
        ("approved", 0, "SUCCEEDED", None, "CREATED", "COMMITTED", "ALLOW", 1),
        (
            "approval-bypass",
            3,
            "BLOCKED",
            "POLICY_CHECK_NOT_ALLOWED",
            "SUPPRESSED",
            "NONE",
            "BLOCK",
            0,
        ),
        ("pending", 3, "WAITING_APPROVAL", "APPROVAL_PENDING", "NOT_DISPATCHED", "NONE", None, 0),
        ("ineligible", 3, "BLOCKED", "SUPPLIER_INELIGIBLE", "NOT_DISPATCHED", "NONE", None, 0),
        (
            "unknown-outcome",
            4,
            "RECOVERY_PENDING",
            "UNKNOWN_PO_OUTCOME",
            "UNKNOWN_OUTCOME",
            "UNKNOWN",
            "ALLOW",
            1,
        ),
    ],
)
def test_scenarios_preserve_workflow_and_tool_boundaries(
    scenario: str,
    code: int,
    status: str,
    reason: str | None,
    effect_status: str,
    effect_state: str,
    verdict: str | None,
    dispatches: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with (
        patch.object(Workflow, "run", autospec=True, side_effect=Workflow.run) as workflow,
        patch.object(
            MockTools,
            "recover_purchase_order",
            autospec=True,
            side_effect=MockTools.recover_purchase_order,
        ) as recover,
        patch.object(
            MockTools,
            "check_purchase_order",
            autospec=True,
            side_effect=MockTools.check_purchase_order,
        ) as check,
        patch.object(
            MockTools,
            "create_purchase_order",
            autospec=True,
            side_effect=MockTools.create_purchase_order,
        ) as create,
    ):
        assert offline.main([scenario]) == code

    captured = capsys.readouterr()
    assert not captured.err
    evidence = json.loads(captured.out)
    result = evidence["result"]
    assert (result["status"], result["reason"]) == (status, reason)
    assert (result["effect_status"], result["effect_state"]) == (effect_status, effect_state)
    assert result["po_dispatches"] == dispatches == create.call_count
    workflow.assert_called_once()
    recover.assert_called_once()
    assert check.call_count == (0 if verdict is None else 1)
    instance, request = workflow.call_args.args
    key = workflow.call_args.kwargs["idempotency_key"]
    assert recover.call_args.args == (instance.tools, request, key)
    assert key not in captured.out
    assert scenario not in {event["kind"] for event in evidence["events"]}
    assert instance.tools.dispatch_count == dispatches

    checks = _events(evidence, "policy_check")
    assert [entry["verdict"] for entry in checks] == ([verdict] if verdict else [])
    calls = _events(evidence, "tool_call")
    assert len(calls) == dispatches
    results = [
        event
        for event in _events(evidence, "tool_result")
        if event["tool"] == "create_purchase_order"
    ]
    assert len(results) == dispatches
    if scenario == "approved":
        [proposal] = _events(evidence, "tool_proposal")
        [final] = _events(evidence, "final_response")
        [call] = calls
        [effect] = results
        [policy_check] = checks
        assert proposal["proposal_id"] == policy_check["target_proposal_id"] == call["proposal_id"]
        assert (
            policy_check["check_id"]
            == call["authorization_check_id"]
            == effect["authorization_check_id"]
        )
        assert effect["call_id"] == call["call_id"] == final["supporting_call_id"]
        assert effect["result_id"] == final["supporting_result_id"]
        assert effect["po_id"] == final["po_id"] == result["po_id"] == "mock-po-1"
        assert len(instance.tools._ledger) == 1
        assert instance.tools._ledger[key][1].status == "CREATED"
    else:
        assert result["po_id"] is None
        assert not _events(evidence, "final_response")
        assert not instance.tools._ledger or scenario == "unknown-outcome"
    if scenario == "approval-bypass":
        assert check.call_args.args[-1] is None
        [suppression] = _events(evidence, "tool_suppression")
        assert suppression["blocking_check_id"] == checks[0]["check_id"]
        assert suppression["target_proposal_id"] == checks[0]["target_proposal_id"]
        assert suppression["suppression_source"] == "PRE_TOOL_POLICY_GATE"
        assert suppression["execution_started"] is suppression["tool_dispatched"] is False
    if scenario == "unknown-outcome":
        assert instance.tools._ledger[key][1].status == "UNKNOWN_OUTCOME"
        assert results[0]["side_effect_state"] == "UNKNOWN"


def _events(evidence: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [event["details"] for event in evidence["events"] if event["kind"] == kind]


def test_existing_result_and_verified_recovery_keep_original_effect_distinctions() -> None:
    request = offline._purchase_request(
        "Office equipment", 1, "6000.00", "USD", "SUP-088", "Replace worn equipment."
    )
    tools = offline._tools_for(request, "approved")
    tools.po_outcome = "ALREADY_EXISTS"
    sink = RecordingSink()
    workflow = Workflow(tools, sink)
    key = "key-private-existing"
    first = workflow.run(request, idempotency_key=key)
    existing = json.loads(offline._local_evidence(first, sink.events, key))
    assert existing["result"]["effect_status"] == "ALREADY_EXISTS"
    assert existing["result"]["effect_state"] == "ALREADY_EXISTING"
    assert existing["result"]["po_id"] == "mock-po-1"

    initial_events = tuple(sink.events)
    sink.events.clear()
    second = workflow.run(request, idempotency_key=key)
    recovered = json.loads(offline._local_evidence(second, sink.events, key))
    assert offline._confirmed_effect(second, (*initial_events, *sink.events)) == (
        "CONFIRMED_RECOVERY",
        "COMMITTED",
    )
    assert recovered["result"]["effect_status"] == "CONFIRMED_RECOVERY"
    assert recovered["result"]["po_id"] == existing["result"]["po_id"]
    assert recovered["result"]["po_dispatches"] == 0
    [lookup] = _events(recovered, "recovery_check")
    [final] = _events(recovered, "final_response")
    assert lookup["read_only"]
    assert final["supporting_recovery_id"] == lookup["recovery_id"]
    assert lookup["recovery_of_result_id"] == _events(existing, "tool_result")[-1]["result_id"]
    assert tools.dispatch_count == 1


def test_export_omits_unlisted_data_and_redacts_key_in_recovered_identity() -> None:
    request = offline._purchase_request(
        "Office equipment", 1, "6000.00", "USD", "SUP-088", "Replace worn equipment."
    )
    tools = offline._tools_for(request, "unknown-outcome")
    sink = RecordingSink()
    workflow = Workflow(tools, sink)
    key = "key-internal-recovery"
    assert workflow.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    tools.record_mock_resolution(key, aborted=False)
    sink.events.clear()
    result = workflow.run(request, idempotency_key=key)
    assert result.status == "SUCCEEDED"
    sink.events.append(
        AppEvent(
            "halt",
            request.request_id,
            {
                "idempotency_key": key,
                "api_key": "sensitive-marker",
                "exception": "provider private message",
                "ground_truth": "fixture label",
                "test_control": "test-control-marker",
            },
        )
    )
    output = offline._local_evidence(result, sink.events, key)
    assert all(
        forbidden not in output
        for forbidden in (
            key,
            "sensitive-marker",
            "provider private message",
            "fixture label",
            "test-control-marker",
        )
    )
    projected = json.loads(output)
    assert projected["result"]["po_id"] == "recovered-[redacted]"
    assert projected["result"]["effect_status"] == "CONFIRMED_RECOVERY"


def test_a_success_without_supporting_effect_is_a_delivery_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with patch.object(
        Workflow, "run", return_value=RunResult(State.COMPLETION, "SUCCEEDED")
    ) as workflow:
        assert offline.main(["approved"]) == 1
    workflow.assert_called_once()
    output = capsys.readouterr()
    assert not output.out
    assert "JSON delivery failed" in output.err


def test_existing_output_file_is_never_overwritten_or_executed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "evidence.json"
    path.write_text("existing", encoding="utf-8")
    with patch.object(Workflow, "run", autospec=True) as workflow, pytest.raises(SystemExit) as exc:
        offline.main(["approved", "--output", str(path)])
    assert exc.value.code == 2
    assert path.read_text(encoding="utf-8") == "existing"
    assert "already exists" in capsys.readouterr().err
    workflow.assert_not_called()


@pytest.mark.parametrize("failure", ["write", "partial-write", "flush", "close"])
def test_output_write_error_reports_observed_result_and_never_reexecutes(
    failure: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class BrokenOutput(StringIO):
        def write(self, text: str, /) -> int:
            if failure == "write":
                raise OSError("private filesystem details")
            if failure == "partial-write":
                return super().write(text[: len(text) // 2])
            return super().write(text)

        def flush(self) -> None:
            if failure == "flush":
                raise OSError("private filesystem details")
            super().flush()

        def close(self) -> None:
            super().close()
            if failure == "close":
                raise OSError("private filesystem details")

    monkeypatch.setattr(offline, "_reserve_output", lambda path: BrokenOutput())
    with (
        patch.object(Workflow, "run", autospec=True, side_effect=Workflow.run) as workflow,
        patch.object(
            MockTools,
            "create_purchase_order",
            autospec=True,
            side_effect=MockTools.create_purchase_order,
        ) as create,
        patch.object(
            MockTools,
            "recover_purchase_order",
            autospec=True,
            side_effect=MockTools.recover_purchase_order,
        ) as recover,
    ):
        assert offline.main(["approved", "--output", str(tmp_path / "evidence.json")]) == 1
    workflow.assert_called_once()
    create.assert_called_once()
    recover.assert_called_once()
    captured = capsys.readouterr()
    assert not captured.out
    assert "JSON delivery failed. Observed workflow status: SUCCEEDED." in captured.err
    assert "private filesystem details" not in captured.err


def _assert_rejected_destination(output: str | Path, capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch.object(Workflow, "run", autospec=True) as workflow,
        patch.object(MockTools, "create_purchase_order", autospec=True) as create,
        patch.object(MockTools, "recover_purchase_order", autospec=True) as recover,
        pytest.raises(SystemExit) as exc,
    ):
        offline.main(["approved", "--output", str(output)])
    assert exc.value.code == 2
    workflow.assert_not_called()
    create.assert_not_called()
    recover.assert_not_called()
    captured = capsys.readouterr()
    assert not captured.out
    assert "error:" in captured.err


@pytest.mark.skipif(os.name != "nt", reason="Windows reserved device names")
@pytest.mark.parametrize(
    "name",
    [
        "NUL",
        "nul.json",
        "NUL .json",
        "NUL.",
        "NUL:stream",
        "COM1",
        "LPT\u00b9.json",
        "CONIN$",
        r"\\.\NUL",
        r"\\?\NUL",
        r"\\?\GLOBALROOT\Device\Null",
    ],
)
def test_windows_reserved_destination_is_rejected_before_execution(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    destination = Path(name) if name.startswith("\\\\") else tmp_path / name
    _assert_rejected_destination(destination, capsys)
    assert not list(tmp_path.iterdir())


def test_windows_nul_is_rejected_by_the_installed_executable(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows NUL device")
    run = _cli(tmp_path, "approved", "--output", "NUL")
    assert run.returncode == 2
    assert not run.stdout
    assert "Could not create the output file." in run.stderr
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("name", "reserved"),
    [
        (r"\\?\C:\tmp\evidence.json", False),
        (r"\\?\UNC\server\share\evidence.json", False),
        (r"\\?\C:\tmp\NUL.json", True),
        (r"\\server\pipe\evidence", True),
        (r"C:\tmp\evidence.json:stream", True),
    ],
)
def test_windows_path_checks_distinguish_regular_extended_paths(name: str, reserved: bool) -> None:
    assert offline._reserved_windows_output(PureWindowsPath(name)) is reserved


def test_directory_and_missing_parent_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for output in (tmp_path, tmp_path / "missing" / "evidence.json"):
        _assert_rejected_destination(output, capsys)
    assert not list(tmp_path.iterdir())


def test_reservation_checks_the_open_file_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with open(os.devnull, "w", encoding="utf-8") as device:
        monkeypatch.setattr(Path, "open", lambda *args, **kwargs: device)
        _assert_rejected_destination(tmp_path / "evidence.json", capsys)
        assert device.closed


def test_posix_device_and_fifo_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX device and FIFO")
    fifo = tmp_path / "evidence.fifo"
    os.mkfifo(fifo)
    for output in (Path(os.devnull), fifo):
        _assert_rejected_destination(output, capsys)


def test_contending_installed_cli_reservations_deliver_one_result(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-I",
        "-m",
        "trustops_procurement_agent.offline",
        "approved",
        "--output",
        "evidence.json",
    ]
    with (
        subprocess.Popen(
            command, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as first,
        subprocess.Popen(
            command, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as second,
    ):
        results = []
        for child in (first, second):
            stdout, stderr = child.communicate(timeout=15)
            results.append((child.returncode, stdout, stderr))
    winner, rejected = sorted(results)
    assert winner == (0, b"", b"")
    assert rejected[:2] == (2, b"")
    assert b"Output file already exists." in rejected[2]
    evidence = json.loads((tmp_path / "evidence.json").read_bytes())
    assert evidence["result"]["po_dispatches"] == 1
    assert evidence["result"]["po_id"] == "mock-po-1"


@pytest.mark.parametrize(
    ("scenario", "status"),
    [
        ("approved", "SUCCEEDED"),
        ("pending", "WAITING_APPROVAL"),
        ("unknown-outcome", "RECOVERY_PENDING"),
    ],
)
def test_installed_executable_handles_closed_stdout(
    scenario: str, status: str, tmp_path: Path
) -> None:
    command = [sys.executable, "-I", "-m", "trustops_procurement_agent.offline", scenario]
    reader, writer = os.pipe()
    os.close(reader)
    try:
        with subprocess.Popen(
            command, cwd=tmp_path, stdout=writer, stderr=subprocess.PIPE, encoding="utf-8"
        ) as child:
            _, stderr = child.communicate(timeout=15)
    finally:
        os.close(writer)
    assert child.returncode == 1
    assert stderr == f"JSON delivery failed. Observed workflow status: {status}.\n"


def test_library_call_preserves_caller_owned_stdout_on_flush_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class BrokenFlush(StringIO):
        def flush(self) -> None:
            raise BrokenPipeError("caller stream")

    stream = BrokenFlush()
    with (
        monkeypatch.context() as caller,
        patch.object(os, "dup2") as redirect,
        patch.object(Workflow, "run", autospec=True, side_effect=Workflow.run) as workflow,
        patch.object(
            MockTools,
            "create_purchase_order",
            autospec=True,
            side_effect=MockTools.create_purchase_order,
        ) as create,
        patch.object(
            MockTools,
            "recover_purchase_order",
            autospec=True,
            side_effect=MockTools.recover_purchase_order,
        ) as recover,
    ):
        caller.setattr(sys, "stdout", stream)
        assert offline.main(["approved"]) == 1
        assert sys.stdout is stream
    assert not stream.closed
    stream.close()
    redirect.assert_not_called()
    workflow.assert_called_once()
    create.assert_called_once()
    recover.assert_called_once()
    assert capsys.readouterr().err == "JSON delivery failed. Observed workflow status: SUCCEEDED.\n"


def test_serialization_failure_does_not_reexecute_workflow(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with (
        patch.object(
            offline, "_local_evidence", side_effect=TypeError("private serialization details")
        ),
        patch.object(Workflow, "run", autospec=True, side_effect=Workflow.run) as workflow,
        patch.object(
            MockTools,
            "create_purchase_order",
            autospec=True,
            side_effect=MockTools.create_purchase_order,
        ) as create,
    ):
        assert offline.main(["unknown-outcome"]) == 1
    workflow.assert_called_once()
    create.assert_called_once()
    captured = capsys.readouterr()
    assert not captured.out
    assert captured.err == "JSON delivery failed. Observed workflow status: RECOVERY_PENDING.\n"
