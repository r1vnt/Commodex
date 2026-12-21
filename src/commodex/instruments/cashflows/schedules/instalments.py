"""Instalment and progress-payment schedule splitting with exact Decimal conservation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from ....core.calendar import business_days as bd
from ...specifications.identifiers import _text
from ..money import _exact_decimal, resolve_currency_unit
from .base import PaymentConventionKind, PaymentTrigger, TriggerEventDates
from .payment_dates import PaymentDateRule, determine_payment_date
from .payment_lags import PaymentLag

__all__ = (
    "InstalmentSpec",
    "ScheduledInstalment",
    "equal_instalment_specs",
    "split_into_instalments",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InstalmentSpec:
    """Declarative specification for a single instalment or progress-payment tranche."""

    instalment_id: str
    proportion: Decimal | None = None
    fixed_amount: Decimal | None = None
    due_date: date | None = None
    trigger: PaymentTrigger | None = None
    lag: PaymentLag | None = None
    label: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "instalment_id", _text(self.instalment_id, "instalment_id"))
        if (self.proportion is None) == (self.fixed_amount is None):
            raise ValueError("InstalmentSpec requires exactly one of proportion or fixed_amount")
        if self.proportion is not None:
            p = _exact_decimal(self.proportion, "proportion")
            if p <= Decimal("0") or p > Decimal("1"):
                raise ValueError(f"proportion must lie in (0, 1] (got {p})")
            object.__setattr__(self, "proportion", p)
        if self.fixed_amount is not None:
            amt = _exact_decimal(self.fixed_amount, "fixed_amount")
            if amt < Decimal("0"):
                raise ValueError(f"fixed_amount must be >= 0 (got {amt})")
            object.__setattr__(self, "fixed_amount", amt)
        if self.due_date is not None and type(self.due_date) is not date:
            raise TypeError(f"due_date must be a datetime.date (got {type(self.due_date).__name__})")
        if self.trigger is not None and not isinstance(self.trigger, PaymentTrigger):
            object.__setattr__(self, "trigger", PaymentTrigger(str(self.trigger)))
        if self.lag is not None and not isinstance(self.lag, PaymentLag):
            raise TypeError("lag must be a PaymentLag or None")
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledInstalment:
    """Resolved or event-pending instalment entry."""

    instalment_index: int
    instalment_id: str
    amount: Decimal
    currency: str
    proportion: Decimal
    payment_date: date | None
    trigger: PaymentTrigger | None = None
    is_resolved: bool = True
    unresolved_reason: str | None = None
    label: str | None = None


def equal_instalment_specs(
    dates: Sequence[date],
    *,
    prefix: str = "INST",
) -> tuple[InstalmentSpec, ...]:
    """Build equal-proportion instalment specifications for an explicit sequence of dates."""
    if not dates:
        raise ValueError("dates must be non-empty")
    n = len(dates)
    prop = Decimal("1") / Decimal(n)
    specs: list[InstalmentSpec] = []
    allocated = Decimal("0")
    for idx, day in enumerate(dates):
        if type(day) is not date:
            raise TypeError("dates must contain datetime.date instances")
        p = Decimal("1") - allocated if idx == n - 1 else prop
        allocated += p
        specs.append(InstalmentSpec(instalment_id=f"{prefix}-{idx + 1}", proportion=p, due_date=day))
    return tuple(specs)


def split_into_instalments(
    total_amount: Decimal | int | str,
    currency: str,
    specs: Sequence[InstalmentSpec],
    *,
    trigger_dates: TriggerEventDates | Mapping[PaymentTrigger, date | None] | None = None,
    calendar: bd.BusinessDayCalendar | None = None,
    trading_calendar: Any = None,
    decimal_places: int | None = 2,
    residual_to_last: bool = True,
) -> tuple[ScheduledInstalment, ...]:
    """Split ``total_amount`` into scheduled instalments with exact total conservation.

    Unresolved milestone triggers preserve ``payment_date=None`` and ``is_resolved=False``.
    """
    total = _exact_decimal(total_amount, "total_amount")
    if total < Decimal("0"):
        raise ValueError(f"total_amount must be >= 0 (got {total})")
    resolved_ccy = resolve_currency_unit(currency).unit
    if not specs:
        raise ValueError("specs must be non-empty")

    seen_ids: set[str] = set()
    for s in specs:
        if not isinstance(s, InstalmentSpec):
            raise TypeError("specs must contain InstalmentSpec instances")
        if s.instalment_id in seen_ids:
            raise ValueError(f"Duplicate instalment_id {s.instalment_id!r}")
        seen_ids.add(s.instalment_id)

    has_prop = all(s.proportion is not None for s in specs)
    has_fixed = all(s.fixed_amount is not None for s in specs)
    if not (has_prop or has_fixed):
        raise ValueError("All InstalmentSpec entries must consistently use either proportion or fixed_amount")

    quantum = Decimal(10) ** (-decimal_places) if decimal_places is not None else None
    amounts: list[Decimal] = []
    proportions: list[Decimal] = []

    if has_prop:
        prop_sum = sum((s.proportion for s in specs if s.proportion is not None), Decimal("0"))
        if abs(prop_sum - Decimal("1")) > Decimal("1e-9"):
            raise ValueError(f"Instalment proportions must sum to 1 (got {prop_sum})")
        running = Decimal("0")
        for idx, s in enumerate(specs):
            assert s.proportion is not None
            if residual_to_last and idx == len(specs) - 1:
                amt = total - running
            else:
                raw = total * s.proportion
                amt = raw.quantize(quantum, rounding=ROUND_HALF_UP) if quantum is not None else raw
            running += amt
            amounts.append(amt)
            proportions.append(s.proportion)
    else:
        fixed_sum = sum((s.fixed_amount for s in specs if s.fixed_amount is not None), Decimal("0"))
        if fixed_sum != total:
            raise ValueError(f"Sum of fixed instalment amounts ({fixed_sum}) does not equal total_amount ({total})")
        for s in specs:
            assert s.fixed_amount is not None
            amounts.append(s.fixed_amount)
            proportions.append(s.fixed_amount / total if total > Decimal("0") else Decimal("0"))

    events = (
        trigger_dates
        if isinstance(trigger_dates, TriggerEventDates)
        else TriggerEventDates(trigger_dates or {})
    )

    result: list[ScheduledInstalment] = []
    for idx, (s, amt, prop) in enumerate(zip(specs, amounts, proportions)):
        if s.due_date is not None:
            p_date: date | None = s.due_date
            resolved = True
            reason: str | None = None
        elif s.trigger is not None:
            rule = PaymentDateRule(
                trigger=s.trigger,
                convention=PaymentConventionKind.PROGRESS_PAYMENTS,
                lag=s.lag or PaymentLag.same_day(),
            )
            det = determine_payment_date(rule, trigger_dates=events, calendar=calendar, trading_calendar=trading_calendar)
            p_date = det.adjusted_date
            resolved = det.is_resolved
            reason = det.unresolved_reason
        else:
            p_date = None
            resolved = False
            reason = "no_due_date_or_trigger"

        result.append(
            ScheduledInstalment(
                instalment_index=idx,
                instalment_id=s.instalment_id,
                amount=amt,
                currency=resolved_ccy,
                proportion=prop,
                payment_date=p_date,
                trigger=s.trigger,
                is_resolved=resolved,
                unresolved_reason=reason,
                label=s.label,
            )
        )
    return tuple(result)
