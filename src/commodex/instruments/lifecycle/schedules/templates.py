"""Synthetic schedule templates illustrating reusable specification-driven lifecycle patterns.

All templates are illustrative synthetic configurations — never official
commercial exchange calendars. Users supply their own rules and calendars for
production instruments.
"""

from __future__ import annotations

from dataclasses import dataclass

from ....core.calendar.enums import BusinessDayConvention
from ...specifications.identifiers import _text
from ..enums import LifecycleEventType, LifecycleWindowType
from .anchors import EventAnchorRule, OffsetUnit, ScheduleAnchorType
from .conditional import ConditionalBranch
from .deadlines import DeadlineRule
from .windows import WindowRule

__all__ = (
    "ScheduleTemplate",
    "synthetic_physical_future_template",
    "synthetic_cash_future_template",
    "synthetic_commodity_swap_template",
    "synthetic_option_template",
    "synthetic_physical_cargo_template",
)


@dataclass(frozen=True, slots=True)
class ScheduleTemplate:
    """Reusable composition of anchor rules, windows, deadlines, and conditional branches."""

    template_id: str
    rules: tuple[EventAnchorRule, ...]
    window_rules: tuple[WindowRule, ...] = ()
    deadline_rules: tuple[DeadlineRule, ...] = ()
    conditional_branches: tuple[ConditionalBranch, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "template_id", _text(self.template_id, "template_id"))
        object.__setattr__(self, "rules", tuple(self.rules))
        object.__setattr__(self, "window_rules", tuple(self.window_rules))
        object.__setattr__(self, "deadline_rules", tuple(self.deadline_rules))
        object.__setattr__(self, "conditional_branches", tuple(self.conditional_branches))


