"""Parametric and digital threshold-exceeded event observations (Section 27.1)."""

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
    ThresholdDirection,
    _exact_decimal,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "ThresholdObservation",
    "evaluate_threshold_event",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdObservation:
    """Immutable observation recording whether an underlying observable crossed a parametric threshold."""

    threshold_event_id: str
    observable_reference: str
    threshold_level: Decimal
    observed_value: Decimal
    unit: str
    direction: ThresholdDirection | str
    is_triggered: bool
    observed_at: datetime
    contract_reference: str | None = None
    source_observation_reference: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.CALCULATED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "threshold_event_id", _text(self.threshold_event_id, "threshold_event_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        object.__setattr__(self, "threshold_level", _exact_decimal(self.threshold_level, "threshold_level"))
        object.__setattr__(self, "observed_value", _exact_decimal(self.observed_value, "observed_value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "direction",
            self.direction if isinstance(self.direction, ThresholdDirection) else ThresholdDirection(str(self.direction).strip().lower()),
        )
        if not isinstance(self.is_triggered, bool):
            raise TypeError("is_triggered must be a bool")
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "source_observation_reference", _opt_text(self.source_observation_reference, "source_observation_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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


def _check_threshold(observed: Decimal, level: Decimal, direction: ThresholdDirection) -> bool:
    if direction is ThresholdDirection.STRICTLY_ABOVE:
        return observed > level
    if direction is ThresholdDirection.AT_OR_ABOVE:
        return observed >= level
    if direction is ThresholdDirection.STRICTLY_BELOW:
        return observed < level
    return observed <= level


def evaluate_threshold_event(
    threshold_event_id: str,
    *,
    observable_reference: str,
    observed_value: Decimal | int | str,
    threshold_level: Decimal | int | str,
    unit: str,
    direction: ThresholdDirection | str,
    observed_at: datetime,
    **kwargs: Any,
) -> ThresholdObservation:
    """Evaluate a parametric/digital threshold trigger and return an immutable :class:`ThresholdObservation`."""
    obs_val = _exact_decimal(observed_value, "observed_value")
    lvl = _exact_decimal(threshold_level, "threshold_level")
    dir_enum = direction if isinstance(direction, ThresholdDirection) else ThresholdDirection(str(direction).strip().lower())
    triggered = _check_threshold(obs_val, lvl, dir_enum)
    return ThresholdObservation(
        threshold_event_id=threshold_event_id,
        observable_reference=observable_reference,
        threshold_level=lvl,
        observed_value=obs_val,
        unit=unit,
        direction=dir_enum,
        is_triggered=triggered,
        observed_at=observed_at,
        **kwargs,
    )
