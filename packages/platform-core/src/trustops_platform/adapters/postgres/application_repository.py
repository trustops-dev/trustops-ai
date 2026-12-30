"""PostgreSQL implementation of ApplicationRepository."""

from __future__ import annotations

from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trustops_platform.domain.application_registry import (
    ApplicationAlreadyExistsError,
    ApplicationNotFoundError,
    ApplicationRecord,
    VersionRegistryConflictError,
    VersionRegistryEntry,
)

from .models import ApplicationModel, TraceModel, VersionRegistryModel


def _to_application_record(
    row: ApplicationModel,
    *,
    versions: tuple[str, ...] = (),
) -> ApplicationRecord:
    return ApplicationRecord(
        application_id=row.application_id,
        application_type=cast(Literal["agent", "rag"], row.application_type),
        display_name=row.display_name,
        owner_team=row.owner_team,
        created_at=row.created_at,
        versions=versions,
    )


def _to_version_entry(row: VersionRegistryModel) -> VersionRegistryEntry:
    return VersionRegistryEntry(
        version_entry_id=row.version_entry_id,
        application_id=row.application_id,
        artifact_kind=row.artifact_kind,
        version_tag=row.version_tag,
        pairing_or_membership_ref=row.pairing_or_membership_ref,
        config_payload=dict(row.config_payload_json),
        registered_at=row.registered_at,
    )


class PostgresApplicationRepository:
    """SQLAlchemy-backed repository for `applications` and `version_registry`."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def register_application(self, application: ApplicationRecord) -> ApplicationRecord:
        model = ApplicationModel(
            application_id=application.application_id,
            application_type=application.application_type,
            display_name=application.display_name,
            owner_team=application.owner_team,
        )
        try:
            with self._session.begin_nested():
                self._session.add(model)
                self._session.flush()
        except IntegrityError as exc:
            raise ApplicationAlreadyExistsError(application.application_id) from exc
        self._session.refresh(model)
        return _to_application_record(model)

    def _versions_by_application(
        self, application_id: str | None = None
    ) -> dict[str, tuple[str, ...]]:
        grouped: dict[str, set[str]] = {}
        app_ver_expr = TraceModel.versions_json["application_version"].astext
        trace_stmt = select(TraceModel.application_id, app_ver_expr).where(
            app_ver_expr.is_not(None), app_ver_expr != ""
        )
        if application_id is not None:
            trace_stmt = trace_stmt.where(TraceModel.application_id == application_id)
        for app_id, ver_tag in self._session.execute(trace_stmt.distinct()).all():
            if isinstance(ver_tag, str) and ver_tag:
                grouped.setdefault(str(app_id), set()).add(ver_tag)

        reg_stmt = select(
            VersionRegistryModel.application_id, VersionRegistryModel.version_tag
        ).where(VersionRegistryModel.artifact_kind == "agent_version")
        if application_id is not None:
            reg_stmt = reg_stmt.where(VersionRegistryModel.application_id == application_id)
        for app_id, ver_tag in self._session.execute(reg_stmt.distinct()).all():
            if isinstance(ver_tag, str) and ver_tag:
                grouped.setdefault(str(app_id), set()).add(ver_tag)

        return {app_id: tuple(sorted(tags)) for app_id, tags in grouped.items()}

    def get_application(self, application_id: str) -> ApplicationRecord | None:
        row = self._session.get(ApplicationModel, application_id)
        if row is None:
            return None
        versions = self._versions_by_application(application_id).get(application_id, ())
        return _to_application_record(row, versions=versions)

    def list_applications(self) -> tuple[ApplicationRecord, ...]:
        stmt = select(ApplicationModel).order_by(ApplicationModel.application_id.asc())
        rows = self._session.scalars(stmt).all()
        versions_by_app = self._versions_by_application()
        return tuple(
            _to_application_record(row, versions=versions_by_app.get(row.application_id, ()))
            for row in rows
        )

    def register_version(self, entry: VersionRegistryEntry) -> VersionRegistryEntry:
        if self._session.get(ApplicationModel, entry.application_id) is None:
            raise ApplicationNotFoundError(entry.application_id)

        model = VersionRegistryModel(
            version_entry_id=entry.version_entry_id,
            application_id=entry.application_id,
            artifact_kind=entry.artifact_kind,
            version_tag=entry.version_tag,
            pairing_or_membership_ref=entry.pairing_or_membership_ref,
            config_payload_json=dict(entry.config_payload),
        )
        try:
            with self._session.begin_nested():
                self._session.add(model)
                self._session.flush()
        except IntegrityError as exc:
            raise VersionRegistryConflictError(
                entry.application_id, entry.artifact_kind, entry.version_tag
            ) from exc
        self._session.refresh(model)
        return _to_version_entry(model)

    def list_versions(
        self,
        application_id: str,
        *,
        artifact_kind: str | None = None,
    ) -> tuple[VersionRegistryEntry, ...]:
        stmt = select(VersionRegistryModel).where(
            VersionRegistryModel.application_id == application_id
        )
        if artifact_kind is not None:
            stmt = stmt.where(VersionRegistryModel.artifact_kind == artifact_kind)
        stmt = stmt.order_by(
            VersionRegistryModel.registered_at.asc(),
            VersionRegistryModel.version_entry_id.asc(),
        )
        rows = self._session.scalars(stmt).all()
        return tuple(_to_version_entry(row) for row in rows)
