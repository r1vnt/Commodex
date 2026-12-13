"""Unified directional and sign conventions across trade, position, cash, and physical legs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .enums import (
    CashFlowDirection,
    PhysicalDirection,
    PositionDirection,
    TradeDirection,
)

__all__ = [
    "CANONICAL_DIRECTION_CONVENTION",
    "DirectionConvention",
    "consideration_cash_flow_from_trade",
    "invert_trade_direction",
    "physical_from_trade",
    "position_from_trade",
]


def _require_sign(value: object, name: str) -> Literal[1, -1]:
    if isinstance(value, bool) or value not in (1, -1):
        raise ValueError(f"{name} must be +1 or -1")
    return 1 if value == 1 else -1


@dataclass(frozen=True, slots=True)
class DirectionConvention:
    """Explicit sign mapping across trade, position, cash-flow, and physical directions.

    Canonical Commodex defaults:
      * ``BUY`` -> ``+1``, ``SELL`` -> ``-1``
      * ``LONG`` -> ``+1``, ``SHORT`` -> ``-1``, ``FLAT`` -> ``0``
      * ``RECEIVE`` -> ``+1``, ``PAY`` -> ``-1``
      * ``TAKE_DELIVERY`` -> ``+1``, ``DELIVER`` -> ``-1``
    """

    buy_sign: Literal[1, -1] = 1
    long_sign: Literal[1, -1] = 1
    receive_cash_sign: Literal[1, -1] = 1
    take_delivery_sign: Literal[1, -1] = 1
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "buy_sign", _require_sign(self.buy_sign, "buy_sign"))
        object.__setattr__(self, "long_sign", _require_sign(self.long_sign, "long_sign"))
        object.__setattr__(
            self, "receive_cash_sign", _require_sign(self.receive_cash_sign, "receive_cash_sign")
        )
        object.__setattr__(
            self, "take_delivery_sign", _require_sign(self.take_delivery_sign, "take_delivery_sign")
        )
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    def sign_for_trade(self, direction: TradeDirection | str) -> Literal[1, -1]:
        d = TradeDirection(direction)
        return self.buy_sign if d is TradeDirection.BUY else (-1 if self.buy_sign == 1 else 1)

    def sign_for_position(self, direction: PositionDirection | str) -> Literal[1, -1, 0]:
        d = PositionDirection(direction)
        if d is PositionDirection.FLAT:
            return 0
        return self.long_sign if d is PositionDirection.LONG else (-1 if self.long_sign == 1 else 1)

    def sign_for_cash_flow(self, direction: CashFlowDirection | str) -> Literal[1, -1]:
        d = CashFlowDirection(direction)
        return (
            self.receive_cash_sign
            if d is CashFlowDirection.RECEIVE
            else (-1 if self.receive_cash_sign == 1 else 1)
        )

    def sign_for_physical(self, direction: PhysicalDirection | str) -> Literal[1, -1]:
        d = PhysicalDirection(direction)
        return (
            self.take_delivery_sign
            if d is PhysicalDirection.TAKE_DELIVERY
            else (-1 if self.take_delivery_sign == 1 else 1)
        )

    def trade_direction_from_sign(self, sign: int) -> TradeDirection:
        s = _require_sign(sign, "sign")
        return TradeDirection.BUY if s == self.buy_sign else TradeDirection.SELL

    def position_direction_from_sign(self, sign: int) -> PositionDirection:
        if isinstance(sign, bool) or sign not in (-1, 0, 1):
            raise ValueError("sign must be -1, 0, or +1")
        if sign == 0:
            return PositionDirection.FLAT
        return PositionDirection.LONG if sign == self.long_sign else PositionDirection.SHORT

    def cash_flow_direction_from_sign(self, sign: int) -> CashFlowDirection:
        s = _require_sign(sign, "sign")
        return (
            CashFlowDirection.RECEIVE if s == self.receive_cash_sign else CashFlowDirection.PAY
        )

    def physical_direction_from_sign(self, sign: int) -> PhysicalDirection:
        s = _require_sign(sign, "sign")
        return (
            PhysicalDirection.TAKE_DELIVERY
            if s == self.take_delivery_sign
            else PhysicalDirection.DELIVER
        )


CANONICAL_DIRECTION_CONVENTION = DirectionConvention()


def position_from_trade(direction: TradeDirection | str) -> PositionDirection:
    """Map a trade execution side to the position exposure direction it adds."""
    return (
        PositionDirection.LONG
        if TradeDirection(direction) is TradeDirection.BUY
        else PositionDirection.SHORT
    )


def physical_from_trade(direction: TradeDirection | str) -> PhysicalDirection:
    """Map a physical commodity trade side to its physical delivery direction."""
    return (
        PhysicalDirection.TAKE_DELIVERY
        if TradeDirection(direction) is TradeDirection.BUY
        else PhysicalDirection.DELIVER
    )


def consideration_cash_flow_from_trade(direction: TradeDirection | str) -> CashFlowDirection:
    """Map a purchase/sale trade side to the principal consideration cash-flow direction."""
    return (
        CashFlowDirection.PAY
        if TradeDirection(direction) is TradeDirection.BUY
        else CashFlowDirection.RECEIVE
    )


def invert_trade_direction(direction: TradeDirection | str) -> TradeDirection:
    """Return the opposite trade execution direction."""
    return (
        TradeDirection.SELL
        if TradeDirection(direction) is TradeDirection.BUY
        else TradeDirection.BUY
    )
