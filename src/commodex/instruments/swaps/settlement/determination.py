"""Period determination: the state of every leg period, independently of the others.

1. Scheduled: no fixing has occurred.
2. Fixing: some inputs are known.
3. Determined: every input is final.
4. Payable: the amount is determined and its determination date has come, so it
   is due on a known payment date.
5. Paid, or partly paid, from supplied payment records.
6. Corrected: a later revision applies.

One period can be paid while the next is still fixing. The whole contract
keeps its own simple state (created, active, terminated, completed); nothing
here changes it.

Payments are supplied records; nothing is assumed paid. A payment must name a
period that exists, be in the leg's payment currency, follow the period's
direction and not exceed the determined amount.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ..enums import (
    AmountStatus,
    PeriodDeterminationState,
    PeriodFixingState,
    PeriodPaymentState,
    SwapPeriodState,
)
from ..exceptions import InvalidSwapPaymentError
from ..identifiers import CurrencyCode, LegId, PeriodId
from ..legs.base import LegInputs, LegPeriodAmount, evaluate_period
from ..pricing.common_pricing import pricing_inputs

__all__ = ["PaymentRecord", "PeriodStatus", "determine_periods", "period_status"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentRecord:
    """A supplied payment against one leg period.

    ``amount`` is signed like the leg amount: positive when the leg's payer
    paid its receiver, negative when the money went the other way.
    """

    payment_id: str
    leg_id: LegId
    period_id: PeriodId
    amount: Decimal
    currency: CurrencyCode
    paid_on: date
    reference: str = ""

    def __post_init__(self):
        if not isinstance(self.payment_id, str) or not self.payment_id.strip():
            raise InvalidSwapPaymentError("A payment has an id")
        object.__setattr__(self, "leg_id", LegId(self.leg_id))
        object.__setattr__(self, "period_id", PeriodId(self.period_id))
        if isinstance(self.amount, (bool, float)):
            raise InvalidSwapPaymentError("A payment amount is exact")
        object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if self.amount == 0:
            raise InvalidSwapPaymentError("A payment of zero records nothing")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.paid_on) is not date:
            raise InvalidSwapPaymentError("paid_on must be a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodStatus:
    """One leg period's state at a cutoff, with the amount and payments behind it."""

    leg_id: LegId
    period_id: PeriodId
    payment_date: date
    determination_date: date
    state: SwapPeriodState
    fixing_state: PeriodFixingState
    determination_state: PeriodDeterminationState
    payment_state: PeriodPaymentState
    amount: LegPeriodAmount
    paid: Decimal = Decimal(0)
    payments: tuple[PaymentRecord, ...] = ()
    corrections: tuple[str, ...] = ()

    @property
    def outstanding(self) -> Decimal | None:
        """The determined amount not yet paid (None until determined)."""
        if self.determination_state not in (PeriodDeterminationState.DETERMINED, PeriodDeterminationState.REVISED):
            return None
        return self.amount.amount - self.paid

    @property
    def payable(self) -> bool:
        return self.state in (SwapPeriodState.PAYABLE, SwapPeriodState.PARTLY_PAID)

    def signed_for(self, role: PartyRole | str) -> Decimal | None:
        return self.amount.signed_for(role)


def _fixing_state(leg, amount: LegPeriodAmount, corrected: bool) -> PeriodFixingState:
    if not leg.price_rule.observed:
        return PeriodFixingState.NOT_REQUIRED
    if corrected:
        return PeriodFixingState.CORRECTED
    observations = amount.observations
    if not observations or not any(o.used for o in observations):
        return PeriodFixingState.NOT_STARTED
    if any(o.missing for o in observations):
        return PeriodFixingState.IN_PROGRESS
    return PeriodFixingState.FIXED


