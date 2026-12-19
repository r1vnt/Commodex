"""Backward-compatible facade re-exporting Section 16 & Section 30.1 conditions and ``ExpressionCondition``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..expressions.base import ExpressionNode
from ..expressions.evaluation import ExpressionEvaluationStatus, partially_evaluate_expression
from ..primitives.types import BooleanValue, DimensionalValue
from .all_of import AllOfCondition
from .any_of import AnyOfCondition
from .base import ConditionEvaluation, ConditionProtocol, TruthValue
from .comparison import ComparisonCondition, ComparisonOperator
from .event import EventCondition, StateCondition
from .if_else import ConditionalPayoff, IfElsePayoff
from .logical import LogicalCondition, LogicalOperator, NotCondition
from .none_of import NoneOfCondition
from .threshold import RangeCondition, StateThresholdCondition, ThresholdRuleCondition

__all__ = (
    "LogicalOperator",
    "ThresholdRuleCondition",
    "RangeCondition",
    "StateThresholdCondition",
    "EventCondition",
    "StateCondition",
    "ComparisonOperator",
    "ComparisonCondition",
    "ExpressionCondition",
    "LogicalCondition",
    "NotCondition",
    "AllOfCondition",
    "AnyOfCondition",
    "NoneOfCondition",
    "AnyCondition",
    "IfElsePayoff",
    "ConditionalPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpressionCondition:
    """Declarative boolean condition backed by the shared ``payoffs/expressions/`` AST evaluator."""

    expression: ExpressionNode
    condition_id: str = "expr_condition"

    def __post_init__(self) -> None:
        if not isinstance(self.expression, ExpressionNode):
            raise TypeError("expression must be an ExpressionNode")
        object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))

    def get_required_keys(self) -> tuple[str, ...]:
        return ()

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        if isinstance(context, Mapping):
            ev = partially_evaluate_expression(
                self.expression,
                observations=context,
                parameters=context,
                variables=context,
            )
        else:
            ev = partially_evaluate_expression(self.expression, context=context)

        if ev.status is not ExpressionEvaluationStatus.EVALUATED or ev.value is None:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=ev.unresolved_dependencies,
                detail=f"Expression {self.condition_id!r} unresolved",
            )
        if isinstance(ev.value, BooleanValue):
            flag = ev.value.value
        elif isinstance(ev.value, DimensionalValue):
            flag = ev.value.value != Decimal("0")
        else:
            raise TypeError(f"Unsupported expression condition result: {type(ev.value).__name__}")
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if flag else TruthValue.FALSE,
            detail=f"{self.condition_id}={flag}",
        )


AnyCondition = ConditionProtocol
