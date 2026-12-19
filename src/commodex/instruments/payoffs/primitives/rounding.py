"""Unit-preserving rounding primitive reusing Core Conventions :class:`RoundingMode` (Section 5.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ....core.conventions.enums import RoundingMode
from .types import (
    DimensionalValue,
    PrimitiveDomainError,
    PrimitiveNode,
    coerce_dimensional,
    coerce_node,
)

__all__ = (
    "Round",
    "round_value",
)


def _quantizer(decimals: int) -> Decimal:
    if isinstance(decimals, bool) or not isinstance(decimals, int):
        raise TypeError("decimals must be an int")
    if decimals < -12 or decimals > 28:
        raise PrimitiveDomainError(f"decimals must be between -12 and 28 (got {decimals})")
    return Decimal("1").scaleb(-decimals)


def round_value(
    operand: DimensionalValue | Decimal | int | str,
    *,
    decimals: int,
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN,
) -> DimensionalValue:
    """Round ``operand`` to ``decimals`` decimal places using Core :class:`RoundingMode`, preserving unit."""
    v = coerce_dimensional(operand)
    mode = rounding_mode if isinstance(rounding_mode, RoundingMode) else RoundingMode(rounding_mode)
    q = _quantizer(decimals)
    rounded = v.value.quantize(q, rounding=mode.decimal_rounding)
    return DimensionalValue(rounded, unit=v.unit)


@dataclass(frozen=True, slots=True)
class Round(PrimitiveNode):
    """Composable rounding node reusing Core :class:`RoundingMode`."""

    operand: PrimitiveNode
    decimals: int
    rounding_mode: RoundingMode = RoundingMode.HALF_EVEN

    def __post_init__(self) -> None:
        object.__setattr__(self, "operand", coerce_node(self.operand))
        _quantizer(self.decimals)
        mode = (
            self.rounding_mode
            if isinstance(self.rounding_mode, RoundingMode)
            else RoundingMode(self.rounding_mode)
        )
        object.__setattr__(self, "rounding_mode", mode)

    def children(self) -> tuple[PrimitiveNode, ...]:
        return (self.operand,)

    def evaluate(self, env: Mapping[str, Any] | Any = None) -> DimensionalValue:
        return round_value(
            self.operand.evaluate(env),  # type: ignore[arg-type]
            decimals=self.decimals,
            rounding_mode=self.rounding_mode,
        )

    def required_variables(self) -> frozenset[str]:
        return self.operand.required_variables()

    def to_symbolic(self) -> str:
        return f"round({self.operand.to_symbolic()}, {self.decimals}, {self.rounding_mode.value})"
