"""Voyage distance observations for freight and emissions arrangements (Section 22.1).

Stores externally supplied distance measurements only; does not compute routes or optimise voyages.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import DistanceBasis, _freeze_meta, _non_negative_decimal, _opt_text, _opt_utc

__all__ = (
    "DistanceUnit",
    "VoyageDistanceObservation",
    "create_voyage_distance_observation",
    "convert_voyage_distance",
)

# Exact SI/international conversion factors to kilometres
_TO_KM: dict[str, Decimal] = {
    "nm": Decimal("1.852"),  # International nautical mile = 1852 m exact
    "km": Decimal("1"),
    "mi": Decimal("1.609344"),  # International statute mile = 1609.344 m exact
}


class DistanceUnit(StrEnum):
    """Supported physical transport distance units."""

    NAUTICAL_MILE = "nm"
    KILOMETRE = "km"
    STATUTE_MILE = "mi"


@dataclass(frozen=True, slots=True, kw_only=True)
class VoyageDistanceObservation:
    """Immutable externally supplied voyage or transport corridor distance measurement."""

    distance_id: str
    shipment_id: str
    distance: Decimal
    unit: DistanceUnit | str = DistanceUnit.NAUTICAL_MILE
    basis: DistanceBasis | str = DistanceBasis.ACTUAL_STEAMED
    origin_location: str | None = None
    destination_location: str | None = None
    route_reference: str | None = None
    is_laden: bool | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "distance_id", _text(self.distance_id, "distance_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "distance", _non_negative_decimal(self.distance, "distance"))
        object.__setattr__(
            self,
            "unit",
            self.unit if isinstance(self.unit, DistanceUnit) else DistanceUnit(str(self.unit).strip().lower()),
        )
        object.__setattr__(
            self,
            "basis",
            self.basis if isinstance(self.basis, DistanceBasis) else DistanceBasis(str(self.basis)),
        )
        object.__setattr__(self, "origin_location", _opt_text(self.origin_location, "origin_location"))
        object.__setattr__(self, "destination_location", _opt_text(self.destination_location, "destination_location"))
        object.__setattr__(self, "route_reference", _opt_text(self.route_reference, "route_reference"))
        if self.is_laden is not None and not isinstance(self.is_laden, bool):
            raise TypeError("is_laden must be a bool or None")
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


def create_voyage_distance_observation(
    distance_id: str,
    *,
    shipment_id: str,
    distance: Decimal | int | str,
    unit: DistanceUnit | str = DistanceUnit.NAUTICAL_MILE,
    basis: DistanceBasis | str = DistanceBasis.ACTUAL_STEAMED,
    **kwargs: Any,
) -> VoyageDistanceObservation:
    """Create an immutable :class:`VoyageDistanceObservation`."""
    return VoyageDistanceObservation(
        distance_id=distance_id,
        shipment_id=shipment_id,
        distance=distance,  # type: ignore[arg-type]
        unit=unit,
        basis=basis,
        **kwargs,
    )


def convert_voyage_distance(
    obs: VoyageDistanceObservation,
    target_unit: DistanceUnit | str,
) -> Decimal:
    """Convert a :class:`VoyageDistanceObservation`'s distance to ``target_unit`` using exact international factors."""
    if not isinstance(obs, VoyageDistanceObservation):
        raise TypeError("obs must be a VoyageDistanceObservation")
    target = target_unit if isinstance(target_unit, DistanceUnit) else DistanceUnit(str(target_unit).strip().lower())
    if obs.unit is target:
        return obs.distance
    km = obs.distance * _TO_KM[obs.unit.value]
    return km / _TO_KM[target.value]
