"""Quantity optionality, MAQ/MDQ bounds, and carry-forward rights specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import (
    NoticeRule,
    OptionHolder,
    QuantityOptionalityRule,
)
from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import CarryForwardDirection

__all__ = [
    "CarryForwardRightsSpecification",
    "QuantityOptionalitySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    if dec < 0 or (not allow_zero and dec == 0):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'strictly positive'}")
    return dec


@dataclass(frozen=True, slots=True)
class CarryForwardRightsSpecification:
    """Declarative carry-forward / carry-back quantity adjustment rights."""

    direction: CarryForwardDirection | str = CarryForwardDirection.FORWARD
    max_carry_percentage: Decimal | None = None
    max_carry_quantity: Decimal | None = None
    quantity_unit: str | None = None
    carry_window_periods: int = 1
    holder: OptionHolder | str = OptionHolder.BUYER
    expires_at_contract_end: bool = True
    convention_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "direction", CarryForwardDirection(self.direction))
        if self.max_carry_percentage is not None:
            pct = _exact_decimal(self.max_carry_percentage, "max_carry_percentage", allow_zero=False)
            if pct > 1:
                raise ValueError("max_carry_percentage must be in (0, 1]")
            object.__setattr__(self, "max_carry_percentage", pct)
        if self.max_carry_quantity is not None:
            object.__setattr__(
                self,
                "max_carry_quantity",
                _exact_decimal(self.max_carry_quantity, "max_carry_quantity", allow_zero=False),
            )
        unit = _opt_text(self.quantity_unit, "quantity_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quantity_unit", unit)
        if isinstance(self.carry_window_periods, bool) or not isinstance(self.carry_window_periods, int) or self.carry_window_periods < 1:
            raise ValueError("carry_window_periods must be a positive integer")
        object.__setattr__(self, "holder", OptionHolder(self.holder))
        if type(self.expires_at_contract_end) is not bool:
            raise TypeError("expires_at_contract_end must be bool")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))


@dataclass(frozen=True, slots=True)
class QuantityOptionalitySpecification:
    """Declarative quantity optionality (MAQ, MaxAQ, MDQ, MinDQ, tolerances, carry-forward)."""

    quantity_unit: str
    holder: OptionHolder | str = OptionHolder.BUYER
    annual_contract_quantity: Decimal | None = None
    min_annual_quantity: Decimal | None = None
    max_annual_quantity: Decimal | None = None
    daily_contract_quantity: Decimal | None = None
    min_daily_quantity: Decimal | None = None
    max_daily_quantity: Decimal | None = None
    carry_forward: CarryForwardRightsSpecification | None = None
    core_rule: QuantityOptionalityRule | None = None
    notice_rule: NoticeRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        unit = _text(self.quantity_unit, "quantity_unit")
        parse_unit(unit)
        object.__setattr__(self, "quantity_unit", unit)
        object.__setattr__(self, "holder", OptionHolder(self.holder))

        for attr in (
            "annual_contract_quantity",
            "min_annual_quantity",
            "max_annual_quantity",
            "daily_contract_quantity",
            "min_daily_quantity",
            "max_daily_quantity",
        ):
            val = getattr(self, attr)
            if val is not None:
                object.__setattr__(self, attr, _exact_decimal(val, attr))

        if (
            self.min_annual_quantity is not None
            and self.max_annual_quantity is not None
            and self.min_annual_quantity > self.max_annual_quantity
        ):
            raise ValueError("min_annual_quantity cannot exceed max_annual_quantity")
        if (
            self.min_daily_quantity is not None
            and self.max_daily_quantity is not None
            and self.min_daily_quantity > self.max_daily_quantity
        ):
            raise ValueError("min_daily_quantity cannot exceed max_daily_quantity")
        if self.carry_forward is not None and not isinstance(self.carry_forward, CarryForwardRightsSpecification):
            raise TypeError("carry_forward must be a CarryForwardRightsSpecification")
        if self.core_rule is not None and not isinstance(self.core_rule, QuantityOptionalityRule):
            raise TypeError("core_rule must be a QuantityOptionalityRule")
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
