"""Benchmark observable reference binding and resolution helpers (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ....core.conventions.benchmarks.identifiers import BenchmarkId, ProviderId
from ...specifications.identifiers import _text
from ..enums import ObservableType
from ..types import ObservableId, ObservableReference
from .base import BenchmarkDefinitionRegistry
from .enums import DeliveryBasis
from .types import BenchmarkDefinition

__all__ = (
    "BenchmarkObservableReference",
    "resolve_benchmark_reference",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkObservableReference:
    """Reference to a commodity benchmark series with optional methodology/provider pinning."""

    benchmark_id: BenchmarkId | str
    methodology_version: str | None = None
    provider_id: ProviderId | str | None = None
    administrator: str | None = None
    delivery_basis: DeliveryBasis | str | None = None
    quotation_currency: str | None = None
    quotation_unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_id", BenchmarkId.coerce(self.benchmark_id))
        if self.methodology_version is not None:
            object.__setattr__(self, "methodology_version", _text(self.methodology_version, "methodology_version"))
        if self.provider_id is not None:
            object.__setattr__(self, "provider_id", ProviderId.coerce(self.provider_id))
        if self.administrator is not None:
            object.__setattr__(self, "administrator", _text(self.administrator, "administrator"))
        if self.delivery_basis is not None:
            object.__setattr__(self, "delivery_basis", DeliveryBasis(str(self.delivery_basis).strip().lower()))
        if self.quotation_currency is not None:
            object.__setattr__(self, "quotation_currency", _text(self.quotation_currency, "quotation_currency"))
        if self.quotation_unit is not None:
            object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))

    def to_observable_reference(self) -> ObservableReference:
        """Convert to a canonical :class:`ObservableReference` for downstream observable consumers."""
        return ObservableReference(
            observable_id=ObservableId(f"BENCHMARK.{self.benchmark_id}"),
            observation_type=ObservableType.BENCHMARK,
            provider_id=str(self.provider_id) if self.provider_id is not None else None,
            benchmark_id=str(self.benchmark_id),
            unit=self.quotation_unit,
            currency=self.quotation_currency,
            version=self.methodology_version,
        )


def resolve_benchmark_reference(
    reference: BenchmarkObservableReference | BenchmarkId | str,
    registry: BenchmarkDefinitionRegistry,
    *,
    as_of_date: date | None = None,
) -> BenchmarkDefinition | None:
    """Resolve a benchmark reference against a :class:`BenchmarkDefinitionRegistry`."""
    if not isinstance(registry, BenchmarkDefinitionRegistry):
        raise TypeError("registry must be a BenchmarkDefinitionRegistry")
    if isinstance(reference, BenchmarkObservableReference):
        return registry.get(
            reference.benchmark_id,
            methodology_version=reference.methodology_version,
            as_of_date=as_of_date,
        )
    return registry.get(reference, as_of_date=as_of_date)
