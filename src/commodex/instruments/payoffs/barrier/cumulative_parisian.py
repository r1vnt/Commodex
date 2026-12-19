"""Cumulative Parisian barrier payoff requiring accumulated duration beyond the barrier (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseBarrierPayoff
from .discrete import extract_barrier_path, is_monitoring_complete
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
    is_barrier_crossed,
    resolve_prior_or_external_trigger,
)

__all__ = ("CumulativeParisianBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class CumulativeParisianBarrierPayoff(BaseBarrierPayoff):
    """Triggers once accumulated (non-contiguous) duration beyond ``barrier_level`` reaches ``required_duration_hours``."""

    path_key: str
    barrier_level: Decimal
    direction: BarrierDirection = BarrierDirection.UP
    required_duration_hours: Decimal
    default_step_hours: Decimal = Decimal("24")

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)
        req = _exact_decimal(self.required_duration_hours, "required_duration_hours")
        if req <= Decimal("0"):
            raise ValueError("required_duration_hours must be > 0")
        object.__setattr__(self, "required_duration_hours", req)
        step = _exact_decimal(self.default_step_hours, "default_step_hours")
        if step <= Decimal("0"):
            raise ValueError("default_step_hours must be > 0")
        object.__setattr__(self, "default_step_hours", step)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cum_parisian_path",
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
                source="cumulative_parisian_barrier",
                detail=f"missing_observations:{self.path_key}",
            )

        cumulative = Decimal("0")
        for idx, pt in enumerate(obs):
            if is_barrier_crossed(pt.value, self.barrier_level, self.direction, self.boundary):
                if idx > 0 and pt.observed_at is not None and obs[idx - 1].observed_at is not None:
                    dt = Decimal(str((pt.observed_at - obs[idx - 1].observed_at).total_seconds())) / Decimal("3600")
                    inc = dt if dt > Decimal("0") else self.default_step_hours
                else:
                    inc = self.default_step_hours
                cumulative += inc
                if cumulative >= self.required_duration_hours:
                    return BarrierTriggerState(
                        status=BarrierTriggerStatus.TRIGGERED,
                        triggered_at=pt.observed_at,
                        trigger_price=pt.value,
                        breach_fraction=Decimal("1"),
                        cumulative_breach_hours=cumulative,
                        source="cumulative_parisian_barrier",
                        detail="cumulative_duration_reached",
                    )

        if not is_monitoring_complete(context, self.path_key):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                cumulative_breach_hours=cumulative,
                source="cumulative_parisian_barrier",
                detail="cumulative_parisian_monitoring_open",
            )

        return BarrierTriggerState(
            status=BarrierTriggerStatus.NOT_TRIGGERED,
            cumulative_breach_hours=cumulative,
            source="cumulative_parisian_barrier",
            detail="cumulative_duration_not_reached",
        )
