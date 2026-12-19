"""Operating hours, starts, and standby observations for facility fees and exposure (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    FacilityKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "OperatingHoursObservation",
    "create_operating_hours_observation",
    "compute_equivalent_operating_hours",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperatingHoursObservation:
    """Immutable externally supplied operating hours, starts, and standby record for a facility or unit."""

    operating_hours_id: str
    facility_id: str
    fired_or_running_hours: Decimal
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    standby_hours: Decimal = _ZERO
    unavailable_hours: Decimal = _ZERO
    starts_count: int = 0
    trips_count: int = 0
    unit_id: str | None = None
    interval: ObservationWindow | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "operating_hours_id", _text(self.operating_hours_id, "operating_hours_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "fired_or_running_hours",
            _non_negative_decimal(self.fired_or_running_hours, "fired_or_running_hours"),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "standby_hours", _non_negative_decimal(self.standby_hours, "standby_hours"))
        object.__setattr__(self, "unavailable_hours", _non_negative_decimal(self.unavailable_hours, "unavailable_hours"))
        if isinstance(self.starts_count, bool) or not isinstance(self.starts_count, int) or self.starts_count < 0:
            raise ValueError("starts_count must be a non-negative integer")
        if isinstance(self.trips_count, bool) or not isinstance(self.trips_count, int) or self.trips_count < 0:
            raise ValueError("trips_count must be a non-negative integer")
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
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


def create_operating_hours_observation(
    operating_hours_id: str,
    *,
    facility_id: str,
    fired_or_running_hours: Decimal | int | str,
    **kwargs: Any,
) -> OperatingHoursObservation:
    """Create an immutable :class:`OperatingHoursObservation`."""
    return OperatingHoursObservation(
        operating_hours_id=operating_hours_id,
        facility_id=facility_id,
        fired_or_running_hours=fired_or_running_hours,  # type: ignore[arg-type]
        **kwargs,
    )


def compute_equivalent_operating_hours(
    obs: OperatingHoursObservation,
    *,
    hours_per_start: Decimal | int | str = Decimal("0"),
    hours_per_trip: Decimal | int | str = Decimal("0"),
) -> Decimal:
    """Compute contractual equivalent operating hours (EOH) using explicit start/trip weighting factors."""
    if not isinstance(obs, OperatingHoursObservation):
        raise TypeError("obs must be an OperatingHoursObservation")
    h_start = _non_negative_decimal(hours_per_start, "hours_per_start")
    h_trip = _non_negative_decimal(hours_per_trip, "hours_per_trip")
    return obs.fired_or_running_hours + Decimal(obs.starts_count) * h_start + Decimal(obs.trips_count) * h_trip
