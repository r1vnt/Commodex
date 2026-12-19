"""Piecewise region-based payoff primitive (Section 5.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .logical import _to_bool
from .types import (
    BooleanValue,
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "PiecewiseBranch",
    "Piecewise",
    "piecewise",
)


@dataclass(frozen=True, slots=True)
class PiecewiseBranch:
    """An ordered region condition paired with its payoff expression."""

    condition: PrimitiveNode
    expression: PrimitiveNode
    label: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.condition, PrimitiveNode):
            raise TypeError("PiecewiseBranch.condition must be a PrimitiveNode")
        object.__setattr__(self, "expression", coerce_node(self.expression))


def piecewise(
    branches: Sequence[tuple[BooleanValue | bool, DimensionalValue | Decimal | int | str]],
    default: DimensionalValue | Decimal | int | str | None = None,
) -> DimensionalValue:
    """Evaluate ordered ``(condition, value)`` pairs, returning the first matching region or ``default``."""
    if not branches:
        raise PrimitiveDomainError("piecewise requires at least one branch")
    for cond, val in branches:
        if _to_bool(cond):
            return coerce_dimensional(val)
    if default is not None:
        return coerce_dimensional(default)
    raise PrimitiveDomainError("No piecewise branch matched and no default value was provided")


@dataclass(frozen=True, slots=True)
class Piecewise(PrimitiveNode):
    """Composable piecewise expression evaluating the first branch whose condition holds."""

    branches: tuple[PiecewiseBranch, ...]
    default: PrimitiveNode | None = None

    def __post_init__(self) -> None:
        br = tuple(self.branches)
        if not br:
            raise PrimitiveDomainError("Piecewise requires at least one branch")
        for item in br:
            if not isinstance(item, PiecewiseBranch):
                raise TypeError("Piecewise.branches entries must be PiecewiseBranch instances")
        object.__setattr__(self, "branches", br)
        if self.default is not None:
            object.__setattr__(self, "default", coerce_node(self.default))

    def children(self) -> tuple[PrimitiveNode, ...]:
        nodes: list[PrimitiveNode] = []
        for br in self.branches:
            nodes.append(br.condition)
            nodes.append(br.expression)
        if self.default is not None:
            nodes.append(self.default)
        return tuple(nodes)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue | BooleanValue:
        for br in self.branches:
            if _to_bool(br.condition.evaluate(env)):  # type: ignore[arg-type]
                return br.expression.evaluate(env)
        if self.default is not None:
            return self.default.evaluate(env)
        raise PrimitiveDomainError("No Piecewise branch matched and no default expression was provided")

    def required_variables(self) -> frozenset[str]:
        result: set[str] = set()
        for br in self.branches:
            result.update(br.condition.required_variables())
            result.update(br.expression.required_variables())
        if self.default is not None:
            result.update(self.default.required_variables())
        return frozenset(result)

    def to_symbolic(self) -> str:
        parts = [f"{br.condition.to_symbolic()} => {br.expression.to_symbolic()}" for br in self.branches]
        if self.default is not None:
            parts.append(f"else => {self.default.to_symbolic()}")
        return "piecewise(" + "; ".join(parts) + ")"
