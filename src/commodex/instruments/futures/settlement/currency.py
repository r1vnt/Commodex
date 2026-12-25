"""Settlement currency.

Variation is paid in the contract's settlement currency. If an account
converts it, the conversion is a separate pair of cash flows with its own
rate, source and time; the variation itself is never restated. Quanto
contracts convert inside the contract at the fixed rate in their terms, which
:class:`ContractEconomics` already carries as ``price_scale``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal

from ...cashflows.base import CashFlow
from ...cashflows.contractual.fixed import FixedCashFlowSpec, build_fixed_cashflow
from ...cashflows.enums import CustomCashFlowType
from ...cashflows.metadata import CashFlowMetadata
from ...cashflows.references import PartyReference
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from ..types import exact_decimal

__all__ = [
    "VARIATION_FX_CONVERSION",
    "QuantoTerms",
    "VariationConversion",
    "convert_variation",
    "quanto_terms",
]


VARIATION_FX_CONVERSION = CustomCashFlowType(
    code="variation_fx_conversion",
    description="An account's conversion of a futures variation payment out of the settlement currency")


@dataclass(frozen=True, slots=True, kw_only=True)
class VariationConversion:
    """An account's conversion of a variation payment: two FX cash flows linked to the original."""

    conversion_id: str
    original: CashFlow
    target_currency: str
    rate: Decimal  # target currency per unit of the original currency
    rate_source: str
    fixed_at: datetime
    converted_amount: Decimal  # signed, holder's view
    outgoing: CashFlow  # the original currency leaving the account
    incoming: CashFlow  # the target currency arriving


def convert_variation(cashflow: CashFlow, *, conversion_id: str, holder: PartyReference, converter: PartyReference,
                      target_currency: str, rate, rate_source: str, fixed_at: datetime,
                      quantum: Decimal | None = None, rounding: str = ROUND_HALF_EVEN) -> VariationConversion:
    """Convert a struck variation payment into ``target_currency`` as a separate pair of cash flows.

    ``quantum`` rounds the converted amount (e.g. ``Decimal("0.01")``);
    without it the converted amount is exact.
    """
    if not isinstance(fixed_at, datetime) or fixed_at.utcoffset() is None:
        raise FuturesValidationError("fixed_at must be a timezone-aware datetime")
    rate = exact_decimal(rate, "rate")
    if rate <= 0:
        raise FuturesValidationError("An FX rate is positive")
    if str(cashflow.currency) == target_currency:
        raise FuturesValidationError("The variation is already in the target currency")
    signed = cashflow.signed_amount_for_party(holder)
    if signed is None:
        raise FuturesValidationError("Only a determined variation amount can be converted")
    converted = signed * rate
    if quantum is not None:
        converted = converted.quantize(quantum, rounding=rounding)
    links = {"converts_cashflow_id": str(cashflow.cashflow_id), "fx_rate": str(rate), "fx_rate_source": rate_source,
             "fx_fixed_at": fixed_at.isoformat(), "conversion_id": conversion_id}
    receiving = signed > 0

    def leg(suffix, currency, amount, holder_pays):
        payer, receiver = (holder, converter) if holder_pays else (converter, holder)
        return build_fixed_cashflow(FixedCashFlowSpec(
            cashflow_id=f"{conversion_id}-{suffix}", instrument_id=cashflow.instrument_id, currency=currency,
            payer=payer, receiver=receiver, payment_date=cashflow.payment_date, fixed_amount=abs(amount),
            cashflow_type=VARIATION_FX_CONVERSION, metadata=CashFlowMetadata(attributes=links)),
            perspective_party=holder)

    return VariationConversion(conversion_id=conversion_id, original=cashflow, target_currency=target_currency,
                               rate=rate, rate_source=rate_source, fixed_at=fixed_at, converted_amount=converted,
                               outgoing=leg("OUT", str(cashflow.currency), signed, receiving),
                               incoming=leg("IN", target_currency, converted, not receiving))


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantoTerms:
    quote_currency: str
    settlement_currency: str
    fixed_rate: Decimal  # settlement currency per quote currency unit
    source: str


def quanto_terms(instrument: FuturesInstrument) -> QuantoTerms | None:
    """The fixed conversion of a quanto contract, from its economics; None when quote and settlement match."""
    economics = instrument.economics
    quote = economics.quote_currency
    # A minor unit of the same currency (USc, GBp) is a price scale, not a quanto.
    if quote is None or not (len(quote) == 3 and quote.isupper()) or quote == economics.currency.upper():
        return None
    return QuantoTerms(quote_currency=quote, settlement_currency=economics.currency, fixed_rate=economics.price_scale,
                       source="contract economics price_scale")
