"""External fixing provider socket and in-memory fixing store (Section 30)."""

from __future__ import annotations

from threading import RLock
from typing import Protocol, runtime_checkable

from ..types import ObservationKey
from .fixing_record import FixingRecord

__all__ = (
    "FixingProviderProtocol",
    "InMemoryFixingProvider",
)


@runtime_checkable
class FixingProviderProtocol(Protocol):
    """Pluggable external provider supplying fixing records for contractual resolution."""

    @property
    def provider_id(self) -> str: ...

    def get_fixings(
        self,
        observable_reference: str,
        *,
        observation_key: ObservationKey | None = None,
    ) -> tuple[FixingRecord, ...]: ...


class InMemoryFixingProvider:
    """Thread-safe in-memory :class:`FixingProviderProtocol` implementation."""

    def __init__(self, provider_id: str = "in_memory_fixings") -> None:
        self._provider_id = provider_id
        self._lock = RLock()
        self._records: list[FixingRecord] = []

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def add(self, record: FixingRecord) -> None:
        if not isinstance(record, FixingRecord):
            raise TypeError("record must be a FixingRecord")
        with self._lock:
            self._records.append(record)

    def add_many(self, records: tuple[FixingRecord, ...] | list[FixingRecord]) -> None:
        for r in records:
            self.add(r)

    def get_fixings(
        self,
        observable_reference: str,
        *,
        observation_key: ObservationKey | None = None,
    ) -> tuple[FixingRecord, ...]:
        with self._lock:
            return tuple(
                r
                for r in self._records
                if r.observable_reference == observable_reference
                and (observation_key is None or r.observation_key == observation_key)
            )
