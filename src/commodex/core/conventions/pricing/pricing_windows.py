"""Declarative pricing-period anchor rules (dates are calculated by Calendar).

Defines contractual relationships between pricing observation windows and
event/period anchors (trade date, delivery month, shipment month, loading date,
discharge date, bill-of-lading date, first notice date, expiry date, invoice
date, assessment publication date, or custom contractual events). Concrete
date calculation belongs to :mod:`commodex.core.calendar`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import DateRange
from .enums import PricingWindowAnchor, WindowBoundStyle, WindowOffsetUnit

__all__ = [
    "PricingWindowResolution",
    "PricingWindowRule",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool")
    return value


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class PricingWindowRule:
    """Declarative relationship between a contractual anchor and its pricing period."""

    anchor: PricingWindowAnchor | str
    bound_style: WindowBoundStyle | str = WindowBoundStyle.SYMMETRIC_AROUND_ANCHOR
    offset_before: int = 0
    offset_after: int = 0
    lag_periods: int = 0
    averaging_periods: int = 1
    offset_unit: WindowOffsetUnit | str = WindowOffsetUnit.PRICING_DAYS
    include_anchor_date: bool = True
    calendar_id: str | None = None
    custom_event_name: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        anchor = PricingWindowAnchor(self.anchor)
        object.__setattr__(self, "anchor", anchor)
        object.__setattr__(self, "bound_style", WindowBoundStyle(self.bound_style))
        _exact_int(self.offset_before, "offset_before", allow_negative=False)
        _exact_int(self.offset_after, "offset_after", allow_negative=False)
        _exact_int(self.lag_periods, "lag_periods", allow_negative=False)
        avg_p = _exact_int(self.averaging_periods, "averaging_periods", allow_negative=False)
        if avg_p == 0:
            raise ValueError("averaging_periods must be at least 1")
        object.__setattr__(self, "offset_unit", WindowOffsetUnit(self.offset_unit))
        _exact_bool(self.include_anchor_date, "include_anchor_date")
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        custom = _opt_text(self.custom_event_name, "custom_event_name")
        if anchor is PricingWindowAnchor.CUSTOM_EVENT and custom is None:
            raise ValueError("custom_event_name is required when anchor='custom_event'")
        if anchor is not PricingWindowAnchor.CUSTOM_EVENT and custom is not None:
            raise ValueError("custom_event_name is only permitted when anchor='custom_event'")
        object.__setattr__(self, "custom_event_name", custom)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class PricingWindowResolution:
    """Binding of a :class:`PricingWindowRule` to calendar-calculated observation dates."""

    rule: PricingWindowRule
    anchor_date: date
    observation_dates: Iterable[date]
    period: DateRange | None = None
    calendar_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.rule, PricingWindowRule):
            raise TypeError("rule must be a PricingWindowRule")
        _exact_date(self.anchor_date, "anchor_date")
        raw_dates = tuple(_exact_date(d, "observation_dates") for d in self.observation_dates)
        if not raw_dates:
            raise ValueError("observation_dates must contain at least one date")
        if len(set(raw_dates)) != len(raw_dates):
            raise ValueError("observation_dates cannot contain duplicates")
        object.__setattr__(self, "observation_dates", tuple(sorted(raw_dates)))
        if self.period is not None and not isinstance(self.period, DateRange):
            raise TypeError("period must be a DateRange")
        object.__setattr__(
            self,
            "calendar_id",
            _opt_text(self.calendar_id, "calendar_id") or self.rule.calendar_id,
        )
