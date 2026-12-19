"""External environmental observation provider socket and registry (Section 25)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .types import EnvironmentalCategory, EnvironmentalObservation

__all__ = (
    "BaseEnvironmentalObservable",
    "EnvironmentalProviderProtocol",
    "EnvironmentalObservationRegistry",
)


class BaseEnvironmentalObservable(ABC):
    """Abstract base interface for environmental observables."""

    @property
    @abstractmethod
    def category(self) -> EnvironmentalCategory:
        """Environmental observable category."""

    @property
    @abstractmethod
    def scheme_reference(self) -> str | None:
        """Applicable compliance or voluntary scheme reference."""


@runtime_checkable
class EnvironmentalProviderProtocol(Protocol):
    """Pluggable external provider socket supplying environmental observations and registry records."""

    @property
    def provider_id(self) -> str: ...

    def get_observations(
        self,
        *,
        category: EnvironmentalCategory | str | None = None,
        scheme_reference: str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[EnvironmentalObservation, ...]: ...


class EnvironmentalObservationRegistry:
    """Thread-safe registry for environmental observations and external providers."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[EnvironmentalObservation] = []
        self._providers: list[EnvironmentalProviderProtocol] = []

    def add(self, obs: EnvironmentalObservation) -> None:
        if not isinstance(obs, EnvironmentalObservation):
            raise TypeError("obs must be an EnvironmentalObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: EnvironmentalProviderProtocol) -> None:
        if not isinstance(provider, EnvironmentalProviderProtocol):
            raise TypeError("provider must satisfy EnvironmentalProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Environmental provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_observations(
        self,
        *,
        category: EnvironmentalCategory | str | None = None,
        scheme_reference: str | None = None,
        registry_reference: str | None = None,
    ) -> tuple[EnvironmentalObservation, ...]:
        cat = EnvironmentalCategory(str(category)) if category is not None else None
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if (cat is None or o.category is cat)
                and (scheme_reference is None or o.context.scheme_reference == scheme_reference)
                and (registry_reference is None or o.context.registry_reference == registry_reference)
            )
