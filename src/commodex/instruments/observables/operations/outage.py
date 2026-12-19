"""Operational outage observations with explicit separation from legal force majeure (Section 23)."""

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
    OperationalOutageKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "OperationalOutageObservation",
    "create_operational_outage",
    "compute_outage_duration_hours",
    "is_contractually_established_force_majeure",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationalOutageObservation:
    """Immutable externally supplied operational outage record.

    An operational outage observation is strictly a technical/operational fact and does NOT
    establish legal force majeure. Marking ``force_majeure_status=CONTRACTUALLY_DETERMINED``
    requires an explicit ``contractual_determination_reference``.
    """

    outage_id: str
    facility_id: str
    started_at: datetime
    ended_at: datetime | None = None
    expected_end_at: datetime | None = None
    outage_kind: OperationalOutageKind | str = OperationalOutageKind.UNPLANNED
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    unavailable_capacity: Decimal | None = None
    capacity_unit: str | None = None
    unit_id: str | None = None
    cause_code: str | None = None
    cause_description: str | None = None
    force_majeure_status: ForceMajeureClaimStatus | str = ForceMajeureClaimStatus.NOT_DETERMINED
    contractual_determination_reference: str | None = None
    remit_or_notice_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "outage_id", _text(self.outage_id, "outage_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        started = _req_utc(self.started_at, "started_at")
        ended = _opt_utc(self.ended_at, "ended_at")
        expected_end = _opt_utc(self.expected_end_at, "expected_end_at")
        if ended is not None and ended < started:
            raise ValueError("ended_at cannot precede started_at")
        if expected_end is not None and expected_end < started:
            raise ValueError("expected_end_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        object.__setattr__(self, "expected_end_at", expected_end)
        object.__setattr__(
            self,
            "outage_kind",
            self.outage_kind if isinstance(self.outage_kind, OperationalOutageKind) else OperationalOutageKind(str(self.outage_kind)),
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
        object.__setattr__(self, "cause_code", _opt_text(self.cause_code, "cause_code"))
        object.__setattr__(self, "cause_description", _opt_text(self.cause_description, "cause_description"))

        fm_status = (
            self.force_majeure_status
            if isinstance(self.force_majeure_status, ForceMajeureClaimStatus)
            else ForceMajeureClaimStatus(str(self.force_majeure_status))
        )
        det_ref = _opt_text(self.contractual_determination_reference, "contractual_determination_reference")
        if fm_status is ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED and det_ref is None:
            raise ValueError(
                "force_majeure_status=CONTRACTUALLY_DETERMINED requires an explicit "
                "contractual_determination_reference; an operational outage alone is not legal force majeure"
            )
        object.__setattr__(self, "force_majeure_status", fm_status)
        object.__setattr__(self, "contractual_determination_reference", det_ref)
        object.__setattr__(self, "remit_or_notice_reference", _opt_text(self.remit_or_notice_reference, "remit_or_notice_reference"))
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


def create_operational_outage(
    outage_id: str,
    *,
    facility_id: str,
    started_at: datetime,
    outage_kind: OperationalOutageKind | str = OperationalOutageKind.UNPLANNED,
    **kwargs: Any,
) -> OperationalOutageObservation:
    """Create an immutable :class:`OperationalOutageObservation`."""
    return OperationalOutageObservation(
        outage_id=outage_id,
        facility_id=facility_id,
        started_at=started_at,
        outage_kind=outage_kind,
        **kwargs,
    )


def compute_outage_duration_hours(
    obs: OperationalOutageObservation,
    *,
    as_of: datetime | None = None,
) -> Decimal:
    """Compute exact outage duration in hours using ``ended_at`` (or explicit ``as_of`` for ongoing outages)."""
    if not isinstance(obs, OperationalOutageObservation):
        raise TypeError("obs must be an OperationalOutageObservation")
    end = obs.ended_at if obs.ended_at is not None else _opt_utc(as_of, "as_of")
    if end is None:
        raise ValueError("ended_at or explicit as_of timestamp is required to compute outage duration")
    if end < obs.started_at:
        raise ValueError("End timestamp cannot precede outage started_at")
    return elapsed_hours(obs.started_at, end, as_decimal=True)


def is_contractually_established_force_majeure(obs: OperationalOutageObservation) -> bool:
    """Return True ONLY when an explicit contractual determination establishes force majeure."""
    if not isinstance(obs, OperationalOutageObservation):
        raise TypeError("obs must be an OperationalOutageObservation")
    return (
        obs.force_majeure_status is ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED
        and obs.contractual_determination_reference is not None
    )
