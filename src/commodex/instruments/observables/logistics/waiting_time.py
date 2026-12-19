"""Waiting time observations for demurrage and detention charges (Section 22.1)."""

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
from .types import (
    WaitingReason,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "WaitingTimeObservation",
    "create_waiting_time_observation",
    "compute_waiting_time_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WaitingTimeObservation:
    """Immutable externally supplied waiting-time observation (anchorage, berth, canal, weather)."""

    waiting_id: str
    shipment_id: str
    location_id: str
    waiting_hours: Decimal
    reason: WaitingReason | str = WaitingReason.OTHER
    started_at: datetime | None = None
    ended_at: datetime | None = None
    is_billable: bool = True
    counts_as_laytime: bool = True
    vessel_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "waiting_id", _text(self.waiting_id, "waiting_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "location_id", _text(self.location_id, "location_id"))
        object.__setattr__(self, "waiting_hours", _non_negative_decimal(self.waiting_hours, "waiting_hours"))
        object.__setattr__(
            self,
            "reason",
            self.reason if isinstance(self.reason, WaitingReason) else WaitingReason(str(self.reason)),
        )
        started = _opt_utc(self.started_at, "started_at")
        ended = _opt_utc(self.ended_at, "ended_at")
        if started is not None and ended is not None and ended < started:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        if not isinstance(self.is_billable, bool):
            raise TypeError("is_billable must be a bool")
        if not isinstance(self.counts_as_laytime, bool):
            raise TypeError("counts_as_laytime must be a bool")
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


def create_waiting_time_observation(
    waiting_id: str,
    *,
    shipment_id: str,
    location_id: str,
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
    waiting_hours: Decimal | int | str | None = None,
    reason: WaitingReason | str = WaitingReason.OTHER,
    **kwargs: Any,
) -> WaitingTimeObservation:
    """Create a :class:`WaitingTimeObservation` from an explicit duration or start/end timestamps."""
    if waiting_hours is None:
        if started_at is None or ended_at is None:
            raise ValueError("Provide either waiting_hours or both started_at and ended_at")
        hours = compute_waiting_time_hours(started_at, ended_at)
    else:
        hours = _non_negative_decimal(waiting_hours, "waiting_hours")
    return WaitingTimeObservation(
        waiting_id=waiting_id,
        shipment_id=shipment_id,
        location_id=location_id,
        waiting_hours=hours,
        reason=reason,
        started_at=started_at,
        ended_at=ended_at,
        **kwargs,
    )


def compute_waiting_time_hours(started_at: datetime, ended_at: datetime) -> Decimal:
    """Compute exact waiting hours between two aware timestamps."""
    start = _req_utc(started_at, "started_at")
    end = _req_utc(ended_at, "ended_at")
    if end < start:
        raise ValueError("ended_at cannot precede started_at")
    return elapsed_hours(start, end, as_decimal=True)
