"""Non-deliverable settlement: a price difference calculated in one currency and paid in another."""

from __future__ import annotations

from ..exceptions import ForwardValidationError
from .final import final_settlement
from .multi_currency import CurrencyConversionTerms
from .records import ForwardSettlement

__all__ = ["settle_non_deliverable"]


def settle_non_deliverable(contract, context, *, terms: CurrencyConversionTerms, settlement_id: str, buyer, seller,
                           payment_date=None, fx_fixing=None, **inputs) -> ForwardSettlement:
    """``C_settlement = convert(Q (S_fix - K))`` under ``terms``; the calculated amount is kept.

    Nothing is delivered. A floating fixing that has not been supplied leaves
    the settlement unresolved, naming the fixing it waits for.
    """
    if not isinstance(terms, CurrencyConversionTerms):
        raise ForwardValidationError("Supply the contractual conversion terms")
    if not contract.financial:
        raise ForwardValidationError("Only a financially settled forward can be non-deliverable")
    if terms.settlement_currency != contract.currency.upper():
        raise ForwardValidationError("The conversion must pay in the contract's settlement currency")
    if terms.quotation_currency != contract.instrument.pricing_terms.currency.upper():
        raise ForwardValidationError("The conversion must start from the price's quotation currency")
    return final_settlement(contract, context, settlement_id=settlement_id, buyer=buyer, seller=seller,
                            payment_date=payment_date, conversion=terms, fx_fixing=fx_fixing, **inputs)