def period_status(leg, period, amount: LegPeriodAmount, *, as_of: date, payments: Iterable[PaymentRecord] = (),
                  corrections: Iterable[str] = ()) -> PeriodStatus:
    """The state of one evaluated leg period at ``as_of``."""
    payments = tuple(payments)
    corrections = tuple(corrections)
    determined = amount.status is AmountStatus.RESOLVED
    for payment in payments:
        if (payment.leg_id, payment.period_id) != (leg.leg_id, period.period_id):
            raise InvalidSwapPaymentError(f"Payment {payment.payment_id} is for {payment.leg_id}/{payment.period_id}")
        if payment.currency != amount.currency:
            raise InvalidSwapPaymentError(f"Payment {payment.payment_id} is in {payment.currency}; the period pays "
                                          f"{amount.currency}")
        if payment.paid_on > as_of:
            raise InvalidSwapPaymentError(f"Payment {payment.payment_id} is dated after the cutoff {as_of}")
    paid = sum((p.amount for p in payments), Decimal(0))
    if payments:
        if not determined:
            raise InvalidSwapPaymentError(f"Period {period.period_id} is paid before it is determined; a period is "
                                          "paid only once every input is final")
        if amount.amount == 0 or (paid > 0) != (amount.amount > 0) or abs(paid) > abs(amount.amount):
            raise InvalidSwapPaymentError(f"Payments of {paid} do not fit the determined amount {amount.amount} of "
                                          f"period {period.period_id}")
    fixing = _fixing_state(leg, amount, bool(corrections))
    if determined:
        determination = PeriodDeterminationState.REVISED if corrections else PeriodDeterminationState.DETERMINED
    elif amount.status is AmountStatus.PROVISIONAL:
        determination = PeriodDeterminationState.PROVISIONAL
    else:
        determination = PeriodDeterminationState.UNDETERMINED
    if determined and amount.amount is not None and paid == amount.amount and (payments or amount.amount == 0):
        payment_state = PeriodPaymentState.PAID
    elif payments:
        payment_state = PeriodPaymentState.PARTIALLY_PAID
    elif determined and as_of >= period.payment_date:
        payment_state = PeriodPaymentState.DUE
    else:
        payment_state = PeriodPaymentState.NOT_DUE
    if corrections and determined:
        state = SwapPeriodState.CORRECTED
    elif payment_state is PeriodPaymentState.PAID:  # paid in full, or determined at zero
        state = SwapPeriodState.PAID
    elif payment_state is PeriodPaymentState.PARTIALLY_PAID:
        state = SwapPeriodState.PARTLY_PAID
    elif determined:
        state = SwapPeriodState.PAYABLE if as_of >= period.determination_date else SwapPeriodState.DETERMINED
    elif fixing in (PeriodFixingState.IN_PROGRESS, PeriodFixingState.FIXED) \
            or amount.status is AmountStatus.PROVISIONAL:
        state = SwapPeriodState.FIXING
    else:
        state = SwapPeriodState.SCHEDULED
    return PeriodStatus(leg_id=leg.leg_id, period_id=period.period_id, payment_date=period.payment_date,
                        determination_date=period.determination_date, state=state, fixing_state=fixing,
                        determination_state=determination, payment_state=payment_state, amount=amount, paid=paid,
                        payments=payments, corrections=corrections)


def determine_periods(instrument, inputs: LegInputs | None = None, *, as_of: date,
                      payments: Iterable[PaymentRecord] = (), corrections: Iterable = (),
                      calendar=None, amounts: Iterable[LegPeriodAmount] = ()) -> tuple[PeriodStatus, ...]:
    """Every leg period's state at ``as_of``, leg by leg in schedule order.

    ``inputs`` should hold only what was known at the cutoff. ``corrections``
    are applied correction results (or anything with ``leg_id``,
    ``period_id`` and ``correction_id``). A payment naming an unknown leg or
    period is refused.

    ``amounts`` are leg amounts already settled another way (a power
    sector's hour-by-hour settlement); they replace the ordinary evaluation of
    their periods.
    """
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    payments = tuple(payments)
    periods = {(leg.leg_id, p.period_id): (leg, p) for leg in instrument.legs
               for p in instrument.periods(leg.leg_id, calendar=calendar)}
    for payment in payments:
        if (payment.leg_id, payment.period_id) not in periods:
            raise InvalidSwapPaymentError(f"Payment {payment.payment_id} names {payment.leg_id}/{payment.period_id}, "
                                          f"which swap {instrument.instrument_id} does not have")
    corrected: dict[tuple, list[str]] = {}
    for c in corrections:
        corrected.setdefault((LegId(c.leg_id), PeriodId(c.period_id)), []).append(str(c.correction_id))
    settled = {(LegId(a.leg_id), PeriodId(a.period_id)): a for a in amounts}
    if unknown := [k for k in settled if k not in periods]:
        raise InvalidSwapPaymentError(f"A settled amount names {unknown[0][0]}/{unknown[0][1]}, which swap "
                                      f"{instrument.instrument_id} does not have")
    out = []
    for key, (leg, period) in periods.items():
        fx = (instrument.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
              if leg.converted else None)
        amount = settled[key] if key in settled else evaluate_period(leg, period, inputs, fx=fx)
        out.append(period_status(leg, period, amount, as_of=as_of,
                                 payments=[p for p in payments if (p.leg_id, p.period_id) == key],
                                 corrections=corrected.get(key, ())))
    return tuple(out)
