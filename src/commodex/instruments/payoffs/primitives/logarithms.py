"""Natural logarithm primitive ``ln(x)`` enforcing dimensionless positive inputs (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .dimensional import require_dimensionless
from .types import (
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "NaturalLog",
    "ln",
)


def ln(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Natural logarithm ``ln(x)``; rejects non-dimensionless or non-positive inputs."""
    v = require_dimensionless(coerce_dimensional(operand), "ln")
    if v.value <= Decimal("0"):
        raise PrimitiveDomainError(f"Natural logarithm domain error: operand must be strictly positive (got {v.value})")
    return DimensionalValue(v.value.ln(), unit="1")


@dataclass(frozen=True, slots=True)
class NaturalLog(PrimitiveNode):
    """Composable natural logarithm node ``ln(operand)``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return ln(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"ln({self.operand.to_symbolic()})"
