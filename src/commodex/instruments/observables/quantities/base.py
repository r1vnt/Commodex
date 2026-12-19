"""External physical quantity provider socket, registry, and scheduled-vs-metered reconciliation (Section 16)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from threading import RLock
from typing import Protocol, runtime_checkable

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ..enums import ObservationOrigin
from .types import (
    MeasurementBasis,
    MeasurementMethod,
    QuantityObservation,
    QuantityProvenanceKind,
    QuantityStage,
)

__all__ = (
    "BaseQuantityObservable",
    "QuantityProviderProtocol",
    "QuantityObservationRegistry",
    "QuantityVarianceReport",
    "reconcile_scheduled_vs_metered",
    "compute_outstanding_quantity",
)


class BaseQuantityObservable(ABC):
    """Abstract base interface for physical and contractual quantity observables."""

    @property
    @abstractmethod
    def quantity_stage(self) -> QuantityStage:
        """Operational/commercial stage of the quantity."""

    @property
    @abstractmethod
    def provenance_kind(self) -> QuantityProvenanceKind:
        """Whether this quantity originates from contractual terms or external physical observation."""


@runtime_checkable
class QuantityProviderProtocol(Protocol):
    """External provider socket supplying physical quantity observations."""

    @property
    def provider_id(self) -> str: ...

    def get_quantity(
        self,
        observable_id: str,
        *,
        reference_date: date,
        stage: QuantityStage | str | None = None,
    ) -> QuantityObservation | None: ...


class QuantityObservationRegistry:
    """Thread-safe registry for contractual and externally observed physical quantities."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._observations: list[QuantityObservation] = []
        self._providers: list[QuantityProviderProtocol] = []

    def add(self, obs: QuantityObservation) -> None:
        if not isinstance(obs, QuantityObservation):
            raise TypeError("obs must be a QuantityObservation")
        with self._lock:
            self._observations.append(obs)

    def register_provider(self, provider: QuantityProviderProtocol) -> None:
        if not isinstance(provider, QuantityProviderProtocol):
            raise TypeError("provider must satisfy QuantityProviderProtocol")
        with self._lock:
            if any(p.provider_id == provider.provider_id for p in self._providers):
                raise ValueError(f"Quantity provider {provider.provider_id!r} is already registered")
            self._providers.append(provider)

    def list_by_stage(
        self,
        stage: QuantityStage | str,
        *,
        observable_id: str | None = None,
        reference_date: date | None = None,
    ) -> tuple[QuantityObservation, ...]:
        st = QuantityStage(str(stage).strip().lower())
        with self._lock:
            return tuple(
                o
                for o in self._observations
                if o.quantity_stage is st
                and (observable_id is None or o.observable_id == observable_id)
                and (reference_date is None or o.reference_date == reference_date)
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityVarianceReport:
    """Explicit comparison between scheduled and actual metered quantities (never assumed equal)."""

    scheduled_quantity: Quantity
    metered_quantity_normalised: Quantity
    variance: Decimal
    unit: str
    within_tolerance: bool | None = None


def reconcile_scheduled_vs_metered(
    scheduled: QuantityObservation,
    metered: QuantityObservation,
    *,
    tolerance: Decimal | None = None,
) -> QuantityVarianceReport:
    """Compare scheduled vs actual metered quantities in a common Core Units basis (never assumes equality)."""
    if not isinstance(scheduled, QuantityObservation) or not isinstance(metered, QuantityObservation):
        raise TypeError("scheduled and metered must be QuantityObservation instances")
    if scheduled.quantity_stage is not QuantityStage.SCHEDULED:
        raise ValueError(f"Expected SCHEDULED stage for first argument (got {scheduled.quantity_stage.value!r})")
    if metered.quantity_stage is not QuantityStage.METERED:
        raise ValueError(f"Expected METERED stage for second argument (got {metered.quantity_stage.value!r})")
    if scheduled.measurement_basis is not metered.measurement_basis:
        raise ValueError(
            f"Measurement basis mismatch ({scheduled.measurement_basis.value!r} vs "
            f"{metered.measurement_basis.value!r}); normalise bases before reconciling"
        )

    metered_norm = (
        metered.quantity
        if metered.unit.lower() == scheduled.unit.lower()
        else convert_units(metered.quantity, scheduled.unit)
    )
    metered_val = metered_norm.magnitude if isinstance(metered_norm.magnitude, Decimal) else Decimal(str(metered_norm.magnitude))
    variance = metered_val - scheduled.value
    within = (abs(variance) <= tolerance) if tolerance is not None else None
    return QuantityVarianceReport(
        scheduled_quantity=scheduled.quantity,
        metered_quantity_normalised=metered_norm,
        variance=variance,
        unit=scheduled.unit,
        within_tolerance=within,
    )


def compute_outstanding_quantity(
    contracted: QuantityObservation,
    discharged: QuantityObservation,
) -> QuantityObservation:
    """Compute remaining ``OUTSTANDING`` quantity ``contracted - discharged`` in contracted Core Units."""
    if not isinstance(contracted, QuantityObservation) or not isinstance(discharged, QuantityObservation):
        raise TypeError("contracted and discharged must be QuantityObservation instances")
    discharged_norm = (
        discharged.quantity
        if discharged.unit.lower() == contracted.unit.lower()
        else convert_units(discharged.quantity, contracted.unit)
    )
    discharged_val = discharged_norm.magnitude if isinstance(discharged_norm.magnitude, Decimal) else Decimal(str(discharged_norm.magnitude))
    remaining = contracted.value - discharged_val
    return QuantityObservation(
        quantity=Quantity(remaining, contracted.unit),
        quantity_stage=QuantityStage.OUTSTANDING,
        provenance_kind=QuantityProvenanceKind.DERIVED_RECONCILIATION,
        measurement_basis=contracted.measurement_basis,
        measurement_method=MeasurementMethod.CUSTOM,
        observable_id=contracted.observable_id,
        commodity=contracted.commodity,
        location=contracted.location,
        reference_date=discharged.reference_date or contracted.reference_date,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "contracted_value": str(contracted.value),
            "discharged_value": str(discharged_val),
            "discharged_stage": discharged.quantity_stage.value,
        },
    )
