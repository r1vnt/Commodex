"""Externally supplied port call observations (Section 22)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import PortCallPhase, _freeze_meta, _opt_text, _opt_utc

__all__ = (
    "PortCallObservation",
    "create_port_call_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PortCallObservation:
    """Immutable externally supplied port call record for a shipment or vessel."""

    port_call_id: str
    shipment_id: str
    port_id: str
    port_code: str | None = None
    berth_reference: str | None = None
    phase: PortCallPhase | str = PortCallPhase.BERTHED
    arrival_at: datetime | None = None
    nor_tendered_at: datetime | None = None
    berthed_at: datetime | None = None
    departed_at: datetime | None = None
    vessel_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "port_call_id", _text(self.port_call_id, "port_call_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "port_id", _text(self.port_id, "port_id"))
        object.__setattr__(self, "port_code", _opt_text(self.port_code, "port_code"))
        object.__setattr__(self, "berth_reference", _opt_text(self.berth_reference, "berth_reference"))
        object.__setattr__(
            self,
            "phase",
            self.phase if isinstance(self.phase, PortCallPhase) else PortCallPhase(str(self.phase)),
        )
        arrival_at = _opt_utc(self.arrival_at, "arrival_at")
        nor_tendered_at = _opt_utc(self.nor_tendered_at, "nor_tendered_at")
        berthed_at = _opt_utc(self.berthed_at, "berthed_at")
        departed_at = _opt_utc(self.departed_at, "departed_at")
        if arrival_at is not None and departed_at is not None and departed_at < arrival_at:
            raise ValueError("departed_at cannot precede arrival_at")
        if berthed_at is not None and departed_at is not None and departed_at < berthed_at:
            raise ValueError("departed_at cannot precede berthed_at")
        object.__setattr__(self, "arrival_at", arrival_at)
        object.__setattr__(self, "nor_tendered_at", nor_tendered_at)
        object.__setattr__(self, "berthed_at", berthed_at)
        object.__setattr__(self, "departed_at", departed_at)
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


def create_port_call_observation(
    port_call_id: str,
    *,
    shipment_id: str,
    port_id: str,
    **kwargs: Any,
) -> PortCallObservation:
    """Create an immutable :class:`PortCallObservation`."""
    return PortCallObservation(
        port_call_id=port_call_id,
        shipment_id=shipment_id,
        port_id=port_id,
        **kwargs,
    )
