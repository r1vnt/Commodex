"""External provider-symbol to canonical BenchmarkId mapping socket (Section 9.3).

Contains zero hardcoded PRA or exchange series mappings; users register their own
vendor/administrator code translations programmatically or via adapters.
"""

from __future__ import annotations

from datetime import date
from threading import RLock

from ....core.conventions.benchmarks.identifiers import BenchmarkId, ProviderId
from .types import ProviderBenchmarkMapping

__all__ = (
    "ProviderBenchmarkMapping",
    "ProviderMappingRegistry",
)


def _is_effective(mapping: ProviderBenchmarkMapping, as_of_date: date | None) -> bool:
    if as_of_date is None or mapping.effective_period is None:
        return True
    if mapping.effective_period.start is not None and as_of_date < mapping.effective_period.start:
        return False
    if mapping.effective_period.end is not None and as_of_date > mapping.effective_period.end:
        return False
    return True


class ProviderMappingRegistry:
    """Thread-safe socket mapping external provider symbols <-> canonical :class:`BenchmarkId`."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._mappings: list[ProviderBenchmarkMapping] = []

    def register(self, mapping: ProviderBenchmarkMapping, *, overwrite: bool = False) -> None:
        if not isinstance(mapping, ProviderBenchmarkMapping):
            raise TypeError("mapping must be a ProviderBenchmarkMapping")
        with self._lock:
            for idx, existing in enumerate(self._mappings):
                same_key = (
                    existing.provider_id == mapping.provider_id
                    and existing.external_symbol == mapping.external_symbol
                    and existing.namespace == mapping.namespace
                    and existing.effective_period == mapping.effective_period
                )
                if same_key:
                    if not overwrite:
                        raise ValueError(
                            f"Mapping already registered for ({mapping.provider_id}, "
                            f"{mapping.external_symbol!r}, namespace={mapping.namespace!r})"
                        )
                    self._mappings[idx] = mapping
                    return
            self._mappings.append(mapping)

    def resolve_to_benchmark_id(
        self,
        provider_id: ProviderId | str,
        external_symbol: str,
        *,
        namespace: str = "default",
        as_of_date: date | None = None,
    ) -> BenchmarkId | None:
        """Resolve an external vendor/PRA symbol to its registered canonical :class:`BenchmarkId`."""
        pid = ProviderId.coerce(provider_id)
        ns = namespace.strip().lower()
        sym = external_symbol.strip()
        with self._lock:
            for m in self._mappings:
                if (
                    m.provider_id == pid
                    and m.external_symbol == sym
                    and m.namespace == ns
                    and _is_effective(m, as_of_date)
                ):
                    return m.benchmark_id
        return None

    def resolve_to_external_symbols(
        self,
        benchmark_id: BenchmarkId | str,
        *,
        provider_id: ProviderId | str | None = None,
        as_of_date: date | None = None,
    ) -> tuple[ProviderBenchmarkMapping, ...]:
        """List all external provider symbol mappings registered for ``benchmark_id``."""
        bid = BenchmarkId.coerce(benchmark_id)
        pid = ProviderId.coerce(provider_id) if provider_id is not None else None
        with self._lock:
            matches = [
                m
                for m in self._mappings
                if m.benchmark_id == bid
                and (pid is None or m.provider_id == pid)
                and _is_effective(m, as_of_date)
            ]
        matches.sort(key=lambda m: (str(m.provider_id), m.namespace, m.external_symbol))
        return tuple(matches)
