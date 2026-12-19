"""Explicit two-sided numeric comparison conditions with boundary inclusivity (Section 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal
from .base import ConditionEvaluation, TruthValue, resolve_numeric_value

__all__ = (
    "ComparisonOperator",
    "evaluate_comparison_operator",
    "ComparisonCondition",
)


class ComparisonOperator(StrEnum):
    """Explicit numeric ordering and equality operators with unambiguous boundary semantics."""

    LT = "lt"
    LE = "le"
    GT = "gt"
    GE = "ge"
    EQ = "eq"
    NE = "ne"


def evaluate_comparison_operator(
    left: Decimal,
    operator: ComparisonOperator,
    right: Decimal,
    *,
    tolerance: Decimal = Decimal("0"),
) -> bool:
    """Evaluate a pure ``Decimal`` comparison with explicit operator and optional equality tolerance."""
    if operator is ComparisonOperator.LT:
        return left < right
    if operator is ComparisonOperator.LE:
        return left <= right
    if operator is ComparisonOperator.GT:
        return left > right
    if operator is ComparisonOperator.GE:
        return left >= right
    if operator is ComparisonOperator.EQ:
        return abs(left - right) <= tolerance
    return abs(left - right) > tolerance


@dataclass(frozen=True, slots=True, kw_only=True)
class ComparisonCondition:
    """Compares two numeric operands (observable, state, parameter, or literal Decimal).

    If either operand is unresolved, yields ``TruthValue.UNKNOWN`` with the exact missing key(s).
    """

    operator: ComparisonOperator
    left_key: str | None = None
    left_value: Decimal | None = None
    right_key: str | None = None
    right_value: Decimal | None = None
    tolerance: Decimal = Decimal("0")
    prefer_state: bool = False

    def __post_init__(self) -> None:
        op = self.operator if isinstance(self.operator, ComparisonOperator) else ComparisonOperator(str(self.operator))
        object.__setattr__(self, "operator", op)
        if self.left_key is not None:
            object.__setattr__(self, "left_key", _text(self.left_key, "left_key"))
        if self.left_value is not None:
            object.__setattr__(self, "left_value", _exact_decimal(self.left_value, "left_value"))
        if self.left_key is None and self.left_value is None:
            raise ValueError("ComparisonCondition requires either left_key or left_value")

        if self.right_key is not None:
            object.__setattr__(self, "right_key", _text(self.right_key, "right_key"))
        if self.right_value is not None:
            object.__setattr__(self, "right_value", _exact_decimal(self.right_value, "right_value"))
        if self.right_key is None and self.right_value is None:
            raise ValueError("ComparisonCondition requires either right_key or right_value")

        tol = _exact_decimal(self.tolerance, "tolerance")
        if tol < Decimal("0"):
            raise ValueError(f"tolerance must be >= 0 (got {tol})")
        object.__setattr__(self, "tolerance", tol)

    def get_required_keys(self) -> tuple[str, ...]:
        keys: list[str] = []
        if self.left_key is not None:
            keys.append(self.left_key)
        if self.right_key is not None:
            keys.append(self.right_key)
        return tuple(dict.fromkeys(keys))

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        missing: list[str] = []
        lval, ok_l = resolve_numeric_value(
            context,
            self.left_key,
            static_value=None if self.left_key is not None else self.left_value,
            prefer_state=self.prefer_state,
        )
        if not ok_l or lval is None:
            missing.append(self.left_key or "left")

        rval, ok_r = resolve_numeric_value(
            context,
            self.right_key,
            static_value=None if self.right_key is not None else self.right_value,
            prefer_state=self.prefer_state,
        )
        if not ok_r or rval is None:
            missing.append(self.right_key or "right")

        if missing:
            return ConditionEvaluation(
                truth_value=TruthValue.UNKNOWN,
                unresolved_keys=tuple(missing),
                detail=f"Comparison unresolved ({', '.join(missing)})",
            )

        assert lval is not None and rval is not None
        matched = evaluate_comparison_operator(lval, self.operator, rval, tolerance=self.tolerance)
        return ConditionEvaluation(
            truth_value=TruthValue.TRUE if matched else TruthValue.FALSE,
            detail=f"{lval} {self.operator.value} {rval} -> {matched}",
        )
