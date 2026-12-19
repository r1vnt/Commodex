"""Generic Knock-In barrier payoff activating an underlying payoff upon barrier crossing (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseBarrierPayoff
from .trigger_state import BarrierAction, BarrierDirection, BarrierTriggerState

__all__ = ("KnockInBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class KnockInBarrierPayoff(BaseBarrierPayoff):
    """Activates ``underlying_payoff`` once ``path_key`` crosses ``barrier_level`` in ``direction``."""

    action: BarrierAction = BarrierAction.KNOCK_IN
    path_key: str
    barrier_level: Decimal
    direction: BarrierDirection = BarrierDirection.UP

    def __post_init__(self) -> None:
        object.__setattr__(self, "action", BarrierAction.KNOCK_IN)
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        object.__setattr__(self, "barrier_level", _exact_decimal(self.barrier_level, "barrier_level"))
        d = self.direction if isinstance(self.direction, BarrierDirection) else BarrierDirection(str(self.direction))
        object.__setattr__(self, "direction", d)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:barrier_path",
                dependency_kind="observable",
                target_reference=self.path_key,
            ),
            *self.underlying_payoff.get_dependencies(),
        )

    def evaluate_trigger(self, context: Any) -> BarrierTriggerState:
        return self._eval_single_barrier(
            context=context,
            path_key=self.path_key,
            barrier_level=self.barrier_level,
            direction=self.direction,
        )
