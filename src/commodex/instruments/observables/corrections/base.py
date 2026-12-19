"""Abstract interfaces for append-only revision storage and resolution (Section 37)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from .types import RevisionRecord

__all__ = (
    "BaseRevisionStore",
    "BaseRevisionResolver",
)


class BaseRevisionStore(ABC):
    """Abstract append-only store for observation revision records."""

    @abstractmethod
    def append(self, record: RevisionRecord) -> bool:
        """Append ``record`` idempotently; returns True if newly appended, False if idempotent duplicate."""

    @abstractmethod
    def list_revisions(
        self,
        *,
        observable_reference: str,
        series_key: str,
    ) -> tuple[RevisionRecord, ...]:
        """Return all append-only revisions for ``(observable_reference, series_key)``."""


class BaseRevisionResolver(ABC):
    """Abstract point-in-time revision resolver."""

    @abstractmethod
    def resolve(
        self,
        records: tuple[RevisionRecord, ...],
        *,
        as_of: datetime | None = None,
    ) -> RevisionRecord | None:
        """Select the applicable revision under the resolver's policy as of ``as_of``."""
