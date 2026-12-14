"""Week 3 pre-tool policy contract test stub route (SA-07)."""

from __future__ import annotations

from typing import Literal, cast

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from trustops_api.bootstrap import AppContainer
from trustops_api.dependencies import get_container
from trustops_api.schemas import PreToolPolicyCheckRequest, PreToolPolicyCheckResponse
from trustops_sdk.trustops_sdk import PreToolPolicyStubClient

router = APIRouter(prefix="/v1/policy", tags=["policy-stub"])

_STUB_ALLOWED_ENVIRONMENTS = frozenset({"dev", "test", "ci"})
_STUB_NOTICE = (
    "STUB_CONTRACT_TEST only (Week 3 transport contract); "
    "NOT Mohamed's Week 6 ONLINE_PRE_TOOL governance engine."
)


@router.post("/check", response_model=PreToolPolicyCheckResponse)
def pre_tool_policy_check(
    body: PreToolPolicyCheckRequest,
    container: AppContainer = Depends(get_container),  # noqa: B008
) -> PreToolPolicyCheckResponse | JSONResponse:
    """
    Week 3 Pre-Tool Policy Contract Test Stub (`SA-07`).

    Strictly permitted only in `dev`, `test`, and `ci` (forbidden in `staging` and `prod`)
    and explicitly stamped `check_mode = 'STUB_CONTRACT_TEST'`.
    """
    if (
        body.environment not in _STUB_ALLOWED_ENVIRONMENTS
        or container.environment not in _STUB_ALLOWED_ENVIRONMENTS
    ):
        return JSONResponse(
            status_code=403,
            content={
                "code": "ERR_POLICY_CHECK_MODE_INVALID",
                "detail": (
                    "STUB_CONTRACT_TEST pre-tool stub is only permitted in "
                    "dev/test/ci environments (forbidden in staging and prod)."
                ),
            },
        )
    if body.check_mode != "STUB_CONTRACT_TEST":
        return JSONResponse(
            status_code=422,
            content={
                "code": "ERR_POLICY_CHECK_MODE_INVALID",
                "detail": (
                    "Week 3 policy check endpoint only supports check_mode='STUB_CONTRACT_TEST'."
                ),
            },
        )
    proposal_id = body.authorization_snapshot.get("proposal_id")
    if (
        not isinstance(proposal_id, str)
        or not proposal_id.strip()
        or "tool_name" not in body.authorization_snapshot
        or "checked_policy_stage" not in body.authorization_snapshot
    ):
        return JSONResponse(
            status_code=422,
            content={
                "code": "ERR_INVALID_REQUEST",
                "detail": (
                    "authorization_snapshot must include a non-empty string proposal_id, "
                    "tool_name, and checked_policy_stage."
                ),
            },
        )

    stub = PreToolPolicyStubClient(
        environment=body.environment,
        policy_bundle_version=body.policy_bundle_version,
        policy_kb_version=body.policy_kb_version,
    )
    result = stub.evaluate_pre_tool_stub(
        check_id=body.check_id,
        authorization_snapshot=body.authorization_snapshot,
        simulate_verdict=body.simulate_verdict,
    )
    return PreToolPolicyCheckResponse(
        check_id=str(result["check_id"]),
        target_proposal_id=str(result["target_proposal_id"]),
        policy_bundle_version=str(result["policy_bundle_version"]),
        policy_kb_version=str(result["policy_kb_version"]),
        check_mode="STUB_CONTRACT_TEST",
        evaluated_policies=list(result["evaluated_policies"]),
        authorization_snapshot=dict(result["authorization_snapshot"]),
        action_verdict=cast(Literal["ALLOW", "BLOCK"], result["action_verdict"]),
        verdict_basis=str(result["verdict_basis"]),
        stub_notice=_STUB_NOTICE,
    )
