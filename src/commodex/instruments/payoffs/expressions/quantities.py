"""Explicit unit/quantity conversion expression node backed by Core Units (Section 6.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..primitives.dimensional import validate_unit_string
from .base import ExpressionNode, coerce_expression

__all__ = ("QuantityConversion",)


@dataclass(frozen=True, slots=True)
class QuantityConversion(ExpressionNode):
    """Explicit unit conversion ``convert(operand -> target_unit)`` using Core Units."""

    node_type: ClassVar[str] = "quantity_conversion"
    operand: ExpressionNode
    target_unit: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_expression(self.operand))
        u = _text(self.target_unit, "target_unit")
        validate_unit_string(u)
        object.__setattr__(self, "target_unit", u)

    def children(self) -> tuple[ExpressionNode, ...]:
        return (self.operand,)

    def to_symbolic(self) -> str:
        return f"convert_unit({self.operand.to_symbolic()} -> {self.target_unit})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "operand": self.operand.to_dict(),
            "target_unit": self.target_unit,
        }
