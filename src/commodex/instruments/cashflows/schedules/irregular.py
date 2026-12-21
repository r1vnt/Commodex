"""Explicit contractual and event-driven irregular cashflow schedules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.calendar import business_days as bd
from ....core.calendar.enums import BusinessDayConvention
from ...specifications.identifiers import _text
from ..money import _exact_decimal
from .base import (
    CashFlowSchedule,
    PaymentConventionKind,
    PaymentTrigger,
    ScheduledCashFlowEntry,
    TriggerEventDates,
)
from .payment_dates import PaymentDateRule, adjust_payment_date, build_date_bundle, determine_payment_date

__all__ = (
    "IrregularPaymentSpec",
    "build_irregular_schedule",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class IrregularPaymentSpec:
    """Explicitly dated or event-triggered contractual payment entry."""

    entry_id: str
    explicit_payment_date: date | None = None
    trigger_rule: PaymentDateRule | None = None
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    convention_kind: PaymentConventionKind = PaymentConventionKind.DEFERRED
    trade_date: date | None = None
    effective_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    pricing_date: date | None = None
    determination_date: date | None = None
    publication_date: date | None = None
    invoice_date: date | None = None
    bill_of_lading_date: date | None = None
    amount: Decimal | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_id", _text(self.entry_id, "entry_id"))
        if (self.explicit_payment_date is None) == (self.trigger_rule is None):
            raise ValueError("IrregularPaymentSpec requires exactly one of explicit_payment_date or trigger_rule")
        if self.explicit_payment_date is not None and type(self.explicit_payment_date) is not date:
            raise TypeError("explicit_payment_date must be a datetime.date")
        if self.trigger_rule is not None and not isinstance(self.trigger_rule, PaymentDateRule):
            raise TypeError("trigger_rule must be a PaymentDateRule")
        bdc = (
            self.business_day_convention
            if isinstance(self.business_day_convention, BusinessDayConvention)
            else BusinessDayConvention.from_wire(str(self.business_day_convention))
        )
        ck = (
            self.convention_kind
            if isinstance(self.convention_kind, PaymentConventionKind)
            else PaymentConventionKind(str(self.convention_kind))
        )
        object.__setattr__(self, "business_day_convention", bdc)
        object.__setattr__(self, "convention_kind", ck)
        if self.amount is not None:
            object.__setattr__(self, "amount", _exact_decimal(self.amount, "amount"))
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))


def build_irregular_schedule(
    schedule_id: str,
    specs: Sequence[IrregularPaymentSpec],
    *,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None] | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
) -> CashFlowSchedule:
    """Build a :class:`CashFlowSchedule` from explicit contractual dates and/or event-triggered rules.

    Unresolved triggering events remain explicitly unresolved (``payment_date=None``).
    """
    events = (
        trigger_dates
        if isinstance(trigger_dates, TriggerEventDates)
        else TriggerEventDates(trigger_dates or {})
    )
    entries: list[ScheduledCashFlowEntry] = []

    for idx, spec in enumerate(specs):
        if not isinstance(spec, IrregularPaymentSpec):
            raise TypeError("specs must contain IrregularPaymentSpec instances")

        if spec.explicit_payment_date is not None:
            unadj = spec.explicit_payment_date
            adj = adjust_payment_date(unadj, convention=spec.business_day_convention, calendar=calendar)
            dates = build_date_bundle(
                trade_date=spec.trade_date,
                effective_date=spec.effective_date,
                delivery_start=spec.delivery_start,
                delivery_end=spec.delivery_end,
                pricing_date=spec.pricing_date,
                determination_date=spec.determination_date,
                publication_date=spec.publication_date,
                invoice_date=spec.invoice_date,
                bill_of_lading_date=spec.bill_of_lading_date,
                unadjusted_payment_date=unadj,
                adjusted_payment_date=adj,
            )
            entries.append(
                ScheduledCashFlowEntry(
                    entry_id=spec.entry_id,
                    period_index=idx,
                    dates=dates,
                    convention_kind=spec.convention_kind,
                    accrual_start=spec.accrual_start,
                    accrual_end=spec.accrual_end,
                    amount=spec.amount,
                    label=spec.label,
                )
            )
        else:
            assert spec.trigger_rule is not None
            resolved = determine_payment_date(
                spec.trigger_rule,
                trigger_dates=events,
                calendar=calendar,
                trading_calendar=trading_calendar,
            )
            dates = build_date_bundle(
                resolved_payment=resolved,
                trade_date=spec.trade_date,
                effective_date=spec.effective_date,
                delivery_start=spec.delivery_start,
                delivery_end=spec.delivery_end,
                pricing_date=spec.pricing_date,
                determination_date=spec.determination_date,
                publication_date=spec.publication_date,
                invoice_date=spec.invoice_date,
                bill_of_lading_date=spec.bill_of_lading_date,
            )
            entries.append(
                ScheduledCashFlowEntry(
                    entry_id=spec.entry_id,
                    period_index=idx,
                    dates=dates,
                    convention_kind=spec.trigger_rule.convention,
                    accrual_start=spec.accrual_start,
                    accrual_end=spec.accrual_end,
                    amount=spec.amount,
                    unresolved_trigger=None if resolved.is_resolved else resolved.trigger,
                    unresolved_reason=resolved.unresolved_reason,
                    label=spec.label,
                )
            )

    return CashFlowSchedule(schedule_id=schedule_id, entries=tuple(entries))
