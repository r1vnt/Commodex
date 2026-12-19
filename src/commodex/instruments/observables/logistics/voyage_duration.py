"""Voyage duration observations for freight and charter contracts (Section 22.1)."""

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
from .departure import DepartureObservation
from .types import (
    VoyageDurationBasis,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "VoyageDurationObservation",
    "create_voyage_duration_observation",
    "compute_voyage_duration",
)

_HOURS_PER_DAY = Decimal("24")


@dataclass(frozen=True, slots=True, kw_only=True)
class VoyageDurationObservation:
    """Immutable externally supplied or derived voyage duration observation (hours & days)."""

    duration_id: str
    shipment_id: str
    duration_hours: Decimal
    basis: VoyageDurationBasis | str = VoyageDurationBasis.SEA_PASSAGE
    started_at: datetime | None = None
    ended_at: datetime | None = None
    origin_location: str | None = None
    destination_location: str | None = None
    vessel_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "duration_id", _text(self.duration_id, "duration_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "duration_hours", _non_negative_decimal(self.duration_hours, "duration_hours"))
        object.__setattr__(
            self,
            "basis",
            self.basis if isinstance(self.basis, VoyageDurationBasis) else VoyageDurationBasis(str(self.basis)),
        )
        started = _opt_utc(self.started_at, "started_at")
        ended = _opt_utc(self.ended_at, "ended_at")
        if started is not None and ended is not None and ended < started:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        object.__setattr__(self, "origin_location", _opt_text(self.origin_location, "origin_location"))
        object.__setattr__(self, "destination_location", _opt_text(self.destination_location, "destination_location"))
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

    @property
    def duration_days(self) -> Decimal:
        """Exact voyage duration in 24-hour charterparty days."""
        return self.duration_hours / _HOURS_PER_DAY


def create_voyage_duration_observation(
    duration_id: str,
    *,
    shipment_id: str,
    duration_hours: Decimal | int | str,
    basis: VoyageDurationBasis | str = VoyageDurationBasis.SEA_PASSAGE,
    **kwargs: Any,
) -> VoyageDurationObservation:
    """Create an immutable :class:`VoyageDurationObservation`."""
    return VoyageDurationObservation(
        duration_id=duration_id,
        shipment_id=shipment_id,
        duration_hours=duration_hours,  # type: ignore[arg-type]
        basis=basis,
        **kwargs,
    )


def compute_voyage_duration(
    departure: DepartureObservation,
    arrival: ArrivalObservation,
    *,
    duration_id: str,
    basis: VoyageDurationBasis | str = VoyageDurationBasis.SEA_PASSAGE,
) -> VoyageDurationObservation:
    """Derive exact voyage duration from an observed departure and subsequent arrival."""
    if not isinstance(departure, DepartureObservation) or not isinstance(arrival, ArrivalObservation):
        raise TypeError("departure must be DepartureObservation and arrival must be ArrivalObservation")
    if departure.shipment_id != arrival.shipment_id:
        raise ValueError("departure and arrival must reference the same shipment_id")
    if arrival.arrived_at < departure.departed_at:
        raise ValueError("arrival.arrived_at cannot precede departure.departed_at")

    hours = elapsed_hours(departure.departed_at, arrival.arrived_at, as_decimal=True)
    return VoyageDurationObservation(
        duration_id=duration_id,
        shipment_id=departure.shipment_id,
        duration_hours=hours,
        basis=basis,
        started_at=departure.departed_at,
        ended_at=arrival.arrived_at,
        origin_location=departure.location_id,
        destination_location=arrival.location_id,
        vessel_reference=departure.vessel_reference or arrival.vessel_reference,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "departure_id": departure.departure_id,
            "arrival_id": arrival.arrival_id,
        },
    )
