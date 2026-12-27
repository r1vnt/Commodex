"""Fees: upfront payments for an off-market price, periodic fees, broker fees and termination fees.

An upfront payment is a separate cash flow. It compensates for a fixed
price agreed away from the market, and it never changes the fixed price
stored in the contract: the legs keep settling at the agreed price.

The upfront amount itself is supplied (working it out is valuation, which
belongs elsewhere); :func:`off_market_upfront` records it with the agreed and
market prices and checks that the right party pays. Broker fees are paid to
a third party, so they are not swap fees between the two counterparties.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ...base.types import PartyReference
from ..enums import AmountStatus, FeeKind, LegKind
from ..exceptions import InvalidSwapTermsError
from ..identifiers import CurrencyCode, FeeId
from ..legs.base import LegInputs
from ..legs.fees import FeeAmount, fee_amounts
from ..terms import SwapFee
from ..types import currency_minor_digits

__all__ = ["BrokerFee", "FeeSchedule", "fee_schedule", "off_market_upfront"]


def _exact(value, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise InvalidSwapTermsError(f"{name} must be exact")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def off_market_upfront(instrument_or_leg, *, fee_id: str, amount, currency: str, payment_date: date,
                       agreed_price, market_price, basis: str) -> SwapFee:
    """The upfront fee compensating an off-market fixed price, paid by the party the price favours.

    A fixed price below the market favours the fixed-price payer, who pays
    the upfront; a price above the market favours the receiver. Pass the swap
    (its single fixed leg is used) or the fixed leg itself. ``basis`` says how
    the amount was agreed.
    """
    legs = getattr(instrument_or_leg, "legs", (instrument_or_leg,))
    fixed = [leg for leg in legs if leg.kind is LegKind.FIXED]
    if len(fixed) != 1:
        raise InvalidSwapTermsError("An off-market upfront refers to exactly one fixed leg")
    leg = fixed[0]
    agreed, market = _exact(agreed_price, "agreed_price"), _exact(market_price, "market_price")
    if agreed == market:
        raise InvalidSwapTermsError("The agreed price is the market price: there is nothing to compensate")
    if not basis or not basis.strip():
        raise InvalidSwapTermsError("State how the upfront amount was agreed")
    payer, receiver = (leg.payer, leg.receiver) if agreed < market else (leg.receiver, leg.payer)
    return SwapFee(fee_id=fee_id, kind=FeeKind.UPFRONT, payer=payer, receiver=receiver, amount=_exact(amount, "amount"),
                   currency=currency, payment_date=payment_date, leg_id=leg.leg_id,
                   description=(f"off-market upfront: fixed {agreed} against market {market} on leg {leg.leg_id} "
                                f"({basis})"))


@dataclass(frozen=True, slots=True, kw_only=True)
class BrokerFee:
    """A fee one counterparty pays a broker: a third party, outside the swap's own payments."""

    fee_id: FeeId
    broker: PartyReference
    payer: PartyRole
    amount: Decimal
    currency: CurrencyCode
    payment_date: date
    basis: str = ""

    def __post_init__(self):
        object.__setattr__(self, "fee_id", FeeId(self.fee_id))
        if not isinstance(self.broker, PartyReference):
            raise InvalidSwapTermsError("broker must be a PartyReference")
        object.__setattr__(self, "payer", PartyRole(self.payer))
        object.__setattr__(self, "amount", _exact(self.amount, "amount"))
        if self.amount <= 0:
            raise InvalidSwapTermsError("A broker fee is positive")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.payment_date) is not date:
            raise InvalidSwapTermsError("payment_date must be a date")

    @property
    def rounded(self) -> Decimal:
        return self.amount.quantize(Decimal(1).scaleb(-currency_minor_digits(str(self.currency))))


@dataclass(frozen=True, slots=True, kw_only=True)
class FeeSchedule:
    """Every fee of a swap: between the counterparties, and to brokers."""

    swap_fees: tuple[FeeAmount, ...]
    broker_fees: tuple[BrokerFee, ...] = ()

    @property
    def payable(self) -> tuple[FeeAmount, ...]:
        """Fees that are due as resolved amounts (contingent termination fees excluded)."""
        return tuple(f for f in self.swap_fees if f.status is AmountStatus.RESOLVED)

    @property
    def contingent(self) -> tuple[FeeAmount, ...]:
        return tuple(f for f in self.swap_fees if f.status is AmountStatus.CONTINGENT)

    def upfront(self) -> tuple[FeeAmount, ...]:
        return tuple(f for f in self.swap_fees if f.kind is FeeKind.UPFRONT)


def fee_schedule(instrument, inputs: LegInputs | None = None, *, terminated_on: date | None = None,
                 broker_fees=(), calendar=None) -> FeeSchedule:
    """The swap's fees, plus any broker fees. A broker fee must be paid by one of the swap's parties."""
    broker_fees = tuple(broker_fees)
    for fee in broker_fees:
        if not isinstance(fee, BrokerFee):
            raise InvalidSwapTermsError("broker_fees holds BrokerFee records")
        if fee.payer not in instrument.roles:
            raise InvalidSwapTermsError(f"Broker fee {fee.fee_id} is paid by {fee.payer}, not a party to the swap")
    return FeeSchedule(swap_fees=fee_amounts(instrument, inputs, terminated_on=terminated_on, calendar=calendar),
                       broker_fees=broker_fees)
