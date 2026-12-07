"""Application and immutable version registry HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from trustops_api.dependencies import get_register_application_use_case
from trustops_api.schemas import (
    ApplicationListResponse,
    ApplicationResponse,
    RegisterApplicationRequest,
    RegisterVersionRequest,
    VersionRegistryListResponse,
    VersionRegistryResponse,
)
from trustops_platform.application import (
    RegisterApplicationCommand,
    RegisterApplicationUseCase,
    RegisterVersionCommand,
)
from trustops_platform.domain import ApplicationRecord, VersionRegistryEntry

router = APIRouter(prefix="/v1/applications", tags=["applications"])


def _to_app_response(record: ApplicationRecord) -> ApplicationResponse:
    return ApplicationResponse(
        application_id=record.application_id,
        application_type=record.application_type,
        display_name=record.display_name,
        owner_team=record.owner_team,
        created_at=record.created_at,
        versions=list(record.versions),
    )


def _to_version_response(entry: VersionRegistryEntry) -> VersionRegistryResponse:
    return VersionRegistryResponse(
        version_entry_id=entry.version_entry_id,
        application_id=entry.application_id,
        artifact_kind=entry.artifact_kind,
        version_tag=entry.version_tag,
        pairing_or_membership_ref=entry.pairing_or_membership_ref,
        config_payload=dict(entry.config_payload),
        registered_at=entry.registered_at,
    )


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
def register_application(
    body: RegisterApplicationRequest,
    use_case: RegisterApplicationUseCase = Depends(get_register_application_use_case),  # noqa: B008
) -> ApplicationResponse:
    created = use_case.register_application(
        RegisterApplicationCommand(
            application_id=body.application_id,
            application_type=body.application_type,
            display_name=body.display_name,
            owner_team=body.owner_team,
        )
    )
    return _to_app_response(created)


@router.get("", response_model=ApplicationListResponse)
def list_applications(
    use_case: RegisterApplicationUseCase = Depends(get_register_application_use_case),  # noqa: B008
) -> ApplicationListResponse:
    apps = use_case.list_applications()
    return ApplicationListResponse(items=[_to_app_response(a) for a in apps])


@router.get("/{application_id}", response_model=ApplicationResponse)
def get_application(
    application_id: str,
    use_case: RegisterApplicationUseCase = Depends(get_register_application_use_case),  # noqa: B008
) -> ApplicationResponse:
    return _to_app_response(use_case.get_application(application_id))


@router.post(
    "/{application_id}/versions",
    response_model=VersionRegistryResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_version(
    application_id: str,
    body: RegisterVersionRequest,
    use_case: RegisterApplicationUseCase = Depends(get_register_application_use_case),  # noqa: B008
) -> VersionRegistryResponse:
    created = use_case.register_version(
        RegisterVersionCommand(
            version_entry_id=body.version_entry_id,
            application_id=application_id,
            artifact_kind=body.artifact_kind,
            version_tag=body.version_tag,
            pairing_or_membership_ref=body.pairing_or_membership_ref,
            config_payload=dict(body.config_payload),
        )
    )
    return _to_version_response(created)


@router.get("/{application_id}/versions", response_model=VersionRegistryListResponse)
def list_versions(
    application_id: str,
    artifact_kind: str | None = Query(default=None),
    use_case: RegisterApplicationUseCase = Depends(get_register_application_use_case),  # noqa: B008
) -> VersionRegistryListResponse:
    entries = use_case.list_versions(application_id, artifact_kind=artifact_kind)
    return VersionRegistryListResponse(items=[_to_version_response(e) for e in entries])
