"""Exponential primitive ``exp(x)`` enforcing dimensionless inputs (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, Overflow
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
    "Exponential",
    "exp",
)


def exp(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Exponential ``e^x``; rejects non-dimensionless inputs and numerical overflow."""
    v = require_dimensionless(coerce_dimensional(operand), "exp")
    try:
        res = v.value.exp()
    except (Overflow, InvalidOperation) as exc:
        raise PrimitiveDomainError(f"Exponential domain/overflow error for operand {v.value}: {exc}") from exc
    if not res.is_finite():
        raise PrimitiveDomainError(f"Exponential produced non-finite value for operand {v.value}")
    return DimensionalValue(res, unit="1")


@dataclass(frozen=True, slots=True)
class Exponential(PrimitiveNode):
    """Composable exponential node ``exp(operand)``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return exp(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"exp({self.operand.to_symbolic()})"
