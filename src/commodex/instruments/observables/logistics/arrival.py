"""Arrival timestamp observations and schedule variance calculation (Section 22.1)."""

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
from .types import _freeze_meta, _opt_text, _opt_utc, _req_utc

__all__ = (
    "ArrivalObservation",
    "record_arrival",
    "compute_arrival_delay_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ArrivalObservation:
    """Immutable externally supplied arrival timestamp observation for shipment lifecycle tracking."""

    arrival_id: str
    shipment_id: str
    location_id: str
    arrived_at: datetime
    scheduled_eta: datetime | None = None
    nor_tendered_at: datetime | None = None
    is_pilot_station: bool = False
    is_discharge_port: bool = False
    vessel_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "arrival_id", _text(self.arrival_id, "arrival_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        object.__setattr__(self, "arrived_at", _req_utc(self.arrived_at, "arrived_at"))
        object.__setattr__(self, "scheduled_eta", _opt_utc(self.scheduled_eta, "scheduled_eta"))
        object.__setattr__(self, "nor_tendered_at", _opt_utc(self.nor_tendered_at, "nor_tendered_at"))
        if not isinstance(self.is_pilot_station, bool):
            raise TypeError("is_pilot_station must be a bool")
        if not isinstance(self.is_discharge_port, bool):
            raise TypeError("is_discharge_port must be a bool")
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


def record_arrival(
    arrival_id: str,
    *,
    shipment_id: str,
    location_id: str,
    arrived_at: datetime,
    **kwargs: Any,
) -> ArrivalObservation:
    """Create an immutable :class:`ArrivalObservation`."""
    return ArrivalObservation(
        arrival_id=arrival_id,
        shipment_id=shipment_id,
        location_id=location_id,
        arrived_at=arrived_at,
        **kwargs,
    )


def compute_arrival_delay_hours(obs: ArrivalObservation) -> Decimal:
    """Compute signed delay hours (``arrived_at - scheduled_eta``); positive means late, negative means early."""
    if not isinstance(obs, ArrivalObservation):
        raise TypeError("obs must be an ArrivalObservation")
    if obs.scheduled_eta is None:
        raise ValueError("scheduled_eta is required to compute arrival delay")
    if obs.arrived_at >= obs.scheduled_eta:
        return elapsed_hours(obs.scheduled_eta, obs.arrived_at, as_decimal=True)
    return -elapsed_hours(obs.arrived_at, obs.scheduled_eta, as_decimal=True)
