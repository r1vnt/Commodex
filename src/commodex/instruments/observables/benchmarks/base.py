"""External benchmark definition socket and base abstractions (Section 9.3).

Commodex does not ship hardcoded mappings for proprietary PRA or exchange series
(e.g. Platts, Argus, ICIS, Fastmarkets, Baltic Exchange). Users supply and register
their own benchmark definitions through :class:`BenchmarkDefinitionRegistry` or a
custom :class:`BenchmarkDefinitionProviderProtocol`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from threading import RLock
from typing import Protocol, runtime_checkable

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .enums import BenchmarkSector
from .types import BenchmarkDefinition, BenchmarkObservation

__all__ = (
    "BaseBenchmarkObservable",
    "BenchmarkDefinitionProviderProtocol",
    "BenchmarkDefinitionRegistry",
)


class BaseBenchmarkObservable(ABC):
    """Abstract base interface for benchmark observable representations."""

    @property
    @abstractmethod
    def definition(self) -> BenchmarkDefinition:
        """Canonical :class:`BenchmarkDefinition` describing this benchmark series."""

    @abstractmethod
    def is_effective_on(self, as_of_date: date) -> bool:
        """Return ``True`` if this benchmark definition is active on ``as_of_date``."""

    @abstractmethod
    def accepts_observation(self, observation: BenchmarkObservation) -> bool:
        """Return ``True`` if ``observation`` matches this benchmark's identity, currency, and unit."""


@runtime_checkable
class BenchmarkDefinitionProviderProtocol(Protocol):
    """External pluggable socket for supplying user/vendor benchmark definitions."""

    @property
    def provider_id(self) -> str: ...

    def get_benchmark(
        self,
        benchmark_id: BenchmarkId | str,
        *,
        as_of_date: date | None = None,
    ) -> BenchmarkDefinition | None: ...

    def list_benchmarks(
        self,
        *,
        sector: BenchmarkSector | str | None = None,
        commodity: str | None = None,
    ) -> tuple[BenchmarkDefinition, ...]: ...


class BenchmarkDefinitionRegistry:
    """Thread-safe registry socket for external and user-defined commodity benchmark definitions."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._definitions: dict[tuple[str, str], BenchmarkDefinition] = {}
        self._providers: list[BenchmarkDefinitionProviderProtocol] = []

    def register(self, definition: BenchmarkDefinition, *, overwrite: bool = False) -> None:
        """Register a :class:`BenchmarkDefinition` keyed by ``(benchmark_id, methodology_version)``."""
        if not isinstance(definition, BenchmarkDefinition):
            raise TypeError("definition must be a BenchmarkDefinition")
        key = (str(definition.benchmark_id), definition.methodology_version)
        with self._lock:
            if key in self._definitions and not overwrite:
                raise ValueError(
                    f"Benchmark {definition.benchmark_id!r} methodology version "
                    f"{definition.methodology_version!r} is already registered"
                )
            self._definitions[key] = definition

    def unregister(self, benchmark_id: BenchmarkId | str, *, methodology_version: str | None = None) -> int:
        """Remove registered definitions for ``benchmark_id`` (all versions if ``methodology_version`` is None)."""
        bid = str(BenchmarkId.coerce(benchmark_id))
        with self._lock:
            keys = [
                k
                for k in self._definitions
                if k[0] == bid and (methodology_version is None or k[1] == methodology_version)
            ]
            for k in keys:
                del self._definitions[k]
            return len(keys)

    def register_provider(self, provider: BenchmarkDefinitionProviderProtocol) -> None:
        """Attach an external :class:`BenchmarkDefinitionProviderProtocol` to the definition socket."""
        if not isinstance(provider, BenchmarkDefinitionProviderProtocol):
            raise TypeError("provider must satisfy BenchmarkDefinitionProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Benchmark provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def unregister_provider(self, provider_id: str) -> bool:
        with self._lock:
            before = len(self._providers)
            self._providers = [p for p in self._providers if p.provider_id != provider_id]
            return len(self._providers) < before

    def get(
        self,
        benchmark_id: BenchmarkId | str,
        *,
        methodology_version: str | None = None,
        as_of_date: date | None = None,
    ) -> BenchmarkDefinition | None:
        """Resolve a registered or provider-supplied :class:`BenchmarkDefinition`."""
        bid = str(BenchmarkId.coerce(benchmark_id))
        with self._lock:
            if methodology_version is not None:
                found = self._definitions.get((bid, methodology_version))
                if found is not None:
                    if as_of_date is None or found.is_effective_on(as_of_date):
                        return found
            else:
                candidates = [
                    defn
                    for (k_bid, _), defn in self._definitions.items()
                    if k_bid == bid and (as_of_date is None or defn.is_effective_on(as_of_date))
                ]
                if candidates:
                    candidates.sort(key=lambda d: d.methodology_version)
                    return candidates[-1]

            providers = tuple(self._providers)

        for provider in providers:
            found = provider.get_benchmark(bid, as_of_date=as_of_date)
            if found is not None:
                if methodology_version is None or found.methodology_version == methodology_version:
                    return found
        return None

    def list_definitions(
        self,
        *,
        sector: BenchmarkSector | str | None = None,
        commodity: str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[BenchmarkDefinition, ...]:
        """List all matching benchmark definitions across local registrations and attached providers."""
        target_sector = BenchmarkSector(str(sector).strip().lower()) if sector is not None else None
        target_commodity = commodity.strip().lower() if commodity is not None else None

        with self._lock:
            local = list(self._definitions.values())
            providers = tuple(self._providers)

        combined: dict[tuple[str, str], BenchmarkDefinition] = {}
        for defn in local:
            combined[(str(defn.benchmark_id), defn.methodology_version)] = defn
        for provider in providers:
            for defn in provider.list_benchmarks(sector=target_sector, commodity=commodity):
                combined.setdefault((str(defn.benchmark_id), defn.methodology_version), defn)

        results: list[BenchmarkDefinition] = []
        for defn in combined.values():
            if target_sector is not None and defn.sector is not target_sector:
                continue
            if target_commodity is not None and defn.commodity.lower() != target_commodity:
                continue
            if as_of_date is not None and not defn.is_effective_on(as_of_date):
                continue
            results.append(defn)

        results.sort(key=lambda d: (str(d.benchmark_id), d.methodology_version))
        return tuple(results)
