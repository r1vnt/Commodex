"""Generation and flow ramp-rate observations (Section 23)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    FacilityKind,
    RampDirection,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "RampRateObservation",
    "create_ramp_rate_observation",
    "compute_ramp_duration_minutes",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RampRateObservation:
    """Immutable externally supplied generation or flow ramp-rate observation (e.g. MW/min)."""

    ramp_id: str
    facility_id: str
    ramp_rate: Decimal
    rate_unit: str
    direction: RampDirection | str = RampDirection.RAMP_UP
    facility_kind: FacilityKind | str = FacilityKind.POWER_PLANT
    is_technical_limit: bool = False
    starting_level: Decimal | None = None
    target_level: Decimal | None = None
    level_unit: str | None = None
    unit_id: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "ramp_id", _text(self.ramp_id, "ramp_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "ramp_rate", _positive_decimal(self.ramp_rate, "ramp_rate"))
        object.__setattr__(self, "rate_unit", _text(self.rate_unit, "rate_unit"))
        object.__setattr__(
            self,
            "direction",
            self.direction if isinstance(self.direction, RampDirection) else RampDirection(str(self.direction)),
        )
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        if not isinstance(self.is_technical_limit, bool):
            raise TypeError("is_technical_limit must be a bool")
        if self.starting_level is not None:
            object.__setattr__(self, "starting_level", _non_negative_decimal(self.starting_level, "starting_level"))
        if self.target_level is not None:
            object.__setattr__(self, "target_level", _non_negative_decimal(self.target_level, "target_level"))
        if self.starting_level is not None or self.target_level is not None:
            object.__setattr__(self, "level_unit", _text(self.level_unit or "", "level_unit"))
        else:
            object.__setattr__(self, "level_unit", _opt_text(self.level_unit, "level_unit"))
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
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


def create_ramp_rate_observation(
    ramp_id: str,
    *,
    facility_id: str,
    ramp_rate: Decimal | int | str,
    rate_unit: str = "MW/min",
    direction: RampDirection | str = RampDirection.RAMP_UP,
    **kwargs: Any,
) -> RampRateObservation:
    """Create an immutable :class:`RampRateObservation`."""
    return RampRateObservation(
        ramp_id=ramp_id,
        facility_id=facility_id,
        ramp_rate=ramp_rate,  # type: ignore[arg-type]
        rate_unit=rate_unit,
        direction=direction,
        **kwargs,
    )


def compute_ramp_duration_minutes(
    delta_output: Decimal | int | str,
    ramp_rate_per_minute: Decimal | int | str,
) -> Decimal:
    """Compute exact minutes required to traverse ``abs(delta_output)`` at ``ramp_rate_per_minute``."""
    from .types import _exact_decimal

    delta = abs(_exact_decimal(delta_output, "delta_output"))
    rate = _positive_decimal(ramp_rate_per_minute, "ramp_rate_per_minute")
    return delta / rate
