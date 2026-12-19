"""Unit-aware cumulative sequence primitives: running sum, product, max, and min (Section 5.1 & 5.2)."""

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
    "CumulativeSum",
    "CumulativeProduct",
    "CumulativeMax",
    "CumulativeMin",
    "cumulative_sum",
    "cumulative_product",
    "cumulative_max",
    "cumulative_min",
)


def cumulative_sum(values: Iterable[DimensionalValue | Decimal | int | str]) -> tuple[DimensionalValue, ...]:
    """Running unit-aware cumulative sum aligned to the first element's unit."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("cumulative_sum requires at least one operand")
    first = items[0]
    running = first.value
    out = [first]
    for item in items[1:]:
        _, aligned = align_compatible_pair(first, item)
        running += aligned.value
        out.append(DimensionalValue(running, unit=first.unit))
    return tuple(out)


def cumulative_product(values: Iterable[DimensionalValue | Decimal | int | str]) -> tuple[DimensionalValue, ...]:
    """Running unit-aware cumulative product preserving dimensional reduction at each step."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("cumulative_product requires at least one operand")
    acc = items[0]
    out = [acc]
    for item in items[1:]:
        acc = multiply_dimensional(acc, item)
        out.append(acc)
    return tuple(out)


def cumulative_max(values: Iterable[DimensionalValue | Decimal | int | str]) -> tuple[DimensionalValue, ...]:
    """Running unit-aware cumulative maximum aligned to the first element's unit."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("cumulative_max requires at least one operand")
    first = items[0]
    best = first.value
    out = [first]
    for item in items[1:]:
        _, aligned = align_compatible_pair(first, item)
        if aligned.value > best:
            best = aligned.value
        out.append(DimensionalValue(best, unit=first.unit))
    return tuple(out)


def cumulative_min(values: Iterable[DimensionalValue | Decimal | int | str]) -> tuple[DimensionalValue, ...]:
    """Running unit-aware cumulative minimum aligned to the first element's unit."""
    items = [coerce_dimensional(v) for v in values]
    if not items:
        raise PrimitiveDomainError("cumulative_min requires at least one operand")
    first = items[0]
    best = first.value
    out = [first]
    for item in items[1:]:
        _, aligned = align_compatible_pair(first, item)
        if aligned.value < best:
            best = aligned.value
        out.append(DimensionalValue(best, unit=first.unit))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class CumulativeSum(PrimitiveNode):
    """Composable cumulative sum node returning ``tuple[DimensionalValue, ...]``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("CumulativeSum requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> tuple[DimensionalValue, ...]:  # type: ignore[override]
        return cumulative_sum(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"cumsum({inner})"


@dataclass(frozen=True, slots=True)
class CumulativeProduct(PrimitiveNode):
    """Composable cumulative product node returning ``tuple[DimensionalValue, ...]``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("CumulativeProduct requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> tuple[DimensionalValue, ...]:  # type: ignore[override]
        return cumulative_product(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"cumprod({inner})"


@dataclass(frozen=True, slots=True)
class CumulativeMax(PrimitiveNode):
    """Composable cumulative maximum node returning ``tuple[DimensionalValue, ...]``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("CumulativeMax requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> tuple[DimensionalValue, ...]:  # type: ignore[override]
        return cumulative_max(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"cummax({inner})"


@dataclass(frozen=True, slots=True)
class CumulativeMin(PrimitiveNode):
    """Composable cumulative minimum node returning ``tuple[DimensionalValue, ...]``."""

    operands: tuple[PrimitiveNode, ...]

    def __post_init__(self) -> None:
        nodes = tuple(coerce_node(op) for op in self.operands)
        if not nodes:
            raise PrimitiveDomainError("CumulativeMin requires at least one operand")
        object.__setattr__(self, "operands", nodes)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return self.operands

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> tuple[DimensionalValue, ...]:  # type: ignore[override]
        return cumulative_min(op.evaluate(env) for op in self.operands)  # type: ignore[misc]

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for op in self.operands:
            result.update(op.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        inner = ", ".join(op.to_symbolic() for op in self.operands)
        return f"cummin({inner})"
