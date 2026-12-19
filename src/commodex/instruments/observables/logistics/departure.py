"""Departure / sailing timestamp observations (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.durations import elapsed_hours
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .arrival import ArrivalObservation
from .types import _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "DepartureObservation",
    "record_departure",
    "compute_port_turnaround_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DepartureObservation:
    """Immutable externally supplied departure / sailing timestamp observation."""

    departure_id: str
    shipment_id: str
    location_id: str
    departed_at: datetime
    scheduled_etd: datetime | None = None
    is_load_port: bool = True
    vessel_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "departure_id", _text(self.departure_id, "departure_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        object.__setattr__(self, "departed_at", _req_utc(self.departed_at, "departed_at"))
        object.__setattr__(self, "scheduled_etd", _opt_utc(self.scheduled_etd, "scheduled_etd"))
        if not isinstance(self.is_load_port, bool):
            raise TypeError("is_load_port must be a bool")
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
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
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


def record_departure(
    departure_id: str,
    *,
    shipment_id: str,
    location_id: str,
    departed_at: datetime,
    **kwargs: Any,
) -> DepartureObservation:
    """Create an immutable :class:`DepartureObservation`."""
    return DepartureObservation(
        departure_id=departure_id,
        shipment_id=shipment_id,
        location_id=location_id,
        departed_at=departed_at,
        **kwargs,
    )


def compute_port_turnaround_hours(
    arrival: ArrivalObservation,
    departure: DepartureObservation,
) -> Decimal:
    """Compute exact elapsed port turnaround hours from arrival to departure at the same location."""
    if not isinstance(arrival, ArrivalObservation) or not isinstance(departure, DepartureObservation):
        raise TypeError("arrival must be ArrivalObservation and departure must be DepartureObservation")
    if arrival.shipment_id != departure.shipment_id:
        raise ValueError("arrival and departure must reference the same shipment_id")
    if arrival.location_id != departure.location_id:
        raise ValueError(
            f"Port turnaround requires matching location_id: {arrival.location_id!r} vs {departure.location_id!r}"
        )
    if departure.departed_at < arrival.arrived_at:
        raise ValueError("departure.departed_at cannot precede arrival.arrived_at")
    return elapsed_hours(arrival.arrived_at, departure.departed_at, as_decimal=True)
