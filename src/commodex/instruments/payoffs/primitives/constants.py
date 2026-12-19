"""Constant unit-aware primitive nodes (Section 5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .types import DimensionalValue, PrimitiveNode, _exact_decimal

__all__ = (
    "Constant",
    "ZERO",
    "ONE",
    "constant",
)


@dataclass(frozen=True, slots=True)
class Constant(PrimitiveNode):
    """Immutable constant primitive carrying an exact Decimal and Core Units unit."""

    value: DimensionalValue

    def __post_init__(self) -> None:
        if not isinstance(self.value, DimensionalValue):
            object.__setattr__(self, "value", DimensionalValue(_exact_decimal(self.value, "value"), unit="1"))

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return self.value

    def required_variables(self) -> frozenset[str]:
        return frozenset()

    def to_symbolic(self) -> str:
        num = format(self.value.value.normalize(), "f")
        return num if self.value.unit == "1" else f"{num}[{self.value.unit}]"


ZERO: Constant = Constant(DimensionalValue(Decimal("0"), unit="1"))
ONE: Constant = Constant(DimensionalValue(Decimal("1"), unit="1"))


def constant(value: DimensionalValue | Decimal | int | str, unit: str = "1") -> Constant:
    """Create a unit-aware :class:`Constant` primitive."""
    if isinstance(value, DimensionalValue):
        return Constant(value)
    return Constant(DimensionalValue(_exact_decimal(value, "value"), unit=unit))
