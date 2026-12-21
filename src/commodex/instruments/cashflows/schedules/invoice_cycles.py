"""Commercial invoice generation and payment-cycle schedules separating billing, invoice, and payment dates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ....core.calendar import business_days as bd
from ..money import _exact_decimal
from .base import PaymentConventionKind, PaymentTrigger, TriggerEventDates
from .frequencies import FrequencySpec, ScheduleFrequency
from .payment_dates import PaymentDateRule, determine_payment_date
from .payment_lags import PaymentLag, apply_payment_lag
from .stubs import StubRule, generate_stub_aware_periods

__all__ = (
    "InvoiceCycleFrequency",
    "InvoiceCycleRule",
    "InvoiceCycleEntry",
    "generate_invoice_cycles",
)


class InvoiceCycleFrequency(StrEnum):
    """Cadence at which commercial invoices are generated."""

    PER_DELIVERY = "per_delivery"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    MILESTONE = "milestone"


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceCycleRule:
    """Declarative invoicing and payment-cycle rule (including optional provisional + true-up cycles)."""

    cycle_frequency: InvoiceCycleFrequency = InvoiceCycleFrequency.MONTHLY
    invoice_issue_lag: PaymentLag = field(default_factory=lambda: PaymentLag.business_days(5))
    payment_lag: PaymentLag = field(default_factory=lambda: PaymentLag.day_of_following_month(20))
    payment_relative_to_invoice: bool = False
    invoice_trigger: PaymentTrigger | None = None
    provisional_percentage: Decimal | None = None
    true_up_trigger: PaymentTrigger | None = None
    true_up_lag: PaymentLag | None = None

    def __post_init__(self) -> None:
        cf = (
            self.cycle_frequency
            if isinstance(self.cycle_frequency, InvoiceCycleFrequency)
            else InvoiceCycleFrequency(str(self.cycle_frequency))
        )
        if not isinstance(self.invoice_issue_lag, PaymentLag):
            raise TypeError("invoice_issue_lag must be a PaymentLag")
        if not isinstance(self.payment_lag, PaymentLag):
            raise TypeError("payment_lag must be a PaymentLag")
        if not isinstance(self.payment_relative_to_invoice, bool):
            raise TypeError("payment_relative_to_invoice must be a bool")
        object.__setattr__(self, "cycle_frequency", cf)
        if self.invoice_trigger is not None and not isinstance(self.invoice_trigger, PaymentTrigger):
            object.__setattr__(self, "invoice_trigger", PaymentTrigger(str(self.invoice_trigger)))
        if self.provisional_percentage is not None:
            pct = _exact_decimal(self.provisional_percentage, "provisional_percentage")
            if pct <= Decimal("0") or pct > Decimal("1"):
                raise ValueError(f"provisional_percentage must lie in (0, 1] (got {pct})")
            object.__setattr__(self, "provisional_percentage", pct)
        if self.true_up_trigger is not None and not isinstance(self.true_up_trigger, PaymentTrigger):
            object.__setattr__(self, "true_up_trigger", PaymentTrigger(str(self.true_up_trigger)))
        if self.true_up_lag is not None and not isinstance(self.true_up_lag, PaymentLag):
            raise TypeError("true_up_lag must be a PaymentLag or None")


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceCycleEntry:
    """Single billing cycle keeping delivery/billing period, invoice date, payment date, and true-up separate."""

    cycle_index: int
    billing_start: date
    billing_end: date
    invoice_date: date | None
    unadjusted_payment_date: date | None
    payment_date: date | None
    is_provisional: bool = False
    true_up_payment_date: date | None = None
    unresolved_reason: str | None = None

    @property
    def is_resolved(self) -> bool:
        return self.payment_date is not None and self.unresolved_reason is None


_CYCLE_TO_SCHEDULE_FREQ: dict[InvoiceCycleFrequency, ScheduleFrequency] = {
    InvoiceCycleFrequency.PER_DELIVERY: ScheduleFrequency.ONCE,
    InvoiceCycleFrequency.MILESTONE: ScheduleFrequency.ONCE,
    InvoiceCycleFrequency.WEEKLY: ScheduleFrequency.WEEKLY,
    InvoiceCycleFrequency.BIWEEKLY: ScheduleFrequency.BIWEEKLY,
    InvoiceCycleFrequency.MONTHLY: ScheduleFrequency.MONTHLY,
    InvoiceCycleFrequency.QUARTERLY: ScheduleFrequency.QUARTERLY,
}


def generate_invoice_cycles(
    start_date: date,
    end_date: date,
    rule: InvoiceCycleRule,
    *,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None] | None = None,
    stub_rule: StubRule = StubRule.SHORT_BACK,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
) -> tuple[InvoiceCycleEntry, ...]:
    """Generate commercial invoice and payment-due cycles over ``[start_date, end_date]``."""
    if not isinstance(rule, InvoiceCycleRule):
        raise TypeError("rule must be an InvoiceCycleRule")
    events = (
        trigger_dates
        if isinstance(trigger_dates, TriggerEventDates)
        else TriggerEventDates(trigger_dates or {})
    )
    freq = FrequencySpec(frequency=_CYCLE_TO_SCHEDULE_FREQ[rule.cycle_frequency])
    periods = generate_stub_aware_periods(start_date, end_date, freq, stub_rule=stub_rule)

    entries: list[InvoiceCycleEntry] = []
    for idx, period in enumerate(periods):
        unresolved_reason: str | None = None
        if rule.invoice_trigger is not None:
            anchor = events.date_for(rule.invoice_trigger)
            if anchor is None:
                inv_date: date | None = None
                unadj_pay: date | None = None
                adj_pay: date | None = None
                unresolved_reason = f"unresolved_trigger:{rule.invoice_trigger.value}"
            else:
                _, inv_date = apply_payment_lag(
                    anchor, rule.invoice_issue_lag, calendar=calendar, trading_calendar=trading_calendar
                )
                pay_anchor = inv_date if rule.payment_relative_to_invoice else anchor
                unadj_pay, adj_pay = apply_payment_lag(
                    pay_anchor, rule.payment_lag, calendar=calendar, trading_calendar=trading_calendar
                )
        else:
            # Periodic billing cycle anchored to billing_end (with separate invoice and payment dates)
            _, inv_date = apply_payment_lag(
                period.end_date, rule.invoice_issue_lag, calendar=calendar, trading_calendar=trading_calendar
            )
            pay_anchor = inv_date if rule.payment_relative_to_invoice else period.end_date
            unadj_pay, adj_pay = apply_payment_lag(
                pay_anchor, rule.payment_lag, calendar=calendar, trading_calendar=trading_calendar
            )

        true_up_date: date | None = None
        if rule.true_up_trigger is not None:
            tu_rule = PaymentDateRule(
                trigger=rule.true_up_trigger,
                convention=PaymentConventionKind.AFTER_PRICE_PUBLICATION,
                lag=rule.true_up_lag or PaymentLag.business_days(5),
            )
            tu_res = determine_payment_date(
                tu_rule, trigger_dates=events, calendar=calendar, trading_calendar=trading_calendar
            )
            true_up_date = tu_res.adjusted_date

        entries.append(
            InvoiceCycleEntry(
                cycle_index=idx,
                billing_start=period.start_date,
                billing_end=period.end_date,
                invoice_date=inv_date,
                unadjusted_payment_date=unadj_pay,
                payment_date=adj_pay,
                is_provisional=rule.provisional_percentage is not None,
                true_up_payment_date=true_up_date,
                unresolved_reason=unresolved_reason,
            )
        )
    return tuple(entries)
