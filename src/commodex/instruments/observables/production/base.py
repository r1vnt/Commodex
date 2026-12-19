"""External production observation provider socket, registry, and actual-vs-forecast/capacity guards (Section 19)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from decimal import Decimal
from threading import RLock
from typing import Protocol, runtime_checkable

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import (
    ProductionBasisKind,
    ProductionCategory,
    ProductionObservation,
    ProductionShortfallObservation,
)

__all__ = (
    "BaseProductionObservable",
    "ProductionProviderProtocol",
    "ProductionObservationRegistry",
    "ensure_actual_production",
    "compute_production_shortfall",
)

_ZERO = Decimal("0")


class BaseProductionObservable(ABC):
    """Abstract base interface for commodity production observables."""

    @property
    @abstractmethod
    def asset_id(self) -> str:
        """Generating unit, field, mine, refinery, or farm identifier."""

    @property
    @abstractmethod
    def basis_kind(self) -> ProductionBasisKind:
        """Strictly distinguishes ACTUAL, FORECAST, and THEORETICAL_CAPACITY."""


@runtime_checkable
class ProductionProviderProtocol(Protocol):
    """Pluggable external provider socket supplying production observations."""

    @property
    def provider_id(self) -> str: ...

    def get_production(
        self,
        asset_id: str,
        *,
        reference_date: date,
        basis_kind: ProductionBasisKind | str | None = None,
    ) -> tuple[ProductionObservation, ...]: ...


class ProductionObservationRegistry:
    """Thread-safe registry separating actual production, forecasts, and theoretical capacities."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[ProductionObservation] = []
        self._providers: list[ProductionProviderProtocol] = []

    def add(self, obs: ProductionObservation) -> None:
        if not isinstance(obs, ProductionObservation):
            raise TypeError("obs must be a ProductionObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: ProductionProviderProtocol) -> None:
        if not isinstance(provider, ProductionProviderProtocol):
            raise TypeError("provider must satisfy ProductionProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Production provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_observations(
        self,
        *,
        asset_id: str | None = None,
        commodity: str | None = None,
        basis_kind: ProductionBasisKind | str | None = None,
        category: ProductionCategory | str | None = None,
        reference_date: date | None = None,
    ) -> tuple[ProductionObservation, ...]:
        bk = ProductionBasisKind(str(basis_kind).strip().lower()) if basis_kind is not None else None
        cat = ProductionCategory(str(category).strip().lower()) if category is not None else None
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if (asset_id is None or o.asset_id == asset_id)
                and (commodity is None or o.commodity.lower() == commodity.strip().lower())
                and (bk is None or o.basis_kind is bk)
                and (cat is None or o.category is cat)
                and (reference_date is None or o.reference_date == reference_date)
            )


def ensure_actual_production(obs: ProductionObservation) -> ProductionObservation:
    """Guard refusing forecasts, theoretical capacity, or curtailed estimates where actual production is required."""
    if not isinstance(obs, ProductionObservation):
        raise TypeError("obs must be a ProductionObservation")
    if not obs.is_actual:
        raise ValueError(
            f"Production observation {obs.production_id!r} has basis_kind={obs.basis_kind.value!r} "
            "and cannot substitute for actual observed production"
        )
    return obs


def compute_production_shortfall(
    actual: ProductionObservation,
    target_or_forecast: ProductionObservation,
    *,
    shortfall_id: str,
) -> ProductionShortfallObservation:
    """Compute exact shortfall ``max(0, target - actual)`` aligned in Core Units (verifying ``actual`` is ACTUAL)."""
    ensure_actual_production(actual)
    if not isinstance(target_or_forecast, ProductionObservation):
        raise TypeError("target_or_forecast must be a ProductionObservation")
    if actual.measurement_kind is not target_or_forecast.measurement_kind:
        raise ValueError(
            f"Measurement kind mismatch ({actual.measurement_kind.value!r} vs "
            f"{target_or_forecast.measurement_kind.value!r})"
        )

    if actual.unit.strip().lower() == target_or_forecast.unit.strip().lower():
        act_aligned = actual.value
    else:
        q = convert_units(Quantity(actual.value, actual.unit), target_or_forecast.unit)
        act_aligned = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    shortfall = max(_ZERO, target_or_forecast.value - act_aligned)
    return ProductionShortfallObservation(
        shortfall_id=shortfall_id,
        asset_id=actual.asset_id,
        commodity=actual.commodity,
        target_value=target_or_forecast.value,
        actual_value=act_aligned,
        shortfall_value=shortfall,
        unit=target_or_forecast.unit,
        target_basis=target_or_forecast.basis_kind,
        reference_date=actual.reference_date or target_or_forecast.reference_date,
        interval=actual.interval or target_or_forecast.interval,
        metadata={
            "actual_production_id": actual.production_id,
            "target_production_id": target_or_forecast.production_id,
        },
    )
