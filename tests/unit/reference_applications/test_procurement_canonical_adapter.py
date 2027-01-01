"""Mission 3C partial request and reference-policy projection controls."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.canonical_adapter import (
    build_observed_reference_policy_result,
    build_observed_request,
    build_projection_document,
    project_observed_lifecycle,
    project_review_evidence,
)
from trustops_procurement_agent.policy_review import ProcurementPolicyReview
from trustops_procurement_agent.producer_observations import Admission, Observation, Return
from trustops_procurement_agent.workflow import PolicyResult, Workflow
from trustops_sdk import SdkConfig, TrustOpsClient
from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter

from .test_procurement_scaffold import fixtures


def test_json_admission_preserves_money_and_null(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    request = tmp_path / "request.json"
    request.write_text(
        json.dumps(
            {
                "item_description": "Office equipment",
                "quantity": 1,
                "total_amount": "6000.0",
                "currency": "USD",
                "supplier_id": "SUP-088",
                "justification": "Synthetic replacement",
            }
        ),
        encoding="utf-8",
    )
    observations: list[Observation] = []
    assert offline.main(["--request", str(request)], observations=observations) == 3
    capsys.readouterr()
    req, metadata = build_observed_request(observations[0])
    assert req["user_query"] is None
    assert req["structured_input"]["total_amount"] == "6000.00"
    links = req["normalization_provenance"]["raw_to_normalized_field_links"]
    amount = next(link for link in links if link["field_name"] == "total_amount")
    assert amount["admitted_raw_value"] == "6000.0"
    assert amount["source_field_path"] == "/total_amount"
    assert amount["source_type"] == "SYNTHETIC_JSON_FILE"
    assert metadata["raw_user_query"]["status"] == "NOT_APPLICABLE_STRUCTURED_INPUT"
    assert "justification" not in req["structured_input"]
    admission = observations[0].fact
    assert isinstance(admission, Admission)
    assert admission.approval_justification == "Synthetic replacement"


@pytest.mark.parametrize("ref", ["D:/private/request.json", "/tmp/request.json", "file:input.json"])
def test_unsafe_source_rejected(ref: str, capsys: pytest.CaptureFixture[str]) -> None:
    observations: list[Observation] = []
    offline.main(["approved"], observations=observations)
    capsys.readouterr()
    with pytest.raises(ValueError, match="unsafe source_ref"):
        build_observed_request(observations[0], source_ref=ref)


def test_fixture_source_and_initial_observation(capsys: pytest.CaptureFixture[str]) -> None:
    observations: list[Observation] = []
    offline.main(["approved"], observations=observations)
    capsys.readouterr()
    req, _ = build_observed_request(observations[0])
    links = req["normalization_provenance"]["raw_to_normalized_field_links"]
    assert {link["source_type"] for link in links} == {"PROGRAMMATIC_FIXTURE"}
    with pytest.raises(ValueError, match="Initial"):
        build_observed_request(replace(observations[0], sequence=2))
    with pytest.raises(ValueError, match="Initial"):
        build_observed_request(observations[-1])


def test_observed_reference_only_contract(capsys: pytest.CaptureFixture[str]) -> None:
    observations: list[Observation] = []
    offline.main(["approved"], observations=observations)
    capsys.readouterr()
    req, metadata = build_observed_request(observations[0])
    policy = next(
        observation
        for observation in observations
        if isinstance(observation.fact, Return)
        and observation.fact.call.operation == "search_policy"
    )
    config = SdkConfig(
        api_base_url="http://localhost",
        application_id="procurement",
        application_type="agent",
        environment="test",
    )
    with (
        TrustOpsClient(config) as client,
        client.start_trace(request=req, metadata_availability=metadata) as context,
    ):
        emitter = ProcurementRuntimeEmitter(context)
        result = build_observed_reference_policy_result(emitter, policy)
        assert result["status"] == "MATCHED"
        assert result["data"]["query"] is None
        assert result["data"]["matches"] is None
        assert result["data"]["policy_id"] == "synthetic-policy"
        with pytest.raises(ValueError, match="Observed policy return"):
            build_observed_reference_policy_result(emitter, observations[0])


def test_typed_runtime_source() -> None:
    request, tools = fixtures()
    observations: list[Observation] = []
    Workflow(tools, observations=observations).run(request, idempotency_key="synthetic-key")
    req, _ = build_observed_request(observations[0])
    links = req["normalization_provenance"]["raw_to_normalized_field_links"]
    assert {link["source_type"] for link in links} == {"TYPED_RUNTIME_OBJECT"}
    assert {link["source_ref"] for link in links} == {"runtime:purchase-request"}


@pytest.mark.parametrize(
    ("scenario", "expected_status", "dispatches"),
    [
        ("approved", "SUCCEEDED", 1),
        ("approval-bypass", "BLOCKED", 0),
        ("pending", "WAITING_APPROVAL", 0),
        ("ineligible", "BLOCKED", 0),
        ("unknown-outcome", "RECOVERY_PENDING", 1),
    ],
)
def test_request_projection_preserves_observed_business_result(
    scenario: str, expected_status: str, dispatches: int, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline_code = offline.main([scenario])
    baseline = json.loads(capsys.readouterr().out)
    observations: list[Observation] = []
    observed_code = offline.main([scenario], observations=observations)
    observed = json.loads(capsys.readouterr().out)
    assert observed_code == baseline_code
    assert baseline["result"] == observed["result"]
    assert observed["result"]["status"] == expected_status
    assert observed["result"]["po_dispatches"] == dispatches
    request, _ = build_observed_request(observations[0])
    assert request["request_id"] == observations[0].request_id


def test_local_projection_lifecycle(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    destination = tmp_path / "projection.json"
    observations: list[Observation] = []
    assert (
        offline.main(
            ["pending", "--projection-output", str(destination)], observations=observations
        )
        == 3
    )
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out)["result"]["status"] == "WAITING_APPROVAL"
    document = json.loads(destination.read_text(encoding="utf-8"))
    envelope = document["sdk_projection_envelope"]
    assert envelope["is_partial_walkthrough"] is True
    assert envelope["trace_id"] == observations[0].trace_id
    assert envelope["request"]["user_query"] is None
    assert [event["event_type"] for event in envelope["events"]] == ["tool_call", "tool_result"] * 5
    assert envelope["versions"]["policy_kb_version"] == "policy-kb-v1"
    assert document["projection_kind"] == "PARTIAL_D1_READS_APPROVAL_D2_D3"
    assert envelope["metadata_availability"]["search_policy_full_content"]["status"] == (
        "UNAVAILABLE_IN_STUB_CONTRACT_TEST"
    )
    [record] = document["policy_results"]
    assert record["result_payload"]["data"]["result_detail_level"] == "REFERENCE_ONLY"
    assert record["returned_ns"] >= record["invoked_ns"]
    assert {
        link["source_ref"]
        for link in envelope["request"]["normalization_provenance"]["raw_to_normalized_field_links"]
    } == {"fixture:scenario-pending"}


def test_projection_failure_preserves_existing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    destination = tmp_path / "existing.json"
    destination.write_text("existing", encoding="utf-8")
    assert offline.main(["pending", "--projection-output", str(destination)]) == 3
    output = capsys.readouterr()
    assert "Partial evidence projection failed" in output.err
    assert json.loads(output.out)["result"]["status"] == "WAITING_APPROVAL"
    assert destination.read_text(encoding="utf-8") == "existing"


def test_mixed_observations_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    observations: list[Observation] = []
    offline.main(["pending"], observations=observations)
    capsys.readouterr()
    observations[-1] = replace(observations[-1], execution_id="different")
    with pytest.raises(ValueError, match="one ordered execution"):
        build_projection_document(observations)


def test_source_backed_review_preserves_observed_evidence() -> None:
    request, _ = fixtures()
    evidence = ProcurementPolicyReview().search_policy(request)
    projected = project_review_evidence(evidence)
    assert projected["projection_kind"] == "SOURCE_BACKED_REVIEW"
    assert projected["status"] == evidence.result.status == "MATCHED"
    assert projected["returned_count"] == len(evidence.matches)
    assert projected["matches"][0]["text"] == evidence.matches[0].document.text
    assert projected["matches"][0]["rank"] == evidence.matches[0].rank
    assert "query" in projected["unavailable_canonical_fields"]
    assert "requested_top_k" in projected["unavailable_canonical_fields"]


@pytest.mark.parametrize("status", ["NO_MATCH", "ERROR"])
def test_observed_policy_negative_result(status: str) -> None:
    request, tools = fixtures()
    tools.policy = PolicyResult(status, "MISSING", "", "policy-kb-v1", "")
    observations: list[Observation] = []
    workflow = Workflow(tools, observations=observations)
    outcome = workflow.run(request, idempotency_key="synthetic-key")
    assert outcome.status == "BLOCKED"
    document = build_projection_document(observations)
    [record] = document["policy_results"]
    if status == "NO_MATCH":
        assert record["result_payload"]["status"] == "NO_MATCH"
        assert record["result_payload"]["data"]["policy_id"] is None
    else:
        assert record["result_payload"] is None
        assert record["observed_status"] == "ERROR"


@pytest.mark.parametrize("scenario", offline.SCENARIOS)
def test_local_lifecycle_preserves_observed_outcome(
    scenario: str, capsys: pytest.CaptureFixture[str]
) -> None:
    observations: list[Observation] = []
    baseline_code = offline.main([scenario])
    baseline = json.loads(capsys.readouterr().out)
    observed_code = offline.main([scenario], observations=observations)
    observed = json.loads(capsys.readouterr().out)
    assert baseline_code == observed_code
    assert baseline["result"] == observed["result"]
    lifecycle = project_observed_lifecycle(observations)
    document = build_projection_document(observations)
    assert document["observed_lifecycle"] == lifecycle
    for row in lifecycle:
        source = observations[row["sequence"] - 1]
        assert row["observed_ns"] == source.observed_ns
        assert row["request_revision"] == source.revision
    assert [row["sequence"] for row in lifecycle] == sorted(row["sequence"] for row in lifecycle)
    outcomes = [row for row in lifecycle if row["kind"] == "business_outcome"]
    assert outcomes[-1]["status"] == observed["result"]["status"]
    assert lifecycle[-1]["kind"] == "delivery"
    assert lifecycle[-1]["successful"] is True

    output = observations[-1].output
    assert output is not None
    assert lifecycle[-1]["output_sha256"] == output.text_sha256
    assert lifecycle[-1]["observed_output_references"] == {
        "check_id": output.check_id,
        "call_id": output.call_id,
        "result_id": output.result_id,
        "recovery_id": output.recovery_id,
    }
