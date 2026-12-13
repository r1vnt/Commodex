"""Swing rights specifications for flexible energy and physical supply contracts."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import (
    NoticeRule,
    OptionHolder,
    SwingPeriodUnit,
    SwingRightsRule,
)
from ....core.units.registry import parse_unit
from ..identifiers import _text

__all__ = [
    "SwingRightsSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite() or dec < 0:
        raise ValueError(f"{name} must be non-negative and finite")
    return dec


@dataclass(frozen=True, slots=True)
class SwingRightsSpecification:
    """Declarative swing contract parameters (MDQ/MinDQ, MAQ/MaxAQ, nomination limits).

    Declares the contractual bounds and exercise constraints without performing
    dynamic programming or contract optimisation.
    """

    quantity_unit: str
    period_unit: SwingPeriodUnit | str = SwingPeriodUnit.DAILY
    holder: OptionHolder | str = OptionHolder.BUYER
    min_period_quantity: Decimal = Decimal("0")
    max_period_quantity: Decimal | None = None
    nominal_period_quantity: Decimal | None = None
    min_total_quantity: Decimal | None = None
    max_total_quantity: Decimal | None = None
    max_swing_up_events: int | None = None
    max_swing_down_events: int | None = None
    ratchet_constrained: bool = False
    nomination_calendar_id: str | None = None
    notice_rule: NoticeRule | None = None
    core_rule: SwingRightsRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        unit = _text(self.quantity_unit, "quantity_unit")
        parse_unit(unit)
        object.__setattr__(self, "quantity_unit", unit)
        object.__setattr__(self, "period_unit", SwingPeriodUnit(self.period_unit))
        object.__setattr__(self, "holder", OptionHolder(self.holder))

        min_p = _exact_decimal(self.min_period_quantity, "min_period_quantity")
        max_p = _exact_decimal(self.max_period_quantity, "max_period_quantity") if self.max_period_quantity is not None else None
        nom_p = _exact_decimal(self.nominal_period_quantity, "nominal_period_quantity") if self.nominal_period_quantity is not None else None
        min_t = _exact_decimal(self.min_total_quantity, "min_total_quantity") if self.min_total_quantity is not None else None
        max_t = _exact_decimal(self.max_total_quantity, "max_total_quantity") if self.max_total_quantity is not None else None

        if max_p is not None and min_p > max_p:
            raise ValueError("min_period_quantity cannot exceed max_period_quantity")
        if nom_p is not None:
            if nom_p < min_p or (max_p is not None and nom_p > max_p):
                raise ValueError("nominal_period_quantity must lie within [min_period_quantity, max_period_quantity]")
        if min_t is not None and max_t is not None and min_t > max_t:
            raise ValueError("min_total_quantity cannot exceed max_total_quantity")

        object.__setattr__(self, "min_period_quantity", min_p)
        object.__setattr__(self, "max_period_quantity", max_p)
        object.__setattr__(self, "nominal_period_quantity", nom_p)
        object.__setattr__(self, "min_total_quantity", min_t)
        object.__setattr__(self, "max_total_quantity", max_t)

        for count_attr in ("max_swing_up_events", "max_swing_down_events"):
            val = getattr(self, count_attr)
            if val is not None:
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    raise ValueError(f"{count_attr} must be a non-negative integer")
        if type(self.ratchet_constrained) is not bool:
            raise TypeError("ratchet_constrained must be bool")
        object.__setattr__(self, "nomination_calendar_id", _opt_text(self.nomination_calendar_id, "nomination_calendar_id"))
        if self.notice_rule is not None and not isinstance(self.notice_rule, NoticeRule):
            raise TypeError("notice_rule must be a NoticeRule")
        if self.core_rule is not None and not isinstance(self.core_rule, SwingRightsRule):
            raise TypeError("core_rule must be a SwingRightsRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
