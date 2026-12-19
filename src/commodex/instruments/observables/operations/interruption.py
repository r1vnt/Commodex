"""Operational service interruption observations (Section 23)."""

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
    InterruptionKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "InterruptionObservation",
    "create_interruption_observation",
    "compute_interruption_duration_hours",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InterruptionObservation:
    """Immutable externally supplied operational service interruption record."""

    interruption_id: str
    facility_id: str
    started_at: datetime
    ended_at: datetime | None = None
    interruption_kind: InterruptionKind | str = InterruptionKind.FIRM_SERVICE_INTERRUPTION
    facility_kind: FacilityKind | str = FacilityKind.PIPELINE
    interrupted_quantity: Decimal | None = None
    unit: str | None = None
    notice_given_at: datetime | None = None
    notice_reference: str | None = None
    force_majeure_status: ForceMajeureClaimStatus | str = ForceMajeureClaimStatus.NOT_DETERMINED
    contractual_determination_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "interruption_id", _text(self.interruption_id, "interruption_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        started = _req_utc(self.started_at, "started_at")
        ended = _opt_utc(self.ended_at, "ended_at")
        if ended is not None and ended < started:
            raise ValueError("ended_at cannot precede started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "ended_at", ended)
        object.__setattr__(
            self,
            "interruption_kind",
            self.interruption_kind
            if isinstance(self.interruption_kind, InterruptionKind)
            else InterruptionKind(str(self.interruption_kind)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if self.interrupted_quantity is not None:
            object.__setattr__(
                self,
                "interrupted_quantity",
                _non_negative_decimal(self.interrupted_quantity, "interrupted_quantity"),
            )
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "notice_given_at", _opt_utc(self.notice_given_at, "notice_given_at"))
        object.__setattr__(self, "notice_reference", _opt_text(self.notice_reference, "notice_reference"))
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


def create_interruption_observation(
    interruption_id: str,
    *,
    facility_id: str,
    started_at: datetime,
    interruption_kind: InterruptionKind | str = InterruptionKind.FIRM_SERVICE_INTERRUPTION,
    **kwargs: Any,
) -> InterruptionObservation:
    """Create an immutable :class:`InterruptionObservation`."""
    return InterruptionObservation(
        interruption_id=interruption_id,
        facility_id=facility_id,
        started_at=started_at,
        interruption_kind=interruption_kind,
        **kwargs,
    )


def compute_interruption_duration_hours(
    obs: InterruptionObservation,
    *,
    as_of: datetime | None = None,
) -> Decimal:
    """Compute exact interruption duration in hours using ``ended_at`` or explicit ``as_of``."""
    if not isinstance(obs, InterruptionObservation):
        raise TypeError("obs must be an InterruptionObservation")
    end = obs.ended_at if obs.ended_at is not None else _opt_utc(as_of, "as_of")
    if end is None:
        raise ValueError("ended_at or explicit as_of timestamp is required")
    if end < obs.started_at:
        raise ValueError("End timestamp cannot precede interruption started_at")
    return elapsed_hours(obs.started_at, end, as_decimal=True)
