"""Unit-aware arithmetic primitives: addition, subtraction, multiplication, division, negation (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .dimensional import align_compatible_pair, divide_dimensional, multiply_dimensional
from .types import (
    DimensionalValue,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Add",
    "Subtract",
    "Multiply",
    "Divide",
    "Negate",
    "add",
    "subtract",
    "multiply",
    "divide",
    "negate",
)


def add(
    left: DimensionalValue | Decimal | int | str,
    right: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Unit-aware addition ``x + y`` (rejects incompatible units)."""
    a, b = align_compatible_pair(coerce_dimensional(left), coerce_dimensional(right))
    return DimensionalValue(a.value + b.value, unit=a.unit)


def subtract(
    left: DimensionalValue | Decimal | int | str,
    right: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Unit-aware subtraction ``x - y`` (rejects incompatible units)."""
    a, b = align_compatible_pair(coerce_dimensional(left), coerce_dimensional(right))
    return DimensionalValue(a.value - b.value, unit=a.unit)


def multiply(
    left: DimensionalValue | Decimal | int | str,
    right: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Unit-aware multiplication ``x * y`` (e.g. ``USD/bbl * bbl -> USD``, ``MW * hours -> MWh``)."""
    return multiply_dimensional(coerce_dimensional(left), coerce_dimensional(right))


def divide(
    left: DimensionalValue | Decimal | int | str,
    right: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Unit-aware division ``x / y`` (e.g. ``USD/tonne / USD/tonne -> 1``)."""
    return divide_dimensional(coerce_dimensional(left), coerce_dimensional(right))


def negate(operand: DimensionalValue | Decimal | int | str) -> DimensionalValue:
    """Unit-preserving negation ``-x``."""
    v = coerce_dimensional(operand)
    return DimensionalValue(-v.value, unit=v.unit)


@dataclass(frozen=True, slots=True)
class Add(PrimitiveNode):
    """Composable addition node ``left + right``."""

    left: PrimitiveNode
    right: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_node(self.left))
        object.__setattr__(self, "right", coerce_node(self.right))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return add(self.left.evaluate(env), self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} + {self.right.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Subtract(PrimitiveNode):
    """Composable subtraction node ``left - right``."""

    left: PrimitiveNode
    right: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_node(self.left))
        object.__setattr__(self, "right", coerce_node(self.right))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return subtract(self.left.evaluate(env), self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} - {self.right.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Multiply(PrimitiveNode):
    """Composable multiplication node ``left * right``."""

    left: PrimitiveNode
    right: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_node(self.left))
        object.__setattr__(self, "right", coerce_node(self.right))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return multiply(self.left.evaluate(env), self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} * {self.right.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Divide(PrimitiveNode):
    """Composable division node ``left / right``."""

    left: PrimitiveNode
    right: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "left", coerce_node(self.left))
        object.__setattr__(self, "right", coerce_node(self.right))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.left, self.right)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return divide(self.left.evaluate(env), self.right.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.left.required_variables() | self.right.required_variables()

    def to_symbolic(self) -> str:
        return f"({self.left.to_symbolic()} / {self.right.to_symbolic()})"


@dataclass(frozen=True, slots=True)
class Negate(PrimitiveNode):
    """Composable unary negation node ``-operand``."""

    operand: PrimitiveNode

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return negate(self.operand.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"(-{self.operand.to_symbolic()})"
