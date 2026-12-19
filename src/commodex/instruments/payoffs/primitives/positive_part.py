"""Unit-preserving positive part primitive ``max(x, 0)`` (Section 5.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .types import (
    DimensionalValue,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "PositivePart",
    "positive_part",
)


def positive_part(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Positive part ``max(x, 0)`` preserving ``operand.unit``."""
    v = coerce_dimensional(operand)
    return DimensionalValue(v.value if v.value > Decimal("0") else Decimal("0"), unit=v.unit)


@dataclass(frozen=True, slots=True)
class PositivePart(PrimitiveNode):
    """Composable positive part node ``max(operand, 0)``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return positive_part(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"max({self.operand.to_symbolic()}, 0)"
