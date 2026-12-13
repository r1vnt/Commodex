"""Contract-specific expiry treatment conventions.

Defines the contractual expiry anchor, cut-off time, and adjustment convention.
Actual expiry calendar dates are resolved by ``commodex.core.calendar``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time

from ...calendar.enums import BusinessDayConvention
from .enums import ExpiryRuleType, NoticeDayCountUnit

__all__ = [
    "ExpiryTreatmentConvention",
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


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class ExpiryTreatmentConvention:
    """Contractual specification of how and when a contract expires."""

    rule_type: ExpiryRuleType
    calendar_id: str | None = None
    cutoff_time: time | None = None
    timezone: str | None = None
    business_day_convention: BusinessDayConvention = BusinessDayConvention.PRECEDING
    anchor_reference: str | None = None
    offset_days: int | None = None
    offset_unit: NoticeDayCountUnit | None = None
    expiry_rule_reference: str | None = None
    fixed_expiry_date: date | None = None
    allows_early_expiry: bool = False
    notes: str = ""

    def __post_init__(self) -> None:
        rule_type = ExpiryRuleType(self.rule_type)
        bdc = BusinessDayConvention.from_wire(self.business_day_convention)
        offset_unit = (
            NoticeDayCountUnit(self.offset_unit) if self.offset_unit is not None else None
        )
        if self.offset_days is not None:
            if isinstance(self.offset_days, bool) or not isinstance(self.offset_days, int):
                raise TypeError("offset_days must be an int")
            if offset_unit is None:
                offset_unit = NoticeDayCountUnit.BUSINESS_DAYS
        if self.cutoff_time is not None:
            _exact_time(self.cutoff_time, "cutoff_time")
        if self.fixed_expiry_date is not None:
            _exact_date(self.fixed_expiry_date, "fixed_expiry_date")
        if rule_type is ExpiryRuleType.FIXED_DATE and self.fixed_expiry_date is None:
            raise ValueError("fixed_expiry_date is required when rule_type is FIXED_DATE")
        if type(self.allows_early_expiry) is not bool:
            raise TypeError("allows_early_expiry must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "rule_type", rule_type)
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        object.__setattr__(self, "timezone", _opt_text(self.timezone, "timezone"))
        object.__setattr__(self, "business_day_convention", bdc)
        object.__setattr__(
            self, "anchor_reference", _opt_text(self.anchor_reference, "anchor_reference")
        )
        object.__setattr__(self, "offset_unit", offset_unit)
        object.__setattr__(
            self,
            "expiry_rule_reference",
            _opt_text(self.expiry_rule_reference, "expiry_rule_reference"),
        )
