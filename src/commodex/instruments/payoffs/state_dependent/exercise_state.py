"""Prior-exercise and cumulative-quantity state-dependent payoffs (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..base import BasePayoff
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStateDependentPayoff, extract_payoff_state

__all__ = ("PriorExerciseDependentPayoff",)


@dataclass(frozen=True, kw_only=True)
class PriorExerciseDependentPayoff(BaseStateDependentPayoff):
    """Gates or scales an inner payoff based on ``PayoffState.exercise_count`` and ``cumulative_quantity``.

    Supports maximum exercise limits, cumulative-volume ceilings (e.g. swing / multi-exercise
    contracts), and step-down multipliers as prior exercises accumulate.
    """

    inner_payoff: BasePayoff
    max_exercises: int | None = None
    max_cumulative_quantity: Decimal | None = None
    step_down_factors: tuple[Decimal, ...] = ()
    exhausted_amount: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.inner_payoff, BasePayoff):
            raise TypeError("inner_payoff must be a BasePayoff")
        if self.max_exercises is not None:
            if isinstance(self.max_exercises, bool) or not isinstance(self.max_exercises, int) or self.max_exercises < 0:
                raise ValueError("max_exercises must be a non-negative int")
        if self.max_cumulative_quantity is not None:
            mcq = _exact_decimal(self.max_cumulative_quantity, "max_cumulative_quantity")
            if mcq < Decimal("0"):
                raise ValueError("max_cumulative_quantity must be >= 0")
            object.__setattr__(self, "max_cumulative_quantity", mcq)
        sdfs = tuple(_exact_decimal(f, "step_down_factor") for f in self.step_down_factors)
        for f in sdfs:
            if f < Decimal("0"):
                raise ValueError("step_down_factors must be >= 0")
        object.__setattr__(self, "step_down_factors", sdfs)
        object.__setattr__(self, "exhausted_amount", _exact_decimal(self.exhausted_amount, "exhausted_amount"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return self.inner_payoff.get_underlying_references()

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (*super().get_dependencies(), *self.inner_payoff.get_dependencies())

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        state = extract_payoff_state(context)
        if state is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=("contractual_state",),
            )

        if self.max_exercises is not None and state.exercise_count >= self.max_exercises:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=self.exhausted_amount,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"exercise_count={state.exercise_count}",
                    f"max_exercises={self.max_exercises}",
                    "capacity_exhausted=True",
                ),
            )

        if (
            self.max_cumulative_quantity is not None
            and state.cumulative_quantity is not None
            and state.cumulative_quantity >= self.max_cumulative_quantity
        ):
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=self.exhausted_amount,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"cumulative_quantity={format(state.cumulative_quantity.normalize(), 'f')}",
                    f"max_cumulative_quantity={format(self.max_cumulative_quantity.normalize(), 'f')}",
                    "capacity_exhausted=True",
                ),
            )

        inner_res = self.inner_payoff.evaluate(context)
        if inner_res.status is not EvaluationStatus.COMPLETE or inner_res.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=inner_res.status,
                outcome_type=inner_res.outcome_type,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=inner_res.unresolved_requirements,
                component_results=(inner_res,),
            )

        factor = Decimal("1")
        if self.step_down_factors:
            idx = min(state.exercise_count, len(self.step_down_factors) - 1)
            factor = self.step_down_factors[idx]

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=inner_res.outcome_type,
            mode=eval_mode,
            value=inner_res.value * factor,
            quantity=inner_res.quantity,
            currency=inner_res.currency or self.currency,
            unit=inner_res.unit or self.currency,
            component_results=(inner_res,),
            diagnostics=(
                f"state_id={state.state_id}",
                f"exercise_count={state.exercise_count}",
                f"step_down_factor={format(factor.normalize(), 'f')}",
            ),
        )
