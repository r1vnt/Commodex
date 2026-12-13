"""Event anchor definitions and Core Calendar-delegated date resolution (Section 5.1).

All business-day arithmetic and date-adjustment rolls delegate strictly to
:mod:`commodex.core.calendar.business_days` (``offset_business_days`` and
``adjust_business_day``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.business_days import (
    BusinessDayCalendar,
    adjust_business_day,
    offset_business_days,
)
from ....core.calendar.enums import BusinessDayConvention
from ....core.calendar.types import CalendarDefinition, YearMonth
from ...specifications.identifiers import _text
from ..enums import LifecycleEventType
from ..types import LifecycleEvent, _opt_text

__all__ = (
    "ScheduleAnchorType",
    "OffsetUnit",
    "AnchorValues",
    "EventAnchorRule",
    "resolve_anchor_date",
)


class ScheduleAnchorType(StrEnum):
    """Supported contractual anchors for lifecycle event scheduling (Section 5.1)."""

    TRADE_DATE = "trade_date"
    LISTING_DATE = "listing_date"
    CONTRACT_MONTH = "contract_month"
    LAST_TRADING_DATE = "last_trading_date"
    EXPIRY_DATE = "expiry_date"
    FIRST_NOTICE_DATE = "first_notice_date"
    DELIVERY_START = "delivery_start"
    DELIVERY_END = "delivery_end"
    LOADING_DATE = "loading_date"
    BILL_OF_LADING_DATE = "bill_of_lading_date"
    DISCHARGE_DATE = "discharge_date"
    FINAL_FIXING = "final_fixing"
    INVOICE_DATE = "invoice_date"
    PREVIOUS_EVENT = "previous_event"
    CUSTOM_EVENT = "custom_event"


class OffsetUnit(StrEnum):
    """Counting basis for schedule offsets from an anchor date."""

    BUSINESS_DAYS = "business_days"
    CALENDAR_DAYS = "calendar_days"


@dataclass(frozen=True, slots=True, kw_only=True)
class AnchorValues:
    """Explicit external anchor dates supplied to schedule generation."""

    trade_date: date | None = None
    listing_date: date | None = None
    contract_month: YearMonth | None = None
    last_trading_date: date | None = None
    expiry_date: date | None = None
    first_notice_date: date | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    loading_date: date | None = None
    bill_of_lading_date: date | None = None
    discharge_date: date | None = None
    final_fixing: date | None = None
    invoice_date: date | None = None
    custom_anchors: Mapping[str, date] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in (
            "trade_date",
            "listing_date",
            "last_trading_date",
            "expiry_date",
            "first_notice_date",
            "delivery_start",
            "delivery_end",
            "loading_date",
            "bill_of_lading_date",
            "discharge_date",
            "final_fixing",
            "invoice_date",
        ):
            val = getattr(self, attr)
            if val is not None and type(val) is not date:
                raise TypeError(f"{attr} must be an exact civil date")
        if self.contract_month is not None and not isinstance(self.contract_month, YearMonth):
            raise TypeError("contract_month must be a YearMonth")
        if not isinstance(self.custom_anchors, Mapping):
            raise TypeError("custom_anchors must be a mapping")
        cleaned: dict[str, date] = {}
        for k, v in sorted(self.custom_anchors.items()):
            if type(v) is not date:
                raise TypeError(f"Custom anchor {k!r} must be an exact civil date")
            cleaned[_text(str(k), "custom_anchor_key")] = v
        object.__setattr__(self, "custom_anchors", MappingProxyType(cleaned))


@dataclass(frozen=True, slots=True, kw_only=True)
class EventAnchorRule:
    """Declarative rule defining one scheduled event relative to a contractual anchor."""

    rule_id: str
    event_type: LifecycleEventType
    anchor: ScheduleAnchorType
    offset: int = 0
    offset_unit: OffsetUnit = OffsetUnit.BUSINESS_DAYS
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar_id: str | None = None
    anchor_event_type: LifecycleEventType | None = None
    custom_anchor_key: str | None = None
    contract_month_end: bool = False
    optional: bool = False
    depends_on_anchor: bool = True
    sequence_number: int | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        object.__setattr__(self, "event_type", LifecycleEventType(self.event_type))
        anchor = ScheduleAnchorType(self.anchor)
        object.__setattr__(self, "anchor", anchor)
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError("offset must be an integer")
        object.__setattr__(self, "offset_unit", OffsetUnit(self.offset_unit))
        object.__setattr__(
            self,
            "business_day_convention",
            BusinessDayConvention(self.business_day_convention),
        )
        object.__setattr__(self, "calendar_id", _opt_text(self.calendar_id, "calendar_id"))
        if self.anchor_event_type is not None:
            object.__setattr__(self, "anchor_event_type", LifecycleEventType(self.anchor_event_type))
        object.__setattr__(self, "custom_anchor_key", _opt_text(self.custom_anchor_key, "custom_anchor_key"))
        if anchor is ScheduleAnchorType.PREVIOUS_EVENT and self.anchor_event_type is None:
            raise ValueError("PREVIOUS_EVENT anchor requires anchor_event_type")
        if anchor is ScheduleAnchorType.CUSTOM_EVENT and self.custom_anchor_key is None:
            raise ValueError("CUSTOM_EVENT anchor requires custom_anchor_key")
        if type(self.contract_month_end) is not bool:
            raise TypeError("contract_month_end must be a bool")
        if type(self.optional) is not bool:
            raise TypeError("optional must be a bool")
        if type(self.depends_on_anchor) is not bool:
            raise TypeError("depends_on_anchor must be a bool")
        if self.sequence_number is not None and (
            isinstance(self.sequence_number, bool) or not isinstance(self.sequence_number, int) or self.sequence_number < 0
        ):
            raise ValueError("sequence_number must be a non-negative int")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


_ANCHOR_TO_EVENT_TYPE: Mapping[ScheduleAnchorType, LifecycleEventType] = MappingProxyType(
    {
        ScheduleAnchorType.LISTING_DATE: LifecycleEventType.LISTING,
        ScheduleAnchorType.LAST_TRADING_DATE: LifecycleEventType.LAST_TRADE,
        ScheduleAnchorType.EXPIRY_DATE: LifecycleEventType.EXPIRY,
        ScheduleAnchorType.FIRST_NOTICE_DATE: LifecycleEventType.FIRST_NOTICE,
        ScheduleAnchorType.DELIVERY_START: LifecycleEventType.DELIVERY_START,
        ScheduleAnchorType.DELIVERY_END: LifecycleEventType.DELIVERY_END,
        ScheduleAnchorType.FINAL_FIXING: LifecycleEventType.LAST_FIXING,
        ScheduleAnchorType.INVOICE_DATE: LifecycleEventType.FINAL_INVOICE,
    }
)


def _extract_event_date(event: LifecycleEvent) -> date | None:
    pt = event.primary_time
    if pt is None:
        return None
    return pt if type(pt) is date else pt.value.date()


def lookup_base_anchor_date(
    rule: EventAnchorRule,
    anchor_values: AnchorValues,
    *,
    resolved_by_type: Mapping[LifecycleEventType, LifecycleEvent] | None = None,
) -> tuple[date | None, LifecycleEvent | None]:
    """Locate the unadjusted anchor date and optional predecessor event for ``rule``."""
    resolved = resolved_by_type or {}
    anchor = rule.anchor

    if anchor is ScheduleAnchorType.CONTRACT_MONTH:
        if anchor_values.contract_month is None:
            return None, None
        base = (
            anchor_values.contract_month.last_calendar_day
            if rule.contract_month_end
            else anchor_values.contract_month.start_date
        )
        return base, None

    if anchor is ScheduleAnchorType.PREVIOUS_EVENT:
        assert rule.anchor_event_type is not None
        prev_ev = resolved.get(rule.anchor_event_type)
        return (_extract_event_date(prev_ev) if prev_ev is not None else None), prev_ev

    if anchor is ScheduleAnchorType.CUSTOM_EVENT:
        assert rule.custom_anchor_key is not None
        return anchor_values.custom_anchors.get(rule.custom_anchor_key), None

    # Check explicit AnchorValues field first; otherwise fall back to already-resolved event of matching type
    explicit = getattr(anchor_values, anchor.value, None)
    matched_event_type = _ANCHOR_TO_EVENT_TYPE.get(anchor)
    prev_ev = resolved.get(matched_event_type) if matched_event_type is not None else None
    if prev_ev is not None:
        ev_date = _extract_event_date(prev_ev)
        if ev_date is not None:
            return ev_date, prev_ev
    if explicit is not None:
        return explicit, prev_ev
    return None, None


def resolve_anchor_date(
    rule: EventAnchorRule,
    anchor_values: AnchorValues,
    *,
    resolved_by_type: Mapping[LifecycleEventType, LifecycleEvent] | None = None,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
) -> tuple[date, LifecycleEvent | None]:
    """Compute the adjusted event date delegating all business-day math to Core Calendar."""
    base_date, anchor_event = lookup_base_anchor_date(
        rule,
        anchor_values,
        resolved_by_type=resolved_by_type,
    )
    if base_date is None:
        raise LookupError(
            f"Missing anchor date for rule {rule.rule_id!r} (anchor={rule.anchor.value!r})"
        )

    if rule.offset_unit is OffsetUnit.BUSINESS_DAYS:
        if rule.offset != 0:
            if calendar is None:
                raise ValueError(
                    f"Rule {rule.rule_id!r} uses a BUSINESS_DAYS offset ({rule.offset}) and requires a Core Calendar"
                )
            adjusted = offset_business_days(base_date, rule.offset, calendar)
        elif calendar is not None and rule.business_day_convention is not BusinessDayConvention.UNADJUSTED:
            adjusted = adjust_business_day(base_date, rule.business_day_convention, calendar)
        else:
            adjusted = base_date
    else:
        shifted = base_date + timedelta(days=rule.offset)
        if calendar is not None and rule.business_day_convention is not BusinessDayConvention.UNADJUSTED:
            adjusted = adjust_business_day(shifted, rule.business_day_convention, calendar)
        else:
            adjusted = shifted

    return adjusted, anchor_event
