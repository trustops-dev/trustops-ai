"""Port interface for registered applications and version registry entries."""

from __future__ import annotations

from typing import Protocol

from trustops_platform.domain.application_registry import (
    ApplicationRecord,
    VersionRegistryEntry,
)


class ApplicationRepository(Protocol):
    """Persistence contract for applications and immutable version registry records."""

    def register_application(self, application: ApplicationRecord) -> ApplicationRecord:
        """Persist a new application or raise ApplicationAlreadyExistsError."""
        ...

    def get_application(self, application_id: str) -> ApplicationRecord | None:
        """Fetch an application by ID, or return None if absent."""
        ...

    def list_applications(self) -> tuple[ApplicationRecord, ...]:
        """List registered applications ordered deterministically."""
        ...

    def register_version(self, entry: VersionRegistryEntry) -> VersionRegistryEntry:
        """Persist an immutable version registry entry."""
        ...

    def list_versions(
        self,
        application_id: str,
        *,
        artifact_kind: str | None = None,
    ) -> tuple[VersionRegistryEntry, ...]:
        """List registered version artifacts for an application."""
        ...
