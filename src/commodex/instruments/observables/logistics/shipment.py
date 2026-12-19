"""Externally supplied shipment observation records (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import TransportMode, _freeze_meta, _opt_date, _opt_text, _opt_utc

__all__ = (
    "ShipmentStatus",
    "ShipmentObservation",
    "create_shipment_observation",
)


class ShipmentStatus(StrEnum):
    """Externally reported lifecycle status of a physical shipment."""

    SCHEDULED = "scheduled"
    NOMINATED = "nominated"
    LOADING = "loading"
    IN_TRANSIT = "in_transit"
    DISCHARGING = "discharging"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True, kw_only=True)
class ShipmentObservation:
    """Immutable externally supplied shipment record binding cargo, route, and vessel references."""

    shipment_id: str
    commodity: str
    transport_mode: TransportMode | str = TransportMode.MARITIME
    shipment_status: ShipmentStatus | str = ShipmentStatus.SCHEDULED
    origin_location: str | None = None
    destination_location: str | None = None
    vessel_reference: str | None = None
    route_reference: str | None = None
    cargo_references: tuple[str, ...] = ()
    contract_reference: str | None = None
    incoterm_reference: str | None = None
    laycan_start: date | None = None
    laycan_end: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(
            self,
            "transport_mode",
            self.transport_mode if isinstance(self.transport_mode, TransportMode) else TransportMode(str(self.transport_mode)),
        )
        object.__setattr__(
            self,
            "shipment_status",
            self.shipment_status if isinstance(self.shipment_status, ShipmentStatus) else ShipmentStatus(str(self.shipment_status)),
        )
        object.__setattr__(self, "origin_location", _opt_text(self.origin_location, "origin_location"))
        object.__setattr__(self, "destination_location", _opt_text(self.destination_location, "destination_location"))
        object.__setattr__(self, "vessel_reference", _opt_text(self.vessel_reference, "vessel_reference"))
        object.__setattr__(self, "route_reference", _opt_text(self.route_reference, "route_reference"))
        object.__setattr__(
            self,
            "cargo_references",
            tuple(_text(ref, "cargo_reference") for ref in self.cargo_references),
        )
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "incoterm_reference", _opt_text(self.incoterm_reference, "incoterm_reference"))
        laycan_start = _opt_date(self.laycan_start, "laycan_start")
        laycan_end = _opt_date(self.laycan_end, "laycan_end")
        if laycan_start is not None and laycan_end is not None and laycan_end < laycan_start:
            raise ValueError("laycan_end cannot precede laycan_start")
        object.__setattr__(self, "laycan_start", laycan_start)
        object.__setattr__(self, "laycan_end", laycan_end)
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


def create_shipment_observation(
    shipment_id: str,
    *,
    commodity: str,
    transport_mode: TransportMode | str = TransportMode.MARITIME,
    **kwargs: Any,
) -> ShipmentObservation:
    """Create an immutable :class:`ShipmentObservation`."""
    return ShipmentObservation(
        shipment_id=shipment_id,
        commodity=commodity,
        transport_mode=transport_mode,
        **kwargs,
    )
