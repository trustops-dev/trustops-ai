"""SQLAlchemy Unit of Work implementation for TrustOps platform-core."""

from __future__ import annotations

from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session, sessionmaker

from trustops_platform.ports.application_repository import ApplicationRepository
from trustops_platform.ports.trace_repository import TraceRepository

from .application_repository import PostgresApplicationRepository
from .trace_repository import PostgresTraceRepository


class SqlAlchemyPlatformUnitOfWork:
    """Transactional Unit of Work backed by a SQLAlchemy 2.0 Session."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._session: Session | None = None
        self._applications: PostgresApplicationRepository | None = None
        self._traces: PostgresTraceRepository | None = None

    @property
    def applications(self) -> ApplicationRepository:
        if self._applications is None:
            raise RuntimeError("SqlAlchemyPlatformUnitOfWork must be entered via 'with uow:'.")
        return self._applications

    @property
    def traces(self) -> TraceRepository:
        if self._traces is None:
            raise RuntimeError("SqlAlchemyPlatformUnitOfWork must be entered via 'with uow:'.")
        return self._traces

    @property
    def session(self) -> Session:
        """Expose the active SQLAlchemy Session inside the Unit of Work context."""
        if self._session is None:
            raise RuntimeError("SqlAlchemyPlatformUnitOfWork must be entered via 'with uow:'.")
        return self._session

    def __enter__(self) -> Self:
        self._session = self._session_factory()
        self._applications = PostgresApplicationRepository(self._session)
        self._traces = PostgresTraceRepository(self._session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                self._session.rollback()
        finally:
            self._session.close()
            self._session = None
            self._applications = None
            self._traces = None

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()
