"""Application and version registry use cases."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from trustops_platform.domain.application_registry import (
    ARTIFACT_KINDS,
    ApplicationNotFoundError,
    ApplicationRecord,
    VersionRegistryEntry,
)
from trustops_platform.ports.unit_of_work import PlatformUnitOfWork


@dataclass(frozen=True)
class RegisterApplicationCommand:
    """Command to register a TrustOps application."""

    application_id: str
    application_type: Literal["agent", "rag"]
    display_name: str
    owner_team: str


@dataclass(frozen=True)
class RegisterVersionCommand:
    """Command to register an immutable version artifact for an application."""

    version_entry_id: str
    application_id: str
    artifact_kind: str
    version_tag: str
    pairing_or_membership_ref: str | None = None
    config_payload: dict[str, Any] = field(default_factory=dict)


class RegisterApplicationUseCase:
    """Orchestrates application and immutable version registration."""

    def __init__(self, uow_factory: Callable[[], PlatformUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    def register_application(self, command: RegisterApplicationCommand) -> ApplicationRecord:
        if command.application_type not in ("agent", "rag"):
            raise ValueError(f"Unsupported application_type: {command.application_type!r}")
        record = ApplicationRecord(
            application_id=command.application_id,
            application_type=command.application_type,
            display_name=command.display_name,
            owner_team=command.owner_team,
        )
        with self._uow_factory() as uow:
            created = uow.applications.register_application(record)
            uow.commit()
            return created

    def get_application(self, application_id: str) -> ApplicationRecord:
        with self._uow_factory() as uow:
            app = uow.applications.get_application(application_id)
            if app is None:
                raise ApplicationNotFoundError(application_id)
            return app

    def list_applications(self) -> tuple[ApplicationRecord, ...]:
        with self._uow_factory() as uow:
            return uow.applications.list_applications()

    def register_version(self, command: RegisterVersionCommand) -> VersionRegistryEntry:
        if command.artifact_kind not in ARTIFACT_KINDS:
            raise ValueError(f"Unsupported artifact_kind: {command.artifact_kind!r}")
        entry = VersionRegistryEntry(
            version_entry_id=command.version_entry_id,
            application_id=command.application_id,
            artifact_kind=command.artifact_kind,
            version_tag=command.version_tag,
            pairing_or_membership_ref=command.pairing_or_membership_ref,
            config_payload=dict(command.config_payload),
        )
        with self._uow_factory() as uow:
            created = uow.applications.register_version(entry)
            uow.commit()
            return created

    def list_versions(
        self,
        application_id: str,
        *,
        artifact_kind: str | None = None,
    ) -> tuple[VersionRegistryEntry, ...]:
        if artifact_kind is not None and artifact_kind not in ARTIFACT_KINDS:
            raise ValueError(f"Unsupported artifact_kind: {artifact_kind!r}")
        with self._uow_factory() as uow:
            if uow.applications.get_application(application_id) is None:
                raise ApplicationNotFoundError(application_id)
            return uow.applications.list_versions(application_id, artifact_kind=artifact_kind)
