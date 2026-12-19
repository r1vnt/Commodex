"""Unit-aware conditional primitive ``if condition then if_true else if_false`` (Section 5.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .logical import _to_bool
from .types import (
    BooleanValue,
    DimensionalValue,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Conditional",
    "conditional",
)


def conditional(
    condition: BooleanValue | bool,
    if_true: DimensionalValue | Decimal | int | str,
    if_false: DimensionalValue | Decimal | int | str,
) -> DimensionalValue:
    """Return ``if_true`` when ``condition`` is true, otherwise ``if_false`` (preserving unit)."""
    return coerce_dimensional(if_true) if _to_bool(condition) else coerce_dimensional(if_false)


@dataclass(frozen=True, slots=True)
class Conditional(PrimitiveNode):
    """Composable conditional branch node (evaluates only the active branch)."""

    condition: PrimitiveNode
    if_true: PrimitiveNode
    if_false: PrimitiveNode

    def __post_init__(self) -> None:
        if not isinstance(self.condition, PrimitiveNode):
            raise TypeError("Conditional.condition must be a PrimitiveNode")
        object.__setattr__(self, "if_true", coerce_node(self.if_true))
        object.__setattr__(self, "if_false", coerce_node(self.if_false))

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.condition, self.if_true, self.if_false)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue | BooleanValue:
        if _to_bool(self.condition.evaluate(env)):  # type: ignore[arg-type]
            return self.if_true.evaluate(env)
        return self.if_false.evaluate(env)

    def required_variables(self) -> frozenset[str]:
        return (
            self.condition.required_variables()
            | self.if_true.required_variables()
            | self.if_false.required_variables()
        )

    def to_symbolic(self) -> str:
        return (
            f"if({self.condition.to_symbolic()} ? "
            f"{self.if_true.to_symbolic()} : {self.if_false.to_symbolic()})"
        )
