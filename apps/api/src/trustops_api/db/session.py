"""SQLAlchemy 2.0 engine, session factory, and FastAPI dependency helpers."""

from __future__ import annotations

import os
import re
from collections.abc import Generator
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

_SCHEMA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs to use the SQLAlchemy psycopg v3 driver."""
    stripped = url.strip()
    if stripped.startswith("postgresql+psycopg://"):
        return stripped
    if stripped.startswith("postgresql://"):
        return "postgresql+psycopg://" + stripped[len("postgresql://") :]
    if stripped.startswith("postgres://"):
        return "postgresql+psycopg://" + stripped[len("postgres://") :]
    return stripped


def create_db_engine(
    database_url: str | None = None,
    *,
    schema: str | None = None,
) -> Engine:
    """Create a SQLAlchemy 2.0 Engine with pool_pre_ping and optional schema isolation."""
    raw_url = database_url if database_url is not None else os.environ.get("DATABASE_URL")
    if not raw_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    normalized_url = normalize_database_url(raw_url)
    connect_args: dict[str, Any] = {}
    if schema is not None:
        if not _SCHEMA_NAME_RE.fullmatch(schema):
            raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")
        connect_args["options"] = f"-c search_path={schema}"
    return create_engine(
        normalized_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build a configured SQLAlchemy 2.0 sessionmaker bound to `engine`."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def iter_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy Session and ensure clean closure."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_db_session(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a request-scoped SQLAlchemy Session."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    yield from iter_db_session(session_factory)
