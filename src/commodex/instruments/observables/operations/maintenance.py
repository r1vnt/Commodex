"""Facility maintenance window observations for storage and capacity availability (Section 23)."""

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
    FacilityKind,
    MaintenanceKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "MaintenanceObservation",
    "create_maintenance_observation",
    "compute_maintenance_duration_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MaintenanceObservation:
    """Immutable externally supplied facility maintenance or turnaround record."""

    maintenance_id: str
    facility_id: str
    started_at: datetime
    ended_at: datetime
    maintenance_kind: MaintenanceKind | str = MaintenanceKind.SCHEDULED
    facility_kind: FacilityKind | str = FacilityKind.GAS_STORAGE
    unavailable_capacity: Decimal | None = None
    capacity_unit: str | None = None
    unit_id: str | None = None
    notice_reference: str | None = None
    description: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "maintenance_id", _text(self.maintenance_id, "maintenance_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        started = _req_utc(self.started_at, "started_at")
        ended = _req_utc(self.ended_at, "ended_at")
        if ended < started:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        object.__setattr__(
            self,
            "maintenance_kind",
            self.maintenance_kind
            if isinstance(self.maintenance_kind, MaintenanceKind)
            else MaintenanceKind(str(self.maintenance_kind)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if self.unavailable_capacity is not None:
            object.__setattr__(
                self,
                "unavailable_capacity",
                _non_negative_decimal(self.unavailable_capacity, "unavailable_capacity"),
            )
            object.__setattr__(self, "capacity_unit", _text(self.capacity_unit or "", "capacity_unit"))
        else:
            object.__setattr__(self, "capacity_unit", _opt_text(self.capacity_unit, "capacity_unit"))
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "notice_reference", _opt_text(self.notice_reference, "notice_reference"))
        object.__setattr__(self, "description", _opt_text(self.description, "description"))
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


def create_maintenance_observation(
    maintenance_id: str,
    *,
    facility_id: str,
    started_at: datetime,
    ended_at: datetime,
    maintenance_kind: MaintenanceKind | str = MaintenanceKind.SCHEDULED,
    **kwargs: Any,
) -> MaintenanceObservation:
    """Create an immutable :class:`MaintenanceObservation`."""
    return MaintenanceObservation(
        maintenance_id=maintenance_id,
        facility_id=facility_id,
        started_at=started_at,
        ended_at=ended_at,
        maintenance_kind=maintenance_kind,
        **kwargs,
    )


def compute_maintenance_duration_hours(obs: MaintenanceObservation) -> Decimal:
    """Compute exact duration of a maintenance window in hours."""
    if not isinstance(obs, MaintenanceObservation):
        raise TypeError("obs must be a MaintenanceObservation")
    return elapsed_hours(obs.started_at, obs.ended_at, as_decimal=True)
