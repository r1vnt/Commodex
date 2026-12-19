"""Facility downtime observations for service interruption and fee adjustments (Section 23)."""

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
    ForceMajeureClaimStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "DowntimeObservation",
    "create_downtime_observation",
    "compute_downtime_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DowntimeObservation:
    """Immutable externally supplied facility downtime interval or duration record."""

    downtime_id: str
    facility_id: str
    downtime_hours: Decimal
    is_planned: bool = False
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    started_at: datetime | None = None
    ended_at: datetime | None = None
    unit_id: str | None = None
    reason: str | None = None
    excused_under_contract_reference: str | None = None
    force_majeure_status: ForceMajeureClaimStatus | str = ForceMajeureClaimStatus.NOT_DETERMINED
    contractual_determination_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "downtime_id", _text(self.downtime_id, "downtime_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "downtime_hours", _non_negative_decimal(self.downtime_hours, "downtime_hours"))
        if not isinstance(self.is_planned, bool):
            raise TypeError("is_planned must be a bool")
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        started = _opt_utc(self.started_at, "started_at")
        ended = _opt_utc(self.ended_at, "ended_at")
        if started is not None and ended is not None and ended < started:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
        object.__setattr__(
            self,
            "excused_under_contract_reference",
            _opt_text(self.excused_under_contract_reference, "excused_under_contract_reference"),
        )
        fm_status = (
            self.force_majeure_status
            if isinstance(self.force_majeure_status, ForceMajeureClaimStatus)
            else ForceMajeureClaimStatus(str(self.force_majeure_status))
        )
        det_ref = _opt_text(self.contractual_determination_reference, "contractual_determination_reference")
        if fm_status is ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED and det_ref is None:
            raise ValueError(
                "force_majeure_status=CONTRACTUALLY_DETERMINED requires contractual_determination_reference"
            )
        object.__setattr__(self, "force_majeure_status", fm_status)
        object.__setattr__(self, "contractual_determination_reference", det_ref)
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


def create_downtime_observation(
    downtime_id: str,
    *,
    facility_id: str,
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
    downtime_hours: Decimal | int | str | None = None,
    **kwargs: Any,
) -> DowntimeObservation:
    """Create a :class:`DowntimeObservation` from explicit duration or start/end timestamps."""
    if downtime_hours is None:
        if started_at is None or ended_at is None:
            raise ValueError("Provide either downtime_hours or both started_at and ended_at")
        hours = compute_downtime_hours(started_at, ended_at)
    else:
        hours = _non_negative_decimal(downtime_hours, "downtime_hours")
    return DowntimeObservation(
        downtime_id=downtime_id,
        facility_id=facility_id,
        downtime_hours=hours,
        started_at=started_at,
        ended_at=ended_at,
        **kwargs,
    )


def compute_downtime_hours(started_at: datetime, ended_at: datetime) -> Decimal:
    """Compute exact downtime duration in hours between two aware timestamps."""
    start = _req_utc(started_at, "started_at")
    end = _req_utc(ended_at, "ended_at")
    if end < start:
        raise ValueError("ended_at cannot precede started_at")
    return elapsed_hours(start, end, as_decimal=True)
