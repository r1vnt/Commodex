"""Unit-aware extrema primitives: ``max(x, y, ...)`` and ``min(x, y, ...)`` (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .dimensional import align_compatible_pair
from .types import (
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Maximum",
    "Minimum",
    "maximum",
    "minimum",
)


def _align_all(values: tuple[DimensionalValue | Decimal | int | str, ...]) -> tuple[DimensionalValue, ...]:
    if not values:
        raise PrimitiveDomainError("Extrema primitive requires at least one operand")
    coerced = [coerce_dimensional(v) for v in values]
    first = coerced[0]
    aligned = [first]
    for item in coerced[1:]:
        _, b = align_compatible_pair(first, item)
        aligned.append(b)
    return tuple(aligned)


def maximum(*values: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Unit-aware maximum ``max(x_1, ..., x_n)`` aligned to the first operand's unit."""
    aligned = _align_all(values)
    best = max(aligned, key=lambda v: v.value)
    return DimensionalValue(best.value, unit=aligned[0].unit)


def minimum(*values: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Unit-aware minimum ``min(x_1, ..., x_n)`` aligned to the first operand's unit."""
    aligned = _align_all(values)
    best = min(aligned, key=lambda v: v.value)
    return DimensionalValue(best.value, unit=aligned[0].unit)


@dataclass(frozen=True, slots=True)
class Maximum(PrimitiveNode):
    """Composable maximum node ``max(operands...)``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("Maximum requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        evaluated = tuple(op.evaluate(env) for op in self.operands)
        return maximum(*evaluated)  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"max({inner})"


@dataclass(frozen=True, slots=True)
class Minimum(PrimitiveNode):
    """Composable minimum node ``min(operands...)``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("Minimum requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        evaluated = tuple(op.evaluate(env) for op in self.operands)
        return minimum(*evaluated)  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"min({inner})"
