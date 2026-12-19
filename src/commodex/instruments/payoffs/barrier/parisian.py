"""Parisian barrier payoff requiring a consecutive duration beyond the barrier (Section 11.1)."""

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

__all__ = ("ParisianBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class ParisianBarrierPayoff(BaseBarrierPayoff):
    """Triggers only when price remains beyond ``barrier_level`` continuously for ``required_duration_hours`` (or ``step_hours`` per observation)."""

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
                dependency_id=f"{self.payoff_id}:parisian_path",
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
                source="parisian_barrier",
                detail=f"missing_observations:{self.path_key}",
            )

        consecutive = Decimal("0")
        max_consecutive = Decimal("0")
        cumulative = Decimal("0")

        for idx, pt in enumerate(obs):
            if is_barrier_crossed(pt.value, self.barrier_level, self.direction, self.boundary):
                if idx > 0 and pt.observed_at is not None and obs[idx - 1].observed_at is not None:
                    dt = Decimal(str((pt.observed_at - obs[idx - 1].observed_at).total_seconds())) / Decimal("3600")
                    inc = dt if dt > Decimal("0") else self.default_step_hours
                else:
                    inc = self.default_step_hours
                consecutive += inc
                cumulative += inc
                if consecutive > max_consecutive:
                    max_consecutive = consecutive
                if consecutive >= self.required_duration_hours:
                    return BarrierTriggerState(
                        status=BarrierTriggerStatus.TRIGGERED,
                        triggered_at=pt.observed_at,
                        trigger_price=pt.value,
                        breach_fraction=Decimal("1"),
                        consecutive_breach_hours=consecutive,
                        cumulative_breach_hours=cumulative,
                        source="parisian_barrier",
                        detail="consecutive_duration_reached",
                    )
            else:
                # Returning inside the barrier resets the Parisian consecutive clock!
                consecutive = Decimal("0")

        if not is_monitoring_complete(context, self.path_key):
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                consecutive_breach_hours=max_consecutive,
                cumulative_breach_hours=cumulative,
                source="parisian_barrier",
                detail="parisian_monitoring_open",
            )

        return BarrierTriggerState(
            status=BarrierTriggerStatus.NOT_TRIGGERED,
            consecutive_breach_hours=max_consecutive,
            cumulative_breach_hours=cumulative,
            source="parisian_barrier",
            detail="consecutive_duration_not_reached",
        )
