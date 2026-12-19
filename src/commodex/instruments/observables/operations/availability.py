"""Facility and unit operational availability observations (Section 23)."""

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
    _positive_decimal,
    _unit_ratio,
)

__all__ = (
    "AvailabilityObservation",
    "create_availability_observation",
    "compute_availability_factor",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AvailabilityObservation:
    """Immutable externally supplied operational availability record (ratio in [0, 1] and/or capacity)."""

    availability_id: str
    facility_id: str
    availability_factor: Decimal
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    available_capacity: Decimal | None = None
    reference_capacity: Decimal | None = None
    capacity_unit: str | None = None
    available_hours: Decimal | None = None
    period_hours: Decimal | None = None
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
        object.__setattr__(self, "availability_id", _text(self.availability_id, "availability_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "availability_factor",
            _unit_ratio(self.availability_factor, "availability_factor"),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if self.available_capacity is not None:
            object.__setattr__(
                self,
                "available_capacity",
                _non_negative_decimal(self.available_capacity, "available_capacity"),
            )
        if self.reference_capacity is not None:
            object.__setattr__(
                self,
                "reference_capacity",
                _positive_decimal(self.reference_capacity, "reference_capacity"),
            )
        if self.available_capacity is not None or self.reference_capacity is not None:
            object.__setattr__(self, "capacity_unit", _text(self.capacity_unit or "", "capacity_unit"))
        else:
            object.__setattr__(self, "capacity_unit", _opt_text(self.capacity_unit, "capacity_unit"))
        if self.available_hours is not None:
            object.__setattr__(self, "available_hours", _non_negative_decimal(self.available_hours, "available_hours"))
        if self.period_hours is not None:
            object.__setattr__(self, "period_hours", _positive_decimal(self.period_hours, "period_hours"))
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


def create_availability_observation(
    availability_id: str,
    *,
    facility_id: str,
    availability_factor: Decimal | int | str,
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT,
    **kwargs: Any,
) -> AvailabilityObservation:
    """Create an immutable :class:`AvailabilityObservation`."""
    return AvailabilityObservation(
        availability_id=availability_id,
        facility_id=facility_id,
        availability_factor=availability_factor,  # type: ignore[arg-type]
        facility_kind=facility_kind,
        **kwargs,
    )


def compute_availability_factor(
    available: Decimal | int | str,
    total_or_reference: Decimal | int | str,
) -> Decimal:
    """Compute exact availability factor ``available / total_or_reference`` in ``[0, 1]``."""
    avail = _non_negative_decimal(available, "available")
    ref = _positive_decimal(total_or_reference, "total_or_reference")
    if avail > ref:
        raise ValueError(f"available ({avail}) cannot exceed total_or_reference ({ref})")
    return avail / ref
