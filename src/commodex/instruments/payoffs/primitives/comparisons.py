"""Unit-aware comparison primitives returning :class:`BooleanValue` (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from .dimensional import align_compatible_pair
from .types import (
    BooleanValue,
    DimensionalValue,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "ComparisonOp",
    "Compare",
    "compare",
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
)


class ComparisonOp(StrEnum):
    """Supported deterministic comparison operators."""

    EQ = "=="
    NE = "!="
    LT = "<"
    LE = "<="
    GT = ">"
    GE = ">="


def compare(
    left: DimensionalValue | Decimal | int | str,
    op: ComparisonOp,
    right: DimensionalValue | Decimal | int | str,
) -> BooleanValue:
    """Compare two unit-aware quantities after compatible unit alignment."""
    if not isinstance(op, ComparisonOp):
        op = ComparisonOp(op)
    a, b = align_compatible_pair(coerce_dimensional(left), coerce_dimensional(right))
    if op is ComparisonOp.EQ:
        res = a.value == b.value
    elif op is ComparisonOp.NE:
        res = a.value != b.value
    elif op is ComparisonOp.LT:
        res = a.value < b.value
    elif op is ComparisonOp.LE:
        res = a.value <= b.value
    elif op is ComparisonOp.GT:
        res = a.value > b.value
    else:
        res = a.value >= b.value
    return BooleanValue(res)


def eq(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.EQ, right)


def ne(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.NE, right)


def lt(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.LT, right)


def le(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.LE, right)


def gt(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.GT, right)


def ge(left: DimensionalValue | Decimal | int | str, right: DimensionalValue | Decimal | int | str) -> BooleanValue:
    return compare(left, ComparisonOp.GE, right)


@dataclass(frozen=True, slots=True)
class Compare(PrimitiveNode):
    """Composable unit-aware comparison node ``left <op> right``."""

    left: PrimitiveNode
    op: ComparisonOp
    right: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_node(self.left))
        object.__setattr__(self, "op", self.op if isinstance(self.op, ComparisonOp) else ComparisonOp(self.op))
        object.__setattr__(self, "right", coerce_node(self.right))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> BooleanValue:
        return compare(self.left.evaluate(env), self.op, self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} {self.op.value} {self.right.to_symbolic()})"
