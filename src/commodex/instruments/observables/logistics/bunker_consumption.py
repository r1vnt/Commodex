"""Fuel and bunker consumption observations for bunker adjustments and emissions (Section 22.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .distance import DistanceUnit, VoyageDistanceObservation, convert_voyage_distance
from .types import (
    BunkerConsumptionPhase,
    BunkerFuelGrade,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "BunkerConsumptionObservation",
    "create_bunker_consumption_observation",
    "compute_bunker_consumption_variance",
    "compute_fuel_intensity_per_distance",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class BunkerConsumptionObservation:
    """Immutable externally supplied marine/transport fuel consumption observation."""

    consumption_id: str
    shipment_id: str
    fuel_grade: BunkerFuelGrade | str
    quantity: Decimal
    unit: str
    phase: BunkerConsumptionPhase | str = BunkerConsumptionPhase.TOTAL_VOYAGE
    vessel_reference: str | None = None
    interval: ObservationWindow | None = None
    warranted_quantity: Decimal | None = None
    bunker_delivery_note_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "consumption_id", _text(self.consumption_id, "consumption_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(
            self,
            "fuel_grade",
            self.fuel_grade if isinstance(self.fuel_grade, BunkerFuelGrade) else BunkerFuelGrade(str(self.fuel_grade)),
        )
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "phase",
            self.phase if isinstance(self.phase, BunkerConsumptionPhase) else BunkerConsumptionPhase(str(self.phase)),
        )
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        if self.warranted_quantity is not None:
            object.__setattr__(
                self,
                "warranted_quantity",
                _non_negative_decimal(self.warranted_quantity, "warranted_quantity"),
            )
        object.__setattr__(
            self,
            "bunker_delivery_note_reference",
            _opt_text(self.bunker_delivery_note_reference, "bunker_delivery_note_reference"),
        )
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def create_bunker_consumption_observation(
    consumption_id: str,
    *,
    shipment_id: str,
    fuel_grade: BunkerFuelGrade | str,
    quantity: Decimal | int | str,
    unit: str = "t",
    phase: BunkerConsumptionPhase | str = BunkerConsumptionPhase.TOTAL_VOYAGE,
    **kwargs: Any,
) -> BunkerConsumptionObservation:
    """Create an immutable :class:`BunkerConsumptionObservation`."""
    return BunkerConsumptionObservation(
        consumption_id=consumption_id,
        shipment_id=shipment_id,
        fuel_grade=fuel_grade,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        phase=phase,
        **kwargs,
    )


def compute_bunker_consumption_variance(
    actual: BunkerConsumptionObservation,
    warranted_quantity: Decimal | int | str | None = None,
    warranted_unit: str | None = None,
) -> Decimal:
    """Compute signed consumption variance ``actual - warranted`` in ``actual.unit`` (positive = over-consumption)."""
    if not isinstance(actual, BunkerConsumptionObservation):
        raise TypeError("actual must be a BunkerConsumptionObservation")
    if warranted_quantity is None:
        if actual.warranted_quantity is None:
            raise ValueError("Provide warranted_quantity explicitly or on the observation")
        w_val = actual.warranted_quantity
        w_unit = actual.unit
    else:
        w_val = _non_negative_decimal(warranted_quantity, "warranted_quantity")
        w_unit = warranted_unit or actual.unit

    if w_unit.strip().lower() != actual.unit.strip().lower():
        q = convert_units(Quantity(w_val, w_unit), actual.unit)
        w_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
    return actual.quantity - w_val


def compute_fuel_intensity_per_distance(
    consumption: BunkerConsumptionObservation,
    distance: VoyageDistanceObservation,
    *,
    distance_unit: DistanceUnit | str = DistanceUnit.NAUTICAL_MILE,
) -> Decimal:
    """Compute observed fuel consumption per unit distance (``consumption.unit`` per ``distance_unit``)."""
    if not isinstance(consumption, BunkerConsumptionObservation) or not isinstance(distance, VoyageDistanceObservation):
        raise TypeError("consumption must be BunkerConsumptionObservation and distance must be VoyageDistanceObservation")
    if consumption.shipment_id != distance.shipment_id:
        raise ValueError("consumption and distance must reference the same shipment_id")
    dist = convert_voyage_distance(distance, distance_unit)
    if dist <= _ZERO:
        raise ValueError("Voyage distance must be strictly positive to compute fuel intensity")
    return consumption.quantity / dist
