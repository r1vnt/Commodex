"""External inventory observation provider socket and registry (Section 20)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .types import InventoryCategory, InventoryObservation

__all__ = (
    "BaseInventoryObservable",
    "InventoryProviderProtocol",
    "InventoryObservationRegistry",
)


class BaseInventoryObservable(ABC):
    """Abstract base interface for commodity inventory observables."""

    @property
    @abstractmethod
    def facility_id(self) -> str:
        """Storage facility, warehouse, terminal, or reserve identifier."""

    @property
    @abstractmethod
    def category(self) -> InventoryCategory:
        """Inventory classification (working, cushion, on-warrant, off-warrant, in-transit, etc.)."""


@runtime_checkable
class InventoryProviderProtocol(Protocol):
    """Pluggable external provider socket supplying stock and storage inventory observations."""

    @property
    def provider_id(self) -> str: ...

    def get_inventory(
        self,
        facility_id: str,
        *,
        as_of_date: date,
        category: InventoryCategory | str | None = None,
    ) -> tuple[InventoryObservation, ...]: ...


class InventoryObservationRegistry:
    """Thread-safe registry for inventory observations and external stock providers."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[InventoryObservation] = []
        self._providers: list[InventoryProviderProtocol] = []

    def add(self, obs: InventoryObservation) -> None:
        if not isinstance(obs, InventoryObservation):
            raise TypeError("obs must be an InventoryObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: InventoryProviderProtocol) -> None:
        if not isinstance(provider, InventoryProviderProtocol):
            raise TypeError("provider must satisfy InventoryProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Inventory provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_observations(
        self,
        *,
        facility_id: str | None = None,
        commodity: str | None = None,
        category: InventoryCategory | str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[InventoryObservation, ...]:
        cat = InventoryCategory(str(category).strip().lower()) if category is not None else None
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if (facility_id is None or o.facility_id == facility_id)
                and (commodity is None or o.commodity.lower() == commodity.strip().lower())
                and (cat is None or o.category is cat)
                and (as_of_date is None or o.as_of_date == as_of_date)
            )
