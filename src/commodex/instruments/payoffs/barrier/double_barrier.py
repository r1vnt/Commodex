"""Double barrier payoff referencing independent lower and upper barriers (Section 11.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import BoundaryTreatment
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseBarrierPayoff
from .trigger_state import (
    BarrierDirection,
    BarrierTriggerState,
    BarrierTriggerStatus,
)

__all__ = ("DoubleBarrierPayoff",)


@dataclass(frozen=True, kw_only=True)
class DoubleBarrierPayoff(BaseBarrierPayoff):
    """Barrier payoff triggered when ``path_key`` breaches either ``lower_barrier`` or ``upper_barrier``."""

    path_key: str
    lower_barrier: Decimal
    upper_barrier: Decimal
    lower_boundary: BoundaryTreatment | None = None
    upper_boundary: BoundaryTreatment | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        lo = _exact_decimal(self.lower_barrier, "lower_barrier")
        hi = _exact_decimal(self.upper_barrier, "upper_barrier")
        if hi <= lo:
            raise ValueError(f"upper_barrier ({hi}) must exceed lower_barrier ({lo})")
        object.__setattr__(self, "lower_barrier", lo)
        object.__setattr__(self, "upper_barrier", hi)
        lb = (
            self.boundary
            if self.lower_boundary is None
            else (
                self.lower_boundary
                if isinstance(self.lower_boundary, BoundaryTreatment)
                else BoundaryTreatment(str(self.lower_boundary))
            )
        )
        ub = (
            self.boundary
            if self.upper_boundary is None
            else (
                self.upper_boundary
                if isinstance(self.upper_boundary, BoundaryTreatment)
                else BoundaryTreatment(str(self.upper_boundary))
            )
        )
        object.__setattr__(self, "lower_boundary", lb)
        object.__setattr__(self, "upper_boundary", ub)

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
        low_state = self._eval_single_barrier(
            context=context,
            path_key=self.path_key,
            barrier_level=self.lower_barrier,
            direction=BarrierDirection.DOWN,
            boundary=self.lower_boundary,
        )
        if low_state.is_triggered:
            return low_state

        high_state = self._eval_single_barrier(
            context=context,
            path_key=self.path_key,
            barrier_level=self.upper_barrier,
            direction=BarrierDirection.UP,
            boundary=self.upper_boundary,
        )
        if high_state.is_triggered:
            return high_state

        if low_state.is_indeterminate or high_state.is_indeterminate:
            return BarrierTriggerState(
                status=BarrierTriggerStatus.INDETERMINATE,
                source="double_barrier",
                detail=f"low={low_state.detail};high={high_state.detail}",
            )

        return BarrierTriggerState(
            status=BarrierTriggerStatus.NOT_TRIGGERED,
            source="double_barrier",
            detail="neither_barrier_crossed",
        )
