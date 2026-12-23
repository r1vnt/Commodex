"""Contractual payments of resolved forwards, and projections of payments not yet determined.

Determined payments are shared :class:`CashFlow` records in a
:class:`CashFlowCollection`. A payment that is contractually expected but
not yet determined is a :class:`PaymentProjection`: it carries its date,
currency and the inputs it waits for, never an invented amount.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from ....core.units.currencies import resolve_currency
from ...cashflows.collections import CashFlowCollection
from ...cashflows.money import Money, _exact_decimal
from ..exceptions import ForwardValidationError


def cashflow_collection(flows: Iterable) -> CashFlowCollection:
    return CashFlowCollection(items=tuple(flows))


def combined_cashflows(resolutions: Iterable) -> CashFlowCollection:
    """All cashflows of several resolved forwards or legs, gross; nothing is netted."""
    return CashFlowCollection(items=tuple(flow for r in resolutions for flow in r.cashflows.items))


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentProjection:
    """An expected contractual payment; ``amount`` is ``None`` until it is determined."""

    instrument_id: str
    payment_date: date | None
    currency: str | None
    amount: Money | None
    determined: bool
    waiting_for: tuple[str, ...] = ()
    leg_id: str | None = None


def _minor_digits(currency: str) -> int:
    try:
        digits = resolve_currency(currency).minor_digits
    except (KeyError, LookupError, ValueError):
        digits = None
    return 2 if digits is None else digits


def split_amount(amount: Money, allocation: Mapping[date, object]) -> dict[date, Money]:
    """Split ``amount`` across dates by contractual weights, exactly.

    Shares are rounded toward zero to the currency's minor unit and the
    remainder goes to the last date, so the parts always add up to the whole.
    """
    weights = {}
    for day, weight in allocation.items():
        if type(day) is not date:
            raise ForwardValidationError("Allocation keys must be payment dates")
        value = _exact_decimal(weight, "allocation weight")
        if value < 0:
            raise ForwardValidationError("Allocation weights cannot be negative")
        weights[day] = value
    total = sum(weights.values(), Decimal(0))
    if not weights or total == 0:
        raise ForwardValidationError("The payment allocation needs a positive total weight")
    step = Decimal(1).scaleb(-_minor_digits(amount.currency))
    days = sorted(weights)
    parts, running = {}, Decimal(0)
    for day in days[:-1]:
        share = (amount.amount * weights[day] / total).quantize(step, rounding=ROUND_DOWN)
        parts[day] = Money(amount=share, currency=amount.currency)
        running += share
    parts[days[-1]] = Money(amount=amount.amount - running, currency=amount.currency)
    return parts


def payment_projections(resolution, *, allocation: Mapping[date, object] | None = None
                        ) -> tuple[PaymentProjection, ...]:
    """One projection per contractual payment date (or one undated projection if there is none).

    A single determination is split across several payment dates only by a
    supplied contractual ``allocation`` (weights per payment date, which must
    name exactly the contractual dates); without one, each projection waits
    for the allocation.
    """
    if resolution.active is False:
        return ()
    settlement = resolution.settlement
    dates = resolution.periods.payment_dates or (None,)
    waiting = tuple(r.requirement_id for r in resolution.unresolved_requirements
                    if r.component in ("pricing", "quantities", "settlement", "flexibility"))
    amounts: dict = {}
    if allocation is not None:
        if set(allocation) != {d for d in dates if d is not None}:
            raise ForwardValidationError("The allocation must name exactly the contractual payment dates")
        if settlement.balance is not None:
            amounts = split_amount(settlement.balance, allocation)
    elif len(dates) == 1:
        amounts = {dates[0]: settlement.balance} if settlement.balance is not None else {}
    else:
        waiting = (*waiting, "payment_allocation")
    return tuple(PaymentProjection(instrument_id=resolution.instrument_id, payment_date=day,
                                   currency=settlement.settlement_currency, amount=amounts.get(day),
                                   determined=day in amounts, waiting_for=() if day in amounts else waiting,
                                   leg_id=resolution.leg_id)
                 for day in dates)


__all__ = ["PaymentProjection", "cashflow_collection", "combined_cashflows", "payment_projections", "split_amount"]
