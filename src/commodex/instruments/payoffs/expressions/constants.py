"""Constant literal expression node supporting exact unit-aware Decimals and strict Booleans (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..primitives.types import BooleanValue, DimensionalValue, _exact_decimal
from .base import ExpressionNode

__all__ = (
    "Constant",
    "constant",
)


@dataclass(frozen=True, slots=True, init=False)
class Constant(ExpressionNode):
    """Immutable numeric (unit-aware :class:`DimensionalValue`) or boolean (:class:`BooleanValue`) literal."""

    node_type: ClassVar[str] = "constant"
    value: DimensionalValue | BooleanValue

    def __init__(
        self,
        value: DimensionalValue | BooleanValue | Decimal | int | str | bool,
        unit: str = "1",
    ) -> None:
        if isinstance(value, BooleanValue):
            stored: DimensionalValue | BooleanValue = value
        elif isinstance(value, bool):
            stored = BooleanValue(value)
        elif isinstance(value, DimensionalValue):
            stored = value
        else:
            stored = DimensionalValue(_exact_decimal(value, "Constant.value"), unit=unit)
        object.__setattr__(self, "value", stored)

    @property
    def is_boolean(self) -> bool:
        return isinstance(self.value, BooleanValue)

    @property
    def is_numeric(self) -> bool:
        return isinstance(self.value, DimensionalValue)

    def children(self) -> tuple[ExpressionNode, ...]:
        return ()

    def to_symbolic(self) -> str:
        if isinstance(self.value, BooleanValue):
            return "true" if self.value.value else "false"
        num = format(self.value.value.normalize(), "f")
        return num if self.value.unit == "1" else f"{num} {self.value.unit}"

    def to_dict(self) -> dict[str, Any]:
        if isinstance(self.value, BooleanValue):
            return {"type": self.node_type, "value": self.value.value, "value_type": "boolean"}
        out: dict[str, Any] = {
            "type": self.node_type,
            "value": format(self.value.value.normalize(), "f"),
        }
        if self.value.unit != "1":
            out["unit"] = self.value.unit
        return out


def constant(
    value: DimensionalValue | BooleanValue | Decimal | int | str | bool,
    unit: str = "1",
) -> Constant:
    """Create a declarative :class:`Constant` expression node."""
    return Constant(value, unit=unit)
