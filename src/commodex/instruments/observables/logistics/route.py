"""Externally supplied route and corridor records (Section 22).

Represents declared or reported voyage corridors only; routing engines and voyage optimisation are excluded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import TransportMode, _freeze_meta, _opt_text, _opt_utc

__all__ = (
    "RouteObservation",
    "create_route_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteObservation:
    """Immutable externally supplied physical transport route or benchmark freight route record."""

    route_id: str
    origin_location: str
    destination_location: str
    transport_mode: TransportMode | str = TransportMode.MARITIME
    route_code: str | None = None
    via_waypoints: tuple[str, ...] = ()
    canal_passages: tuple[str, ...] = ()
    shipment_id: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "route_id", _text(self.route_id, "route_id"))
        object.__setattr__(self, "origin_location", _text(self.origin_location, "origin_location"))
        object.__setattr__(self, "destination_location", _text(self.destination_location, "destination_location"))
        object.__setattr__(
            self,
            "transport_mode",
            self.transport_mode if isinstance(self.transport_mode, TransportMode) else TransportMode(str(self.transport_mode)),
        )
        object.__setattr__(self, "route_code", _opt_text(self.route_code, "route_code"))
        object.__setattr__(
            self,
            "via_waypoints",
            tuple(_text(wp, "via_waypoint") for wp in self.via_waypoints),
        )
        object.__setattr__(
            self,
            "canal_passages",
            tuple(_text(c, "canal_passage") for c in self.canal_passages),
        )
        object.__setattr__(self, "shipment_id", _opt_text(self.shipment_id, "shipment_id"))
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


def create_route_observation(
    route_id: str,
    *,
    origin_location: str,
    destination_location: str,
    transport_mode: TransportMode | str = TransportMode.MARITIME,
    **kwargs: Any,
) -> RouteObservation:
    """Create an immutable externally supplied :class:`RouteObservation`."""
    return RouteObservation(
        route_id=route_id,
        origin_location=origin_location,
        destination_location=destination_location,
        transport_mode=transport_mode,
        **kwargs,
    )
