"""Threshold, range, and state-threshold conditions with explicit boundary inclusivity (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..digital.threshold import ThresholdCondition, evaluate_threshold
from ..primitives.types import _exact_decimal
from .base import ConditionEvaluation, TruthValue, resolve_numeric_value
from .comparison import ComparisonOperator, evaluate_comparison_operator

__all__ = (
    "ThresholdRuleCondition",
    "RangeCondition",
    "StateThresholdCondition",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ThresholdRuleCondition:
    """Adapter wrapping :class:`ThresholdCondition` into the 3-valued conditional interface."""

    threshold: ThresholdCondition

    def __post_init__(self) -> None:
        if not isinstance(self.threshold, ThresholdCondition):
            raise TypeError("threshold must be a ThresholdCondition")

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.threshold.observable_key,)

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        res = evaluate_threshold(self.threshold, context)
        return ConditionEvaluation(
            status=res.status,
            unresolved_keys=res.unresolved_keys,
            detail=res.detail,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RangeCondition:
    """Explicit interval membership condition with configurable endpoint inclusivity.

    Supports bounded (``[L, U)``, ``(L, U]``, ``[L, U]``, ``(L, U)``) and half-bounded
    (``x < L``, ``x >= U``) numeric intervals. Returns ``TruthValue.UNKNOWN`` if ``observable_key``
    is missing.
    """

    observable_key: str
    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    include_lower: bool = True
    include_upper: bool = False
    prefer_state: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        lo = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if lo is None and hi is None:
            raise ValueError("RangeCondition requires at least one of lower_bound or upper_bound")
        if not isinstance(self.include_lower, bool) or not isinstance(self.include_upper, bool):
            raise TypeError("include_lower and include_upper must be bools")
        if lo is not None and hi is not None:
            if lo > hi:
                raise ValueError(f"lower_bound ({lo}) cannot exceed upper_bound ({hi})")
            if lo == hi and not (self.include_lower and self.include_upper):
                raise ValueError("Degenerate range with lower_bound == upper_bound requires both bounds inclusive")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.observable_key,)

    def contains(self, x: Decimal) -> bool:
        if self.lower_bound is not None:
            if self.include_lower:
                if x < self.lower_bound:
                    return False
            elif x <= self.lower_bound:
                return False
        if self.upper_bound is not None:
            if self.include_upper:
                if x > self.upper_bound:
                    return False
            elif x >= self.upper_bound:
                return False
        return True

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        val, found = resolve_numeric_value(context, self.observable_key, prefer_state=self.prefer_state)
        if not found or val is None:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=(self.observable_key,),
                detail=f"Missing observable {self.observable_key!r}",
            )
        inside = self.contains(val)
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if inside else TruthValue.FALSE,
            detail=f"{self.observable_key}={val} in range -> {inside}",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class StateThresholdCondition:
    """State-dependent threshold condition (e.g. inventory_level <= min_cushion or exercise_count < max)."""

    state_key: str
    operator: ComparisonOperator
    threshold: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "state_key", _text(self.state_key, "state_key"))
        op = self.operator if isinstance(self.operator, ComparisonOperator) else ComparisonOperator(str(self.operator))
        object.__setattr__(self, "operator", op)
        object.__setattr__(self, "threshold", _exact_decimal(self.threshold, "threshold"))

    def get_required_keys(self) -> tuple[str, ...]:
        return (self.state_key,)

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        val, found = resolve_numeric_value(context, self.state_key, prefer_state=True)
        if not found or val is None:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=(self.state_key,),
                detail=f"State {self.state_key!r} unresolved",
            )
        matched = evaluate_comparison_operator(val, self.operator, self.threshold)
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if matched else TruthValue.FALSE,
            detail=f"state[{self.state_key}]={val} {self.operator.value} {self.threshold} -> {matched}",
        )
