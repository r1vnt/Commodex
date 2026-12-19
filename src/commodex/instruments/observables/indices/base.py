"""External index definition socket and base abstractions (Section 10).

Commodex does not ship hardcoded proprietary commodity, freight, inflation, or
volatility index series. Users register external or internal index definitions via
:class:`IndexDefinitionRegistry` or :class:`IndexDefinitionProviderProtocol`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from .types import IndexCategory, IndexDefinition, IndexObservation

__all__ = (
    "BaseIndexObservable",
    "IndexDefinitionProviderProtocol",
    "IndexDefinitionRegistry",
)


class BaseIndexObservable(ABC):
    """Abstract base interface for commodity and reference index observables."""

    @property
    @abstractmethod
    def definition(self) -> IndexDefinition:
        """Canonical :class:`IndexDefinition` for this index."""

    @abstractmethod
    def is_effective_on(self, as_of_date: date) -> bool:
        """Return ``True`` if this index definition is effective on ``as_of_date``."""

    @abstractmethod
    def accepts_observation(self, observation: IndexObservation) -> bool:
        """Return ``True`` if ``observation`` is structurally compatible with this index definition."""


@runtime_checkable
class IndexDefinitionProviderProtocol(Protocol):
    """Pluggable external provider interface supplying index definitions."""

    @property
    def provider_id(self) -> str: ...

    def get_index(
        self,
        index_id: str,
        *,
        as_of_date: date | None = None,
    ) -> IndexDefinition | None: ...

    def list_indices(
        self,
        *,
        category: IndexCategory | str | None = None,
        sector: str | None = None,
    ) -> tuple[IndexDefinition, ...]: ...


class IndexDefinitionRegistry:
    """Thread-safe registry socket for external and internally calculated index definitions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._definitions: dict[tuple[str, str], IndexDefinition] = {}
        self._providers: list[IndexDefinitionProviderProtocol] = []

    def register(self, definition: IndexDefinition, *, overwrite: bool = False) -> None:
        if not isinstance(definition, IndexDefinition):
            raise TypeError("definition must be an IndexDefinition")
        key = (definition.index_id, definition.methodology_version)
        with self._lock:
            if key in self._definitions and not overwrite:
                raise ValueError(
                    f"Index {definition.index_id!r} methodology version "
                    f"{definition.methodology_version!r} is already registered"
                )
            self._definitions[key] = definition

    def unregister(self, index_id: str, *, methodology_version: str | None = None) -> int:
        iid = index_id.strip()
        with self._lock:
            keys = [
                k
                for k in self._definitions
                if k[0] == iid and (methodology_version is None or k[1] == methodology_version)
            ]
            for k in keys:
                del self._definitions[k]
            return len(keys)

    def register_provider(self, provider: IndexDefinitionProviderProtocol) -> None:
        if not isinstance(provider, IndexDefinitionProviderProtocol):
            raise TypeError("provider must satisfy IndexDefinitionProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Index provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def unregister_provider(self, provider_id: str) -> bool:
        with self._lock:
            before = len(self._providers)
            self._providers = [p for p in self._providers if p.provider_id != provider_id]
            return len(self._providers) < before

    def get(
        self,
        index_id: str,
        *,
        methodology_version: str | None = None,
        as_of_date: date | None = None,
    ) -> IndexDefinition | None:
        iid = index_id.strip()
        with self._lock:
            if methodology_version is not None:
                found = self._definitions.get((iid, methodology_version))
                if found is not None and (as_of_date is None or found.is_effective_on(as_of_date)):
                    return found
            else:
                candidates = [
                    defn
                    for (k_id, _), defn in self._definitions.items()
                    if k_id == iid and (as_of_date is None or defn.is_effective_on(as_of_date))
                ]
                if candidates:
                    candidates.sort(key=lambda d: d.methodology_version)
                    return candidates[-1]
            providers = tuple(self._providers)

        for provider in providers:
            found = provider.get_index(iid, as_of_date=as_of_date)
            if found is not None:
                if methodology_version is None or found.methodology_version == methodology_version:
                    return found
        return None

    def list_definitions(
        self,
        *,
        category: IndexCategory | str | None = None,
        sector: str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[IndexDefinition, ...]:
        target_cat = IndexCategory(str(category).strip().lower()) if category is not None else None
        target_sector = sector.strip().lower() if sector is not None else None

        with self._lock:
            local = list(self._definitions.values())
            providers = tuple(self._providers)

        combined: dict[tuple[str, str], IndexDefinition] = {}
        for defn in local:
            combined[(defn.index_id, defn.methodology_version)] = defn
        for provider in providers:
            for defn in provider.list_indices(category=target_cat, sector=sector):
                combined.setdefault((defn.index_id, defn.methodology_version), defn)

        results: list[IndexDefinition] = []
        for defn in combined.values():
            if target_cat is not None and defn.category is not target_cat:
                continue
            if target_sector is not None and (defn.sector is None or defn.sector.lower() != target_sector):
                continue
            if as_of_date is not None and not defn.is_effective_on(as_of_date):
                continue
            results.append(defn)

        results.sort(key=lambda d: (d.index_id, d.methodology_version))
        return tuple(results)
