"""General contractual-state payoff backed by shared ``payoffs/expressions/`` and ``PayoffState`` (Section 16)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..expressions.base import ExpressionNode
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..linear.base import RoundingConfig, _extract_mode, apply_rounding
from ..primitives.types import DimensionalValue
from ..types import PayoffResult
from .base import BaseStateDependentPayoff, extract_payoff_state

__all__ = ("ContractualStatePayoff",)


@dataclass(frozen=True, kw_only=True)
class ContractualStatePayoff(BaseStateDependentPayoff):
    """Evaluates a declarative :class:`ExpressionNode` combining observations and immutable :class:`PayoffState`."""

    expression: ExpressionNode
    required_state_keys: tuple[str, ...] = ()
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.expression, ExpressionNode):
            raise TypeError("expression must be an ExpressionNode")
        object.__setattr__(self, "required_state_keys", tuple(str(k) for k in self.required_state_keys))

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

        state_map: dict[str, Any] = dict(state.values)
        state_map["step_index"] = state.step_index
        state_map["exercise_count"] = state.exercise_count
        if state.inventory_level is not None:
            state_map["inventory_level"] = state.inventory_level
        if state.cumulative_quantity is not None:
            state_map["cumulative_quantity"] = state.cumulative_quantity
        if state.barrier_triggered is not None:
            state_map["barrier_triggered"] = state.barrier_triggered

        missing_keys = [k for k in self.required_state_keys if k not in state_map]
        if missing_keys:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(f"state.{k}" for k in missing_keys),
            )

        if isinstance(context, Mapping):
            ev = partially_evaluate_expression(
                self.expression,
                observations=context,
                parameters=context,
                variables=context,
                state=state_map,
            )
        else:
            ev = partially_evaluate_expression(
                self.expression,
                context=context,
                state=state_map,
            )

        if ev.status is not ExpressionEvaluationStatus.EVALUATED or ev.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=(
                    EvaluationStatus.PARTIAL
                    if ev.status is ExpressionEvaluationStatus.PARTIAL
                    else EvaluationStatus.UNRESOLVED
                ),
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=ev.unresolved_dependencies,
                diagnostics=(f"state_id={state.state_id}",),
            )

        if not isinstance(ev.value, DimensionalValue):
            raise TypeError(
                f"ContractualStatePayoff expression must evaluate to a numeric DimensionalValue (got {type(ev.value).__name__})"
            )

        val = apply_rounding(ev.value.value, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=ev.value.unit or self.currency,
            diagnostics=(f"state_id={state.state_id}", f"step_index={state.step_index}"),
        )
