"""Domain models and exceptions for registered applications and version artifacts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

ApplicationType = Literal["agent", "rag"]

ARTIFACT_KINDS: frozenset[str] = frozenset(
    {
        "agent_version",
        "prompt_template_version",
        "configured_model_id",
        "effective_config_ref",
        "retriever_version",
        "corpus_version",
        "index_version",
        "chunker_version",
        "selector_version",
        "policy_kb_version",
        "policy_bundle_version",
        "tool_contract_version",
        "decision_config_version",
    }
)


class ApplicationAlreadyExistsError(Exception):
    """Raised when registering an application ID that already exists."""

    def __init__(self, application_id: str) -> None:
        super().__init__(f"Application {application_id!r} already exists.")
        self.application_id = application_id


class ApplicationNotFoundError(Exception):
    """Raised when a referenced application_id does not exist."""

    def __init__(self, application_id: str) -> None:
        super().__init__(f"Application {application_id!r} was not found.")
        self.application_id = application_id


class VersionRegistryConflictError(Exception):
    """Raised when an immutable version registry entry conflicts with an existing one."""

    def __init__(self, application_id: str, artifact_kind: str, version_tag: str) -> None:
        super().__init__(
            f"Version entry ({application_id!r}, {artifact_kind!r}, {version_tag!r}) already exists."
        )
        self.application_id = application_id
        self.artifact_kind = artifact_kind
        self.version_tag = version_tag


@dataclass(frozen=True)
class ApplicationRecord:
    """Registered TrustOps AI application."""

    application_id: str
    application_type: ApplicationType
    display_name: str
    owner_team: str
    created_at: datetime | None = None
    versions: tuple[str, ...] = ()


@dataclass(frozen=True)
class VersionRegistryEntry:
    """Immutable version registry artifact linked to an application."""

    version_entry_id: str
    application_id: str
    artifact_kind: str
    version_tag: str
    pairing_or_membership_ref: str | None = None
    config_payload: dict[str, Any] = field(default_factory=dict)
    registered_at: datetime | None = None
