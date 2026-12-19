"""Unit-aware power and square root primitives: ``x^p`` and ``sqrt(x)`` (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .dimensional import power_dimensional
from .types import (
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Power",
    "SquareRoot",
    "power",
    "sqrt",
)


def power(
    base: DimensionalValue | Decimal | int | str,
    exponent: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Unit-aware exponentiation ``base ** exponent`` (exponent must be dimensionless)."""
    return power_dimensional(coerce_dimensional(base), coerce_dimensional(exponent))


def sqrt(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Unit-aware square root ``sqrt(x)`` (rejects negative values and non-even dimensional exponents)."""
    v = coerce_dimensional(operand)
    if v.value < Decimal("0"):
        raise PrimitiveDomainError(f"Square root domain error: operand must be non-negative (got {v.value})")
    if v.is_dimensionless:
        return DimensionalValue(v.value.sqrt(), unit="1")
    # Validate dimensional exponent divisibility via power_dimensional, then use exact Decimal sqrt magnitude
    dim_res = power_dimensional(v, DimensionalValue(Decimal("0.5"), unit="1"))
    return DimensionalValue(v.value.sqrt(), unit=dim_res.unit)


@dataclass(frozen=True, slots=True)
class Power(PrimitiveNode):
    """Composable exponentiation node ``base ** exponent``."""

    base: PrimitiveNode
    exponent: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "base", coerce_node(self.base))
        object.__setattr__(self, "exponent", coerce_node(self.exponent))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.base, self.exponent)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return power(self.base.evaluate(env), self.exponent.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.base.required_variables() | self.exponent.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.base.to_symbolic()} ^ {self.exponent.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class SquareRoot(PrimitiveNode):
    """Composable square root node ``sqrt(operand)``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return sqrt(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"sqrt({self.operand.to_symbolic()})"
