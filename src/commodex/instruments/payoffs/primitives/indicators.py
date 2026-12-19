"""Indicator primitive ``1_A`` mapping boolean events to dimensionless 1 or 0 (Section 5.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .logical import _to_bool
from .types import BooleanValue, DimensionalValue, PrimitiveNode

__all__ = (
    "Indicator",
    "indicator",
)


def indicator(condition: BooleanValue | bool) -> DimensionalValue:
    """Indicator function ``1_A`` returning dimensionless ``1`` if true, else ``0``."""
    return DimensionalValue(Decimal("1") if _to_bool(condition) else Decimal("0"), unit="1")


@dataclass(frozen=True, slots=True)
class Indicator(PrimitiveNode):
    """Composable indicator node ``1_{condition}``."""

    condition: PrimitiveNode

    def __post_init__(self) -> None:
        if not isinstance(self.condition, PrimitiveNode):
            raise TypeError("Indicator.condition must be a PrimitiveNode")

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.condition,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return indicator(self.condition.evaluate(env))  # type: ignore[arg-type]

    def required_variables(self) -> frozenset[str]:
        return self.condition.required_variables()

    def to_symbolic(self) -> str:
        return f"1[{self.condition.to_symbolic()}]"
