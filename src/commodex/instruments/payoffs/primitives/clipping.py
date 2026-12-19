"""Unit-aware clipping primitives: Cap ``min(x, c)``, Floor ``max(x, f)``, Clamp ``max(f, min(x, c))`` (Section 5.2)."""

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
    "Cap",
    "Floor",
    "Clamp",
    "cap",
    "floor",
    "clamp",
)


def cap(
    operand: DimensionalValue | Decimal | int | str,
    limit: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Upper cap ``min(x, c)`` with compatible unit alignment to ``operand.unit``."""
    x, c = align_compatible_pair(coerce_dimensional(operand), coerce_dimensional(limit))
    return DimensionalValue(x.value if x.value <= c.value else c.value, unit=x.unit)


def floor(
    operand: DimensionalValue | Decimal | int | str,
    limit: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Lower floor ``max(x, f)`` with compatible unit alignment to ``operand.unit``."""
    x, f = align_compatible_pair(coerce_dimensional(operand), coerce_dimensional(limit))
    return DimensionalValue(x.value if x.value >= f.value else f.value, unit=x.unit)


def clamp(
    operand: DimensionalValue | Decimal | int | str,
    lower: DimensionalValue | Decimal | int | str,
    upper: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Two-sided clamp ``max(f, min(x, c))`` with compatible unit alignment and ``lower <= upper`` check."""
    x = coerce_dimensional(operand)
    x, f = align_compatible_pair(x, coerce_dimensional(lower))
    _, c = align_compatible_pair(x, coerce_dimensional(upper))
    if f.value > c.value:
        raise PrimitiveDomainError(
            f"Clamp domain error: lower bound ({f.value} {f.unit}) exceeds upper bound ({c.value} {c.unit})"
        )
    bounded = x.value
    if bounded > c.value:
        bounded = c.value
    if bounded < f.value:
        bounded = f.value
    return DimensionalValue(bounded, unit=x.unit)


@dataclass(frozen=True, slots=True)
class Cap(PrimitiveNode):
    """Composable upper cap node ``min(operand, limit)``."""

    operand: PrimitiveNode
    limit: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))
        object.__setattr__(self, "limit", coerce_node(self.limit))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand, self.limit)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return cap(self.operand.evaluate(env), self.limit.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables() | self.limit.required_variables()

    def to_symbolic(self) -> str:
        return f"cap({self.operand.to_symbolic()}, {self.limit.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Floor(PrimitiveNode):
    """Composable lower floor node ``max(operand, limit)``."""

    operand: PrimitiveNode
    limit: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))
        object.__setattr__(self, "limit", coerce_node(self.limit))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand, self.limit)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return floor(self.operand.evaluate(env), self.limit.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables() | self.limit.required_variables()

    def to_symbolic(self) -> str:
        return f"floor({self.operand.to_symbolic()}, {self.limit.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Clamp(PrimitiveNode):
    """Composable two-sided clamp node ``max(lower, min(operand, upper))``."""

    operand: PrimitiveNode
    lower: PrimitiveNode
    upper: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))
        object.__setattr__(self, "lower", coerce_node(self.lower))
        object.__setattr__(self, "upper", coerce_node(self.upper))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand, self.lower, self.upper)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return clamp(
            self.operand.evaluate(env),  # type: ignore[arg-type]
            self.lower.evaluate(env),  # type: ignore[arg-type]
            self.upper.evaluate(env),  # type: ignore[arg-type]
        )

    def required_variables(self) -> frozenset[str]:
        return (
            self.operand.required_variables()
            | self.lower.required_variables()
            | self.upper.required_variables()
        )

    def to_symbolic(self) -> str:
        return (
            f"clamp({self.operand.to_symbolic()}, "
            f"{self.lower.to_symbolic()}, {self.upper.to_symbolic()})"
        )
