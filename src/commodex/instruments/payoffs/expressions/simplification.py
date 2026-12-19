"""Conservative, safety-preserving expression simplification (Section 6.5 & 6.6).

Strictly honours Section 6.6 guarantees:
- NEVER alters missing-data behaviour (e.g. never collapses ``0 * ObservableValue("x") -> 0``).
- NEVER crosses or removes contractual ``Round`` stages.
- NEVER reorders or reassociates arithmetic where numerical precision or rounding makes ordering significant.
- Only folds pure constant subtrees, eliminates exact double negation / double logical NOT, and
  prunes constant-condition ``IfElse`` branches (matching short-circuit evaluation semantics).
"""

from __future__ import annotations

from ..primitives.absolute import abs_value
from ..primitives.arithmetic import add, divide, multiply, negate, subtract
from ..primitives.comparisons import eq, ge, gt, le, lt, ne
from ..primitives.dimensional import convert_dimensional_value
from ..primitives.extrema import maximum, minimum
from ..primitives.logical import logical_not
from ..primitives.negative_part import negative_part
from ..primitives.positive_part import positive_part
from ..primitives.powers import power
from ..primitives.types import BooleanValue, DimensionalValue, PrimitiveError
from .arithmetic import (
    Absolute,
    Add,
    Divide,
    Maximum,
    Minimum,
    Multiply,
    Negate,
    NegativePart,
    PositivePart,
    Power,
    Round,
    Subtract,
)
from .base import ExpressionNode
from .comparisons import (
    Equal,
    GreaterThan,
    GreaterThanOrEqual,
    LessThan,
    LessThanOrEqual,
    NotEqual,
)
from .conditional import IfElse
from .constants import Constant
from .logical import And, Not, Or
from .quantities import QuantityConversion
from .walking import transform_expression

__all__ = ("simplify_expression",)


def _simplify_step(node: ExpressionNode) -> ExpressionNode:
    # Never elide or rewrite contractual rounding stages
    if isinstance(node, Round):
        return node

    # Exact double negation / double logical NOT
    if isinstance(node, Negate) and isinstance(node.operand, Negate):
        return node.operand.operand
    if isinstance(node, Not) and isinstance(node.operand, Not):
        return node.operand.operand

    # Short-circuit constant condition pruning (matches exact short-circuit runtime behaviour)
    if isinstance(node, IfElse) and isinstance(node.condition, Constant) and node.condition.is_boolean:
        assert isinstance(node.condition.value, BooleanValue)
        return node.if_true if node.condition.value.value else node.if_false

    # Short-circuit constant And/Or ONLY when leading operand deterministically terminates evaluation
    if isinstance(node, And) and isinstance(node.operands[0], Constant) and node.operands[0].is_boolean:
        assert isinstance(node.operands[0].value, BooleanValue)
        if not node.operands[0].value.value:
            return Constant(BooleanValue(False))
        if len(node.operands) == 1:
            return Constant(BooleanValue(True))
    if isinstance(node, Or) and isinstance(node.operands[0], Constant) and node.operands[0].is_boolean:
        assert isinstance(node.operands[0].value, BooleanValue)
        if node.operands[0].value.value:
            return Constant(BooleanValue(True))
        if len(node.operands) == 1:
            return Constant(BooleanValue(False))

    # Pure constant folding (zero external variables, zero missing-data impact)
    try:
        if isinstance(node, Negate) and isinstance(node.operand, Constant) and node.operand.is_numeric:
            assert isinstance(node.operand.value, DimensionalValue)
            return Constant(negate(node.operand.value))

        if isinstance(node, Not) and isinstance(node.operand, Constant) and node.operand.is_boolean:
            assert isinstance(node.operand.value, BooleanValue)
            return Constant(logical_not(node.operand.value))

        if isinstance(node, PositivePart) and isinstance(node.operand, Constant) and node.operand.is_numeric:
            assert isinstance(node.operand.value, DimensionalValue)
            return Constant(positive_part(node.operand.value))

        if isinstance(node, NegativePart) and isinstance(node.operand, Constant) and node.operand.is_numeric:
            assert isinstance(node.operand.value, DimensionalValue)
            return Constant(negative_part(node.operand.value))

        if isinstance(node, Absolute) and isinstance(node.operand, Constant) and node.operand.is_numeric:
            assert isinstance(node.operand.value, DimensionalValue)
            return Constant(abs_value(node.operand.value))

        if isinstance(node, QuantityConversion) and isinstance(node.operand, Constant) and node.operand.is_numeric:
            assert isinstance(node.operand.value, DimensionalValue)
            return Constant(convert_dimensional_value(node.operand.value, node.target_unit))

        if isinstance(node, (Add, Subtract, Multiply, Divide)):
            if isinstance(node.left, Constant) and isinstance(node.right, Constant):
                if node.left.is_numeric and node.right.is_numeric:
                    assert isinstance(node.left.value, DimensionalValue) and isinstance(node.right.value, DimensionalValue)
                    if isinstance(node, Add):
                        return Constant(add(node.left.value, node.right.value))
                    if isinstance(node, Subtract):
                        return Constant(subtract(node.left.value, node.right.value))
                    if isinstance(node, Multiply):
                        return Constant(multiply(node.left.value, node.right.value))
                    return Constant(divide(node.left.value, node.right.value))

        if isinstance(node, Power) and isinstance(node.base, Constant) and isinstance(node.exponent, Constant):
            if node.base.is_numeric and node.exponent.is_numeric:
                assert isinstance(node.base.value, DimensionalValue) and isinstance(node.exponent.value, DimensionalValue)
                return Constant(power(node.base.value, node.exponent.value))

        if isinstance(node, (Minimum, Maximum)) and all(isinstance(op, Constant) and op.is_numeric for op in node.operands):
            vals = tuple(op.value for op in node.operands)  # type: ignore[union-attr]
            return Constant(minimum(*vals) if isinstance(node, Minimum) else maximum(*vals))  # type: ignore[arg-type]

        if isinstance(node, (GreaterThan, GreaterThanOrEqual, LessThan, LessThanOrEqual, Equal, NotEqual)):
            if isinstance(node.left, Constant) and isinstance(node.right, Constant):
                if node.left.is_numeric and node.right.is_numeric:
                    lv, rv = node.left.value, node.right.value
                    assert isinstance(lv, DimensionalValue) and isinstance(rv, DimensionalValue)
                    if isinstance(node, GreaterThan):
                        return Constant(gt(lv, rv))
                    if isinstance(node, GreaterThanOrEqual):
                        return Constant(ge(lv, rv))
                    if isinstance(node, LessThan):
                        return Constant(lt(lv, rv))
                    if isinstance(node, LessThanOrEqual):
                        return Constant(le(lv, rv))
                    if isinstance(node, Equal):
                        return Constant(eq(lv, rv))
                    return Constant(ne(lv, rv))
    except PrimitiveError:
        # Leave invalid constant subtrees intact so validation/evaluation reports the exact domain/dimensional error
        return node

    return node


def simplify_expression(expr: ExpressionNode) -> ExpressionNode:
    """Conservatively simplify ``expr`` without changing missing-data semantics, rounding stages, or evaluation order."""
    if not isinstance(expr, ExpressionNode):
        raise TypeError(f"Expected ExpressionNode (got {type(expr).__name__})")
    return transform_expression(expr, _simplify_step)
