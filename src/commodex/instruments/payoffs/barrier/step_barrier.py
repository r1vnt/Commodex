"""Time-dependent Step Barrier payoff whose barrier level changes along a schedule (Section 11.1 & 11.3)."""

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

__all__ = (
    "BarrierStep",
    "StepBarrierPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BarrierStep:
    """Single step segment of a time-dependent barrier schedule."""

    effective_from: date | datetime
    effective_to: date | datetime
    barrier_level: Decimal

    def __post_init__(self) -> None:
        if type(self.effective_from) is not type(self.effective_to):
            raise TypeError("effective_from and effective_to must have matching type")
        if isinstance(self.effective_from, datetime) and (self.effective_from.tzinfo is None or self.effective_to.tzinfo is None):  # type: ignore[union-attr]
            raise ValueError("BarrierStep datetime bounds must be timezone-aware UTC")
        if self.effective_to < self.effective_from:  # type: ignore[operator]
            raise ValueError("BarrierStep.effective_to cannot precede effective_from")
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))

    def matches(self, pt: BarrierObservation) -> bool:
        if isinstance(self.effective_from, datetime):
            if pt.observed_at is None:
                raise ValueError("StepBarrierPayoff with datetime steps requires observed_at on each BarrierObservation")
            return self.effective_from <= pt.observed_at <= self.effective_to  # type: ignore[operator]
        d = pt.observation_date if pt.observation_date is not None else (pt.observed_at.date() if pt.observed_at else None)
        if d is None:
            raise ValueError("StepBarrierPayoff requires observation_date or observed_at on each BarrierObservation")
        return self.effective_from <= d <= self.effective_to  # type: ignore[operator]


@dataclass(frozen=True, kw_only=True)
class StepBarrierPayoff(BaseBarrierPayoff):
    """Barrier payoff whose trigger threshold varies over time according to ``steps``."""

    path_key: str
    steps: tuple[BarrierStep, ...]
    direction: BarrierDirection = BarrierDirection.UP

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        st = tuple(self.steps)
        if not st:
            raise ValueError("StepBarrierPayoff requires at least one BarrierStep")
        for s in st:
            if not isinstance(s, BarrierStep):
                raise TypeError("All steps must be BarrierStep instances")
        object.__setattr__(self, "steps", st)
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:step_path",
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
                source="step_barrier",
                detail=f"missing_observations:{self.path_key}",
            )

        for pt in obs:
            for step in self.steps:
                if step.matches(pt) and is_barrier_crossed(pt.value, step.barrier_level, self.direction, self.boundary):
                    return BarrierTriggerState(
                        status=BarrierTriggerStatus.TRIGGERED,
                        triggered_at=pt.observed_at,
                        trigger_price=pt.value,
                        breach_fraction=Decimal("1"),
                        source="step_barrier",
                        detail=f"step_barrier_crossed_at:{step.barrier_level}",
                    )

        if not is_monitoring_complete(context, self.path_key):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="step_barrier",
                detail="step_barrier_monitoring_open",
            )

        return BarrierTriggerState(
            status=BarrierTriggerStatus.NOT_TRIGGERED,
            source="step_barrier",
            detail="no_step_barrier_crossed",
        )
