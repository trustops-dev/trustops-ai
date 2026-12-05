"""Centralized SQLAlchemy MetaData registry for TrustOps API."""

from __future__ import annotations

from sqlalchemy import MetaData

from trustops_platform.adapters.postgres.models import PlatformBase

PLATFORM_METADATA: MetaData = PlatformBase.metadata


def collect_metadata() -> list[MetaData]:
    """Return all SQLAlchemy MetaData objects owned by active API modules."""
    return [PLATFORM_METADATA]
