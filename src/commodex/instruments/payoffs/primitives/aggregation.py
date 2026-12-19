"""Unit-aware aggregation primitives: Summation ``sum(x_i)`` and Product ``prod(x_i)`` (Section 5.2 & 5.3)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .dimensional import align_compatible_pair, multiply_dimensional
from .types import (
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Summation",
    "Product",
    "summation",
    "product",
)


def summation(values: Iterable[DimensionalValue | Decimal | int | str]) -> DimensionalValue:
    """Unit-aware summation ``sum_i x_i`` aligned to the first operand's unit."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("summation requires at least one operand")
    acc = items[0]
    total = acc.value
    for item in items[1:]:
        _, aligned = align_compatible_pair(acc, item)
        total += aligned.value
    return DimensionalValue(total, unit=acc.unit)


def product(values: Iterable[DimensionalValue | Decimal | int | str]) -> DimensionalValue:
    """Unit-aware product ``prod_i x_i`` with full dimensional multiplication and reduction."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("product requires at least one operand")
    acc = items[0]
    for item in items[1:]:
        acc = multiply_dimensional(acc, item)
    return acc


@dataclass(frozen=True, slots=True)
class Summation(PrimitiveNode):
    """Composable summation node ``sum(operands...)``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("Summation requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return summation(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"sum({inner})"


@dataclass(frozen=True, slots=True)
class Product(PrimitiveNode):
    """Composable product node ``prod(operands...)``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("Product requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return product(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"prod({inner})"
