"""External interest-rate definition socket and base abstractions (Section 12)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .types import RateCategory, RateDefinition, RateObservation

__all__ = (
    "BaseRateObservable",
    "RateDefinitionProviderProtocol",
    "RateDefinitionRegistry",
)


class BaseRateObservable(ABC):
    """Abstract base interface for interest-rate and lease-rate observables."""

    @property
    @abstractmethod
    def definition(self) -> RateDefinition:
        """Canonical :class:`RateDefinition` describing this rate observable."""

    @abstractmethod
    def is_effective_on(self, as_of_date: date) -> bool:
        """Return ``True`` if this rate definition is effective on ``as_of_date``."""

    @abstractmethod
    def accepts_observation(self, observation: RateObservation) -> bool:
        """Return ``True`` if ``observation`` matches this definition's identity, currency, tenor, and conventions."""


@runtime_checkable
class RateDefinitionProviderProtocol(Protocol):
    """Pluggable external provider socket supplying interest-rate definitions."""

    @property
    def provider_id(self) -> str: ...

    def get_rate(
        self,
        rate_id: str,
        *,
        as_of_date: date | None = None,
    ) -> RateDefinition | None: ...

    def list_rates(
        self,
        *,
        category: RateCategory | str | None = None,
        currency: str | None = None,
    ) -> tuple[RateDefinition, ...]: ...


class RateDefinitionRegistry:
    """Thread-safe external definition socket for user-registered interest and lease rates."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._definitions: dict[str, RateDefinition] = {}
        self._providers: list[RateDefinitionProviderProtocol] = []

    def register(self, definition: RateDefinition, *, overwrite: bool = False) -> None:
        if not isinstance(definition, RateDefinition):
            raise TypeError("definition must be a RateDefinition")
        with self._lock:
            if definition.rate_id in self._definitions and not overwrite:
                raise ValueError(f"Rate definition {definition.rate_id!r} is already registered")
            self._definitions[definition.rate_id] = definition

    def unregister(self, rate_id: str) -> bool:
        with self._lock:
            return self._definitions.pop(rate_id.strip(), None) is not None

    def register_provider(self, provider: RateDefinitionProviderProtocol) -> None:
        if not isinstance(provider, RateDefinitionProviderProtocol):
            raise TypeError("provider must satisfy RateDefinitionProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Rate provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def unregister_provider(self, provider_id: str) -> bool:
        with self._lock:
            before = len(self._providers)
            self._providers = [p for p in self._providers if p.provider_id != provider_id]
            return len(self._providers) < before

    def get(self, rate_id: str, *, as_of_date: date | None = None) -> RateDefinition | None:
        rid = rate_id.strip()
        with self._lock:
            found = self._definitions.get(rid)
            if found is not None and (as_of_date is None or found.is_effective_on(as_of_date)):
                return found
            providers = tuple(self._providers)

        for provider in providers:
            found = provider.get_rate(rid, as_of_date=as_of_date)
            if found is not None:
                return found
        return None

    def list_definitions(
        self,
        *,
        category: RateCategory | str | None = None,
        currency: str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[RateDefinition, ...]:
        target_cat = RateCategory(str(category).strip().lower()) if category is not None else None
        target_ccy = currency.strip().upper() if currency is not None else None
        with self._lock:
            local = list(self._definitions.values())
            providers = tuple(self._providers)

        combined: dict[str, RateDefinition] = {d.rate_id: d for d in local}
        for provider in providers:
            for defn in provider.list_rates(category=target_cat, currency=target_ccy):
                combined.setdefault(defn.rate_id, defn)

        results: list[RateDefinition] = []
        for defn in combined.values():
            if target_cat is not None and defn.category is not target_cat:
                continue
            if target_ccy is not None and defn.currency != target_ccy:
                continue
            if as_of_date is not None and not defn.is_effective_on(as_of_date):
                continue
            results.append(defn)

        results.sort(key=lambda d: d.rate_id)
        return tuple(results)
