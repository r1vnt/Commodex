"""Unit-preserving absolute value primitive ``|x|`` (Section 5.2)."""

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
    "Absolute",
    "abs_value",
)


def abs_value(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Absolute value ``|x|`` preserving ``operand.unit``."""
    v = coerce_dimensional(operand)
    return DimensionalValue(abs(v.value), unit=v.unit)


@dataclass(frozen=True, slots=True)
class Absolute(PrimitiveNode):
    """Composable absolute value node ``|operand|``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return abs_value(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"|{self.operand.to_symbolic()}|"
