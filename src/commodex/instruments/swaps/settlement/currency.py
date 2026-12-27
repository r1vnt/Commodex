"""Settlement currency: how each leg's amount reaches the currency it is paid in.

======================  ==========================================================
Single currency         no conversion
Converted               converted at an observed FX fixing
Quanto                  converted at a rate fixed in the contract
Cross-currency          each leg paid in its own currency
Daily conversion        each price converted at that day's rate before averaging
======================  ==========================================================

Price-currency to payment-currency conversion happens inside the leg
(:mod:`..legs.base`). A swap that settles every leg in one
``settlement_currency`` converts each leg's payment amount here, at the FX
fixing for the payment date, and records the rate it used.

Cross-currency commodity swaps exchange no principal. A principal exchange
must be an explicit term (``SwapSettlementTerms.principal_exchanges``).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.calendar import business_days as bd
from ..enums import FxApplication, FxConversionKind
from ..exceptions import InvalidSwapTermsError
from ..legs.base import LegInputs, LegPeriodAmount

__all__ = [
    "CurrencyArrangement",
    "SettlementAmount",
    "currency_arrangements",
    "principal_payments",
    "to_settlement_currency",
]


class CurrencyArrangement(StrEnum):
    SINGLE = "single_currency"
    CONVERTED = "converted"
    QUANTO = "quanto"
    CROSS_CURRENCY = "cross_currency"
    DAILY_CONVERSION = "daily_conversion"


def _leg_arrangement(instrument, leg) -> CurrencyArrangement:
    if not leg.converted:
        return CurrencyArrangement.SINGLE
    fx = instrument.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
    if fx.kind is FxConversionKind.QUANTO_FIXED:
        return CurrencyArrangement.QUANTO
    if fx.application is FxApplication.DAILY_FIXING and leg.price_rule.observed:
        return CurrencyArrangement.DAILY_CONVERSION
    return CurrencyArrangement.CONVERTED


def currency_arrangements(instrument) -> dict[str, CurrencyArrangement]:
    """Each leg's currency arrangement, plus ``"swap"``: cross-currency when the legs pay different currencies."""
    out = {str(leg.leg_id): _leg_arrangement(instrument, leg) for leg in instrument.legs}
    currencies = {str(leg.payment_currency) for leg in instrument.legs}
    target = instrument.settlement_terms.settlement_currency
    if target is None and len(currencies) > 1:
        out["swap"] = CurrencyArrangement.CROSS_CURRENCY
    elif target is not None and currencies != {str(target)}:
        out["swap"] = CurrencyArrangement.CONVERTED
    else:
        out["swap"] = CurrencyArrangement.SINGLE
    return out


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementAmount:
    """A leg amount restated in the swap's settlement currency, with the rate that did it."""

    amount: Decimal | None  # signed like the leg amount; None until known
    unrounded: Decimal | None
    currency: str
    rate: Decimal | None  # settlement currency per one payment-currency unit; None when no conversion
    basis: str
    missing: tuple[str, ...] = ()


def to_settlement_currency(instrument, amount: LegPeriodAmount, inputs: LegInputs | None = None
                           ) -> SettlementAmount:
    """``amount`` in the swap's settlement currency (unchanged when the swap has none, or it already matches)."""
    target = instrument.settlement_terms.settlement_currency
    source = str(amount.currency)
    if target is None or str(target) == source:
        return SettlementAmount(amount=amount.amount, unrounded=amount.unrounded_amount, currency=source, rate=None,
                                basis="no conversion")
    fx = instrument.settlement_terms.fx_for(source, target)
    if fx is None:
        raise InvalidSwapTermsError(f"No conversion from {source} to the settlement currency {target}")
    inputs = inputs or LegInputs()
    if fx.kind is FxConversionKind.QUANTO_FIXED:
        quoted, basis = fx.fixed_rate, "contractual fixed rate"
    else:
        day = (bd.add_business_days(amount.payment_date, -fx.fixing_offset_days, inputs.payment_calendar)
               if fx.fixing_offset_days else amount.payment_date)
        quoted = inputs.fx_rates.get(f"{fx.base}/{fx.quote}", {}).get(day)
        basis = f"{fx.fixing_source} {fx.base}/{fx.quote} on {day.isoformat()}"
        if quoted is None:
            return SettlementAmount(amount=None, unrounded=None, currency=str(target), rate=None, basis=basis,
                                    missing=(f"fx:{fx.base}/{fx.quote}@{day.isoformat()}",))
    rate = quoted if source == str(fx.base) else Decimal(1) / quoted
    if amount.unrounded_amount is None:
        return SettlementAmount(amount=None, unrounded=None, currency=str(target), rate=rate, basis=basis,
                                missing=amount.missing)
    unrounded = amount.unrounded_amount * rate
    leg = instrument.leg(amount.leg_id)
    return SettlementAmount(amount=leg.rounding.round_amount(unrounded, str(target)), unrounded=unrounded,
                            currency=str(target), rate=rate, basis=basis)


def principal_payments(instrument):
    """The swap's explicit principal exchanges, in payment-date order (none unless stated)."""
    return tuple(sorted(instrument.settlement_terms.principal_exchanges, key=lambda p: (p.payment_date,
                                                                                        p.exchange_id)))
