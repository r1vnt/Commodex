"""Payment-date determination, business-day adjustment, and unresolved-trigger preservation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ....core.calendar import business_days as bd
from ....core.calendar.enums import BusinessDayConvention
from .base import PaymentConventionKind, PaymentTrigger, ScheduleDateBundle, TriggerEventDates
from .payment_lags import PaymentLag, apply_payment_lag

__all__ = (
    "PaymentDateRule",
    "ResolvedPaymentDate",
    "adjust_payment_date",
    "determine_payment_date",
    "build_date_bundle",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentDateRule:
    """Declarative rule binding a :class:`PaymentTrigger`, :class:`PaymentConventionKind`, and :class:`PaymentLag`."""

    trigger: PaymentTrigger
    convention: PaymentConventionKind = PaymentConventionKind.IN_ARREARS
    lag: PaymentLag = field(default_factory=PaymentLag.same_day)
    business_day_convention: BusinessDayConvention | None = None

    def __post_init__(self) -> None:
        trig = self.trigger if isinstance(self.trigger, PaymentTrigger) else PaymentTrigger(str(self.trigger))
        conv = (
            self.convention
            if isinstance(self.convention, PaymentConventionKind)
            else PaymentConventionKind(str(self.convention))
        )
        if not isinstance(self.lag, PaymentLag):
            raise TypeError(f"lag must be a PaymentLag (got {type(self.lag).__name__})")
        object.__setattr__(self, "trigger", trig)
        object.__setattr__(self, "convention", conv)
        if self.business_day_convention is not None:
            bdc = (
                self.business_day_convention
                if isinstance(self.business_day_convention, BusinessDayConvention)
                else BusinessDayConvention.from_wire(str(self.business_day_convention))
            )
            object.__setattr__(self, "business_day_convention", bdc)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedPaymentDate:
    """Outcome of resolving a :class:`PaymentDateRule`; preserves unresolved dates when triggers are absent."""

    trigger: PaymentTrigger
    convention: PaymentConventionKind
    trigger_date: date | None
    unadjusted_date: date | None
    adjusted_date: date | None
    is_resolved: bool
    unresolved_reason: str | None = None


def adjust_payment_date(
    unadjusted_date: date,
    *,
    convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING,
    calendar: bd.BusinessDayCalendar | None = None,
) -> date:
    """Adjust an unadjusted payment date using ``commodex.core.calendar.business_days.adjust_business_day``."""
    if type(unadjusted_date) is not date:
        raise TypeError(f"unadjusted_date must be a datetime.date (got {type(unadjusted_date).__name__})")
    bdc = (
        convention
        if isinstance(convention, BusinessDayConvention)
        else BusinessDayConvention.from_wire(str(convention))
    )
    return bd.adjust_business_day(unadjusted_date, bdc, calendar=calendar)


def determine_payment_date(
    rule: PaymentDateRule,
    *,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None],
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
) -> ResolvedPaymentDate:
    """Determine and adjust a payment date from ``rule`` and observed ``trigger_dates``.

    An unresolved triggering event produces ``is_resolved=False`` and ``adjusted_date=None``
    rather than an invented estimate.
    """
    if not isinstance(rule, PaymentDateRule):
        raise TypeError(f"rule must be a PaymentDateRule (got {type(rule).__name__})")
    events = trigger_dates if isinstance(trigger_dates, TriggerEventDates) else TriggerEventDates(trigger_dates)
    anchor = events.date_for(rule.trigger)
    if anchor is None:
        return ResolvedPaymentDate(
            trigger=rule.trigger,
            convention=rule.convention,
            trigger_date=None,
            unadjusted_date=None,
            adjusted_date=None,
            is_resolved=False,
            unresolved_reason=f"unresolved_trigger:{rule.trigger.value}",
        )

    unadjusted, adjusted = apply_payment_lag(anchor, rule.lag, calendar=calendar, trading_calendar=trading_calendar)
    if rule.business_day_convention is not None:
        adjusted = adjust_payment_date(unadjusted, convention=rule.business_day_convention, calendar=calendar)

    return ResolvedPaymentDate(
        trigger=rule.trigger,
        convention=rule.convention,
        trigger_date=anchor,
        unadjusted_date=unadjusted,
        adjusted_date=adjusted,
        is_resolved=True,
        unresolved_reason=None,
    )


def build_date_bundle(
    *,
    resolved_payment: ResolvedPaymentDate | None = None,
    trade_date: date | None = None,
    effective_date: date | None = None,
    delivery_start: date | None = None,
    delivery_end: date | None = None,
    pricing_date: date | None = None,
    determination_date: date | None = None,
    publication_date: date | None = None,
    invoice_date: date | None = None,
    bill_of_lading_date: date | None = None,
    unadjusted_payment_date: date | None = None,
    adjusted_payment_date: date | None = None,
) -> ScheduleDateBundle:
    """Assemble a :class:`ScheduleDateBundle` keeping all distinct contractual dates separate."""
    return ScheduleDateBundle(
        trade_date=trade_date,
        effective_date=effective_date,
        delivery_start=delivery_start,
        delivery_end=delivery_end,
        pricing_date=pricing_date,
        determination_date=determination_date,
        publication_date=publication_date,
        invoice_date=invoice_date,
        bill_of_lading_date=bill_of_lading_date,
        trigger=resolved_payment.trigger if resolved_payment is not None else None,
        trigger_date=resolved_payment.trigger_date if resolved_payment is not None else None,
        unadjusted_payment_date=(
            resolved_payment.unadjusted_date if resolved_payment is not None else unadjusted_payment_date
        ),
        adjusted_payment_date=(
            resolved_payment.adjusted_date if resolved_payment is not None else adjusted_payment_date
        ),
    )
