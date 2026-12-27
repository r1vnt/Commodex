"""Fee amounts: upfront, periodic and termination fees.

Fees are not legs, but they are evaluated the same way: gross, one at a time,
before any netting. A termination fee is contingent until a termination is
supplied; it is never treated as payable on a swap that has not terminated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ..enums import AmountStatus, FeeKind
from ..identifiers import CurrencyCode, FeeId, LegId, PeriodId
from ..terms import PeriodicFee, SwapFee
from ..types import currency_minor_digits
from .base import LegInputs, period_quantity

__all__ = ["FeeAmount", "evaluate_fee", "evaluate_periodic_fee", "fee_amounts"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeAmount:
    """One fee payment. ``amount`` is None while the fee is unresolved or contingent."""

    fee_id: FeeId
    kind: FeeKind
    payer: PartyRole
    receiver: PartyRole
    currency: CurrencyCode
    amount: Decimal | None
    status: AmountStatus
    payment_date: date | None
    period_id: PeriodId | None = None
    leg_id: LegId | None = None
    missing: tuple[str, ...] = ()


def _round(amount: Decimal, currency: str) -> Decimal:
    return amount.quantize(Decimal(1).scaleb(-currency_minor_digits(currency)))


def evaluate_fee(fee: SwapFee, *, terminated_on: date | None = None) -> FeeAmount:
    """A one-off fee. A termination fee is contingent unless ``terminated_on`` is supplied."""
    contingent = fee.kind is FeeKind.TERMINATION and terminated_on is None
    return FeeAmount(fee_id=fee.fee_id, kind=fee.kind, payer=fee.payer, receiver=fee.receiver, currency=fee.currency,
                     amount=None if contingent else _round(fee.amount, fee.currency),
                     status=AmountStatus.CONTINGENT if contingent else AmountStatus.RESOLVED,
                     payment_date=fee.payment_date, leg_id=fee.leg_id)


def evaluate_periodic_fee(fee: PeriodicFee, leg, periods, inputs: LegInputs | None = None) -> tuple[FeeAmount, ...]:
    """A periodic fee for each of ``leg``'s ``periods``, paid on the period's payment date."""
    inputs = inputs or LegInputs()
    out = []
    for period in periods:
        missing: tuple[str, ...] = ()
        if fee.amount_per_period is not None:
            amount = fee.amount_per_period
        else:
            quantity, missing = period_quantity(leg, period, inputs)
            amount = None if quantity is None else fee.rate_per_unit * quantity
        out.append(FeeAmount(
            fee_id=fee.fee_id, kind=fee.kind, payer=fee.payer, receiver=fee.receiver, currency=fee.currency,
            amount=None if amount is None else _round(amount, fee.currency),
            status=AmountStatus.RESOLVED if amount is not None else AmountStatus.UNRESOLVED,
            payment_date=period.payment_date, period_id=period.period_id, leg_id=fee.leg_id, missing=missing))
    return tuple(out)


def fee_amounts(instrument, inputs: LegInputs | None = None, *, terminated_on: date | None = None,
                calendar=None) -> tuple[FeeAmount, ...]:
    """Every fee of a swap: one-off fees, then periodic fees period by period."""
    out: list[FeeAmount] = []
    for fee in instrument.fees:
        if isinstance(fee, SwapFee):
            out.append(evaluate_fee(fee, terminated_on=terminated_on))
        else:
            leg = instrument.leg(fee.leg_id)
            out.extend(evaluate_periodic_fee(fee, leg, instrument.periods(leg.leg_id, calendar=calendar), inputs))
    return tuple(out)
