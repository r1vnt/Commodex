"""Signed vs unsigned-with-direction quantity sign conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .direction import CANONICAL_DIRECTION_CONVENTION, DirectionConvention
from .enums import (
    CashFlowDirection,
    PhysicalDirection,
    PositionDirection,
    QuantitySignMode,
    TradeDirection,
)

__all__ = [
    "QuantitySignConvention",
]

DirectionInput = TradeDirection | PositionDirection | PhysicalDirection | CashFlowDirection


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class QuantitySignConvention:
    """Governs whether trade quantities are signed or unsigned with an explicit direction.

    Enforces unambiguous sign handling when combining physical positions, financial
    hedges, and multi-leg commodity spreads so double-negation errors cannot occur.
    """

    mode: QuantitySignMode = QuantitySignMode.UNSIGNED_WITH_DIRECTION
    allow_zero_quantity: bool = False
    reject_sign_direction_mismatch: bool = True
    direction_convention: DirectionConvention = CANONICAL_DIRECTION_CONVENTION
    notes: str = ""

    def __post_init__(self) -> None:
        if type(self.allow_zero_quantity) is not bool:
            raise TypeError("allow_zero_quantity must be bool")
        if type(self.reject_sign_direction_mismatch) is not bool:
            raise TypeError("reject_sign_direction_mismatch must be bool")
        if not isinstance(self.direction_convention, DirectionConvention):
            raise TypeError("direction_convention must be a DirectionConvention")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")
        object.__setattr__(self, "mode", QuantitySignMode(self.mode))

    def _direction_sign(self, direction: DirectionInput) -> int:
        dc = self.direction_convention
        if isinstance(direction, TradeDirection):
            return dc.sign_for_trade(direction)
        if isinstance(direction, PositionDirection):
            return dc.sign_for_position(direction)
        if isinstance(direction, PhysicalDirection):
            return dc.sign_for_physical(direction)
        if isinstance(direction, CashFlowDirection):
            return dc.sign_for_cash_flow(direction)
        raise TypeError(
            "direction must be TradeDirection, PositionDirection, PhysicalDirection, or CashFlowDirection"
        )

    def to_signed_quantity(
        self,
        quantity: Decimal | int | str,
        direction: DirectionInput | None = None,
    ) -> Decimal:
        """Normalise an input quantity to a canonical signed ``Decimal`` quantity."""
        qty = _decimal(quantity, "quantity")
        if qty == 0:
            if not self.allow_zero_quantity:
                raise ValueError("quantity cannot be zero unless allow_zero_quantity is True")
            return Decimal("0")

        if self.mode is QuantitySignMode.UNSIGNED_WITH_DIRECTION:
            if qty < 0:
                raise ValueError(
                    "quantity must be non-negative when mode is UNSIGNED_WITH_DIRECTION"
                )
            if direction is None:
                raise ValueError(
                    "explicit direction is required when mode is UNSIGNED_WITH_DIRECTION"
                )
            sign = self._direction_sign(direction)
            if sign == 0:
                raise ValueError("non-zero quantity cannot carry FLAT direction")
            return qty * Decimal(sign)

        # SIGNED mode
        if direction is not None and self.reject_sign_direction_mismatch:
            expected_sign = self._direction_sign(direction)
            actual_sign = 1 if qty > 0 else -1
            if expected_sign != actual_sign:
                raise ValueError(
                    f"signed quantity ({qty}) conflicts with direction {direction.value!r}"
                )
        return qty

    def to_unsigned_and_position(
        self, signed_quantity: Decimal | int | str
    ) -> tuple[Decimal, PositionDirection]:
        """Decompose a signed quantity into ``(abs_quantity, PositionDirection)``."""
        qty = _decimal(signed_quantity, "signed_quantity")
        if qty == 0:
            if not self.allow_zero_quantity:
                raise ValueError("signed_quantity cannot be zero unless allow_zero_quantity is True")
            return (Decimal("0"), PositionDirection.FLAT)
        sign = 1 if qty > 0 else -1
        return (abs(qty), self.direction_convention.position_direction_from_sign(sign))
