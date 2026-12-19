"""Laytime observations, excluded periods, and demurrage/despatch hour summaries (Section 22.1)."""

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
    LaytimeBasis,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "LaytimeExceptionPeriod",
    "LaytimeObservation",
    "LaytimeOutcome",
    "create_laytime_observation",
    "compute_net_laytime_used_hours",
    "compute_laytime_outcome",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class LaytimeExceptionPeriod:
    """Externally declared excluded/excepted time interval not counting against laytime (e.g. weather, shifting)."""

    start_at: datetime
    end_at: datetime
    reason: str
    deduction_fraction: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        start = _req_utc(self.start_at, "start_at")
        end = _req_utc(self.end_at, "end_at")
        if end < start:
            raise ValueError("end_at cannot precede start_at")
        frac = _non_negative_decimal(self.deduction_fraction, "deduction_fraction")
        if frac > Decimal("1"):
            raise ValueError("deduction_fraction cannot exceed 1")
        object.__setattr__(self, "start_at", start)
        object.__setattr__(self, "end_at", end)
        object.__setattr__(self, "reason", _text(self.reason, "reason"))
        object.__setattr__(self, "deduction_fraction", frac)

    @property
    def excluded_hours(self) -> Decimal:
        """Return effective excluded hours for this exception period."""
        return elapsed_hours(self.start_at, self.end_at, as_decimal=True) * self.deduction_fraction


@dataclass(frozen=True, slots=True, kw_only=True)
class LaytimeObservation:
    """Immutable externally supplied laytime record for demurrage / despatch calculation."""

    laytime_id: str
    shipment_id: str
    port_id: str
    laytime_used_hours: Decimal
    laytime_allowed_hours: Decimal | None = None
    laytime_basis: LaytimeBasis | str = LaytimeBasis.SHINC
    commenced_at: datetime | None = None
    completed_at: datetime | None = None
    exceptions: tuple[LaytimeExceptionPeriod, ...] = ()
    statement_of_facts_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    published_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "laytime_id", _text(self.laytime_id, "laytime_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "port_id", _text(self.port_id, "port_id"))
        object.__setattr__(
            self,
            "laytime_used_hours",
            _non_negative_decimal(self.laytime_used_hours, "laytime_used_hours"),
        )
        if self.laytime_allowed_hours is not None:
            object.__setattr__(
                self,
                "laytime_allowed_hours",
                _non_negative_decimal(self.laytime_allowed_hours, "laytime_allowed_hours"),
            )
        object.__setattr__(
            self,
            "laytime_basis",
            self.laytime_basis if isinstance(self.laytime_basis, LaytimeBasis) else LaytimeBasis(str(self.laytime_basis)),
        )
        commenced = _opt_utc(self.commenced_at, "commenced_at")
        completed = _opt_utc(self.completed_at, "completed_at")
        if commenced is not None and completed is not None and completed < commenced:
            raise ValueError("completed_at cannot precede commenced_at")
        object.__setattr__(self, "commenced_at", commenced)
        object.__setattr__(self, "completed_at", completed)
        for item in self.exceptions:
            if not isinstance(item, LaytimeExceptionPeriod):
                raise TypeError("exceptions must contain LaytimeExceptionPeriod instances")
        object.__setattr__(self, "exceptions", tuple(self.exceptions))
        object.__setattr__(
            self,
            "statement_of_facts_reference",
            _opt_text(self.statement_of_facts_reference, "statement_of_facts_reference"),
        )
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


@dataclass(frozen=True, slots=True, kw_only=True)
class LaytimeOutcome:
    """Derived laytime balance showing demurrage hours (excess) or despatch hours (time saved)."""

    laytime_id: str
    shipment_id: str
    laytime_allowed_hours: Decimal
    laytime_used_hours: Decimal
    excluded_hours: Decimal
    demurrage_hours: Decimal
    despatch_hours: Decimal


def create_laytime_observation(
    laytime_id: str,
    *,
    shipment_id: str,
    port_id: str,
    laytime_used_hours: Decimal | int | str,
    laytime_allowed_hours: Decimal | int | str | None = None,
    **kwargs: Any,
) -> LaytimeObservation:
    """Create an immutable :class:`LaytimeObservation`."""
    return LaytimeObservation(
        laytime_id=laytime_id,
        shipment_id=shipment_id,
        port_id=port_id,
        laytime_used_hours=laytime_used_hours,  # type: ignore[arg-type]
        laytime_allowed_hours=laytime_allowed_hours,  # type: ignore[arg-type]
        **kwargs,
    )


def compute_net_laytime_used_hours(
    commenced_at: datetime,
    completed_at: datetime,
    *,
    exceptions: tuple[LaytimeExceptionPeriod, ...] = (),
) -> Decimal:
    """Compute net laytime used hours from gross elapsed time minus explicit exception periods."""
    start = _req_utc(commenced_at, "commenced_at")
    end = _req_utc(completed_at, "completed_at")
    if end < start:
        raise ValueError("completed_at cannot precede commenced_at")
    gross = elapsed_hours(start, end, as_decimal=True)
    excluded = sum((exc.excluded_hours for exc in exceptions), _ZERO)
    if excluded > gross:
        raise ValueError(f"Total excluded exception hours ({excluded}) exceed gross laytime window ({gross})")
    return gross - excluded


def compute_laytime_outcome(obs: LaytimeObservation) -> LaytimeOutcome:
    """Compute demurrage hours (``used > allowed``) or despatch hours (``used < allowed``)."""
    if not isinstance(obs, LaytimeObservation):
        raise TypeError("obs must be a LaytimeObservation")
    if obs.laytime_allowed_hours is None:
        raise ValueError("laytime_allowed_hours is required to compute demurrage or despatch hours")
    excluded = sum((exc.excluded_hours for exc in obs.exceptions), _ZERO)
    diff = obs.laytime_used_hours - obs.laytime_allowed_hours
    demurrage = diff if diff > _ZERO else _ZERO
    despatch = -diff if diff < _ZERO else _ZERO
    return LaytimeOutcome(
        laytime_id=obs.laytime_id,
        shipment_id=obs.shipment_id,
        laytime_allowed_hours=obs.laytime_allowed_hours,
        laytime_used_hours=obs.laytime_used_hours,
        excluded_hours=excluded,
        demurrage_hours=demurrage,
        despatch_hours=despatch,
    )