def synthetic_physical_future_template(
    *,
    trading_calendar_id: str,
    settlement_calendar_id: str | None = None,
) -> ScheduleTemplate:
    """Illustrative synthetic physically delivered futures template (Section 5.3 pattern)."""
    settle_cal = settlement_calendar_id or trading_calendar_id
    return ScheduleTemplate(
        template_id="SYNTHETIC.PHYSICAL_FUTURE",
        description="Illustrative synthetic physical future schedule template",
        rules=(
            EventAnchorRule(
                rule_id="R.FIRST_TRADE",
                event_type=LifecycleEventType.FIRST_TRADE,
                anchor=ScheduleAnchorType.LISTING_DATE,
                offset=0,
                calendar_id=trading_calendar_id,
                optional=True,
            ),
            EventAnchorRule(
                rule_id="R.LAST_TRADE",
                event_type=LifecycleEventType.LAST_TRADE,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                offset=-2,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.EXPIRY",
                event_type=LifecycleEventType.EXPIRY,
                anchor=ScheduleAnchorType.LAST_TRADING_DATE,
                offset=0,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.FIRST_NOTICE",
                event_type=LifecycleEventType.FIRST_NOTICE,
                anchor=ScheduleAnchorType.LAST_TRADING_DATE,
                offset=-3,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.DELIVERY_START",
                event_type=LifecycleEventType.DELIVERY_START,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                offset=0,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
                business_day_convention=BusinessDayConvention.UNADJUSTED,
            ),
            EventAnchorRule(
                rule_id="R.DELIVERY_END",
                event_type=LifecycleEventType.DELIVERY_END,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                contract_month_end=True,
                offset=0,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
                business_day_convention=BusinessDayConvention.UNADJUSTED,
            ),
            EventAnchorRule(
                rule_id="R.FINAL_INVOICE",
                event_type=LifecycleEventType.FINAL_INVOICE,
                anchor=ScheduleAnchorType.DELIVERY_END,
                offset=2,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
            EventAnchorRule(
                rule_id="R.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=ScheduleAnchorType.INVOICE_DATE,
                offset=5,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
        ),
        window_rules=(
            WindowRule(
                window_id="WIN.DELIVERY",
                window_type=LifecycleWindowType.DELIVERY,
                start_event_type=LifecycleEventType.DELIVERY_START,
                end_event_type=LifecycleEventType.DELIVERY_END,
            ),
        ),
    )


def synthetic_cash_future_template(*, trading_calendar_id: str, settlement_calendar_id: str | None = None) -> ScheduleTemplate:
    """Illustrative synthetic cash-settled futures template (omits physical notice & delivery)."""
    settle_cal = settlement_calendar_id or trading_calendar_id
    return ScheduleTemplate(
        template_id="SYNTHETIC.CASH_FUTURE",
        description="Illustrative synthetic cash-settled future template",
        rules=(
            EventAnchorRule(
                rule_id="R.LAST_TRADE",
                event_type=LifecycleEventType.LAST_TRADE,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                offset=-1,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.EXPIRY",
                event_type=LifecycleEventType.EXPIRY,
                anchor=ScheduleAnchorType.LAST_TRADING_DATE,
                offset=0,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.FINAL_SETTLEMENT",
                event_type=LifecycleEventType.FINAL_SETTLEMENT,
                anchor=ScheduleAnchorType.LAST_TRADING_DATE,
                offset=1,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
            EventAnchorRule(
                rule_id="R.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=ScheduleAnchorType.PREVIOUS_EVENT,
                anchor_event_type=LifecycleEventType.FINAL_SETTLEMENT,
                offset=1,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
        ),
    )


def synthetic_commodity_swap_template(*, fixing_calendar_id: str, settlement_calendar_id: str | None = None) -> ScheduleTemplate:
    """Illustrative synthetic average-price commodity swap schedule template."""
    settle_cal = settlement_calendar_id or fixing_calendar_id
    return ScheduleTemplate(
        template_id="SYNTHETIC.COMMODITY_SWAP",
        description="Illustrative synthetic commodity swap schedule template",
        rules=(
            EventAnchorRule(
                rule_id="R.FIRST_FIXING",
                event_type=LifecycleEventType.FIRST_FIXING,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                offset=0,
                calendar_id=fixing_calendar_id,
                business_day_convention=BusinessDayConvention.FOLLOWING,
            ),
            EventAnchorRule(
                rule_id="R.LAST_FIXING",
                event_type=LifecycleEventType.LAST_FIXING,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                contract_month_end=True,
                offset=0,
                calendar_id=fixing_calendar_id,
                business_day_convention=BusinessDayConvention.PRECEDING,
            ),
            EventAnchorRule(
                rule_id="R.FINAL_SETTLEMENT",
                event_type=LifecycleEventType.FINAL_SETTLEMENT,
                anchor=ScheduleAnchorType.FINAL_FIXING,
                offset=2,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
            EventAnchorRule(
                rule_id="R.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=ScheduleAnchorType.PREVIOUS_EVENT,
                anchor_event_type=LifecycleEventType.FINAL_SETTLEMENT,
                offset=3,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
            ),
        ),
        window_rules=(
            WindowRule(
                window_id="WIN.FIXING",
                window_type=LifecycleWindowType.FIXING,
                start_event_type=LifecycleEventType.FIRST_FIXING,
                end_event_type=LifecycleEventType.LAST_FIXING,
                calendar_id=fixing_calendar_id,
            ),
        ),
    )


def synthetic_option_template(*, trading_calendar_id: str, settlement_calendar_id: str | None = None) -> ScheduleTemplate:
    """Illustrative synthetic option schedule template with premium, expiry, exercise, and conditional assignment."""
    settle_cal = settlement_calendar_id or trading_calendar_id
    return ScheduleTemplate(
        template_id="SYNTHETIC.OPTION",
        description="Illustrative synthetic commodity option schedule template",
        rules=(
            EventAnchorRule(
                rule_id="R.PREMIUM",
                event_type=LifecycleEventType.PREMIUM_PAYMENT,
                anchor=ScheduleAnchorType.TRADE_DATE,
                offset=2,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settle_cal,
                optional=True,
            ),
            EventAnchorRule(
                rule_id="R.EXPIRY",
                event_type=LifecycleEventType.EXPIRY,
                anchor=ScheduleAnchorType.CONTRACT_MONTH,
                offset=-3,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=trading_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.EXERCISE_DEADLINE",
                event_type=LifecycleEventType.EXERCISE_DEADLINE,
                anchor=ScheduleAnchorType.EXPIRY_DATE,
                offset=0,
                calendar_id=trading_calendar_id,
            ),
        ),
        conditional_branches=(
            ConditionalBranch(
                branch_id="BR.EXERCISED_FUTURES",
                condition_key="exercised_into_futures",
                expected_value=True,
                rules=(
                    EventAnchorRule(
                        rule_id="R.ASSIGNMENT",
                        event_type=LifecycleEventType.ASSIGNMENT,
                        anchor=ScheduleAnchorType.EXPIRY_DATE,
                        offset=1,
                        offset_unit=OffsetUnit.BUSINESS_DAYS,
                        calendar_id=trading_calendar_id,
                    ),
                    EventAnchorRule(
                        rule_id="R.POSITION_CREATION",
                        event_type=LifecycleEventType.POSITION_CREATION,
                        anchor=ScheduleAnchorType.PREVIOUS_EVENT,
                        anchor_event_type=LifecycleEventType.ASSIGNMENT,
                        offset=0,
                        calendar_id=trading_calendar_id,
                    ),
                ),
            ),
        ),
    )


def synthetic_physical_cargo_template(*, settlement_calendar_id: str) -> ScheduleTemplate:
    """Illustrative synthetic physical cargo template anchored to loading, B/L, and discharge dates."""
    return ScheduleTemplate(
        template_id="SYNTHETIC.PHYSICAL_CARGO",
        description="Illustrative synthetic physical cargo template (loading, B/L, discharge, provisional & final invoice)",
        rules=(
            EventAnchorRule(
                rule_id="R.PRICING_START",
                event_type=LifecycleEventType.PRICING_START,
                anchor=ScheduleAnchorType.LOADING_DATE,
                offset=-2,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settlement_calendar_id,
                optional=True,
            ),
            EventAnchorRule(
                rule_id="R.PROVISIONAL_INVOICE",
                event_type=LifecycleEventType.PROVISIONAL_INVOICE,
                anchor=ScheduleAnchorType.BILL_OF_LADING_DATE,
                offset=5,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
                calendar_id=settlement_calendar_id,
            ),
            EventAnchorRule(
                rule_id="R.QUALITY_RECON",
                event_type=LifecycleEventType.QUALITY_RECONCILIATION,
                anchor=ScheduleAnchorType.DISCHARGE_DATE,
                offset=5,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=settlement_calendar_id,
                optional=True,
            ),
            EventAnchorRule(
                rule_id="R.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=ScheduleAnchorType.BILL_OF_LADING_DATE,
                offset=30,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
                calendar_id=settlement_calendar_id,
            ),
        ),
    )
