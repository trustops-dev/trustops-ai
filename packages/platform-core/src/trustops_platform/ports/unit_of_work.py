"""Unit of Work port for platform-core transactional boundaries."""

from __future__ import annotations

from types import TracebackType
from typing import Protocol, Self

from .application_repository import ApplicationRepository
from .trace_repository import TraceRepository


class PlatformUnitOfWork(Protocol):
    """Transactional boundary exposing platform repositories."""

    @property
    def applications(self) -> ApplicationRepository: ...

    @property
    def traces(self) -> TraceRepository: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None:
        """Commit the active transaction."""
        ...

    def rollback(self) -> None:
        """Roll back the active transaction."""
        ...
