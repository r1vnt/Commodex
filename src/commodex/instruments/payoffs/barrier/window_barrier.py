"""Window barrier payoff restricting monitoring strictly to a specified time/date window (Section 11.1 & 11.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseBarrierPayoff
from .discrete import BarrierObservation, extract_barrier_path, is_monitoring_complete
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    is_barrier_crossed,
    resolve_prior_or_external_trigger,
)

__all__ = ("WindowBarrierPayoff",)


def _in_window(pt: BarrierObservation, start: date | datetime, end: date | datetime) -> bool:
    if isinstance(start, datetime) and isinstance(end, datetime):
        if pt.observed_at is None:
            raise ValueError("WindowBarrierPayoff with datetime bounds requires observed_at on each BarrierObservation")
        return start <= pt.observed_at <= end
    if pt.observation_date is not None:
        return start <= pt.observation_date <= end  # type: ignore[operator]
    if pt.observed_at is not None:
        return start <= pt.observed_at.date() <= end  # type: ignore[operator]
    raise ValueError("WindowBarrierPayoff requires observation_date or observed_at on each BarrierObservation")


@dataclass(frozen=True, kw_only=True)
class WindowBarrierPayoff(BaseBarrierPayoff):
    """Barrier payoff monitored ONLY during ``[window_start, window_end]``; crossings outside the window are ignored."""

    path_key: str
    barrier_level: Decimal
    direction: BarrierDirection = BarrierDirection.UP
    window_start: date | datetime
    window_end: date | datetime

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        if type(self.window_start) is not type(self.window_end):
            raise TypeError("window_start and window_end must have matching type (both date or both datetime)")
        if isinstance(self.window_start, datetime) and (self.window_start.tzinfo is None or self.window_end.tzinfo is None):  # type: ignore[union-attr]
            raise ValueError("Window datetime bounds must be timezone-aware UTC")
        if self.window_end < self.window_start:  # type: ignore[operator]
            raise ValueError("window_end cannot precede window_start")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:window_path",
                dependency_kind="observable",
                target_reference=self.path_key,
            ),
            *self.underlying_payoff.get_dependencies(),
        )

    def evaluate_trigger(self, context: Any) -> BarrierTriggerState:
        prior = resolve_prior_or_external_trigger(context, external_event_key=self.external_event_key)
        if prior is not None:
            return prior

        obs = extract_barrier_path(context, self.path_key)
        if obs is None or not obs:
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="window_barrier",
                detail=f"missing_observations:{self.path_key}",
            )

        eligible = [pt for pt in obs if _in_window(pt, self.window_start, self.window_end)]
        for pt in eligible:
            if is_barrier_crossed(pt.value, self.barrier_level, self.direction, self.boundary):
                return BarrierTriggerState(
                    status=BarrierTriggerStatus.TRIGGERED,
                    triggered_at=pt.observed_at,
                    trigger_price=pt.value,
                    breach_fraction=Decimal("1"),
                    source="window_barrier",
                    detail="crossed_inside_monitoring_window",
                )

        if not is_monitoring_complete(context, self.path_key):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="window_barrier",
                detail="monitoring_window_open",
            )

        return BarrierTriggerState(
            status=BarrierTriggerStatus.NOT_TRIGGERED,
            source="window_barrier",
            detail="no_crossing_within_window",
        )
