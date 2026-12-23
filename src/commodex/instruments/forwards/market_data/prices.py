"""Contractual and market price concepts, kept apart (section 25.2).

=====================  ==================================================
``contract_price``     Agreed contractual price
``execution_price``    Price at which the transaction was executed
``market_forward_price``  Current price of a comparable forward
``settlement_fixing``  Applicable contractual settlement reference
``provisional_price``  Temporary contractual invoice price
``final_price``        Final determined contractual price
=====================  ==================================================

A market price is attached with :meth:`ForwardPrices.with_market_price`,
which returns a new record; the contract and its pricing terms are never
changed by it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ..exceptions import ForwardValidationError
from ..results.diagnostics import ComponentStatus


def _price(value, name):
    return None if value is None else _exact_decimal(value, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardPrices:
    instrument_id: str
    currency: str | None
    quotation_unit: str | None
    contract_price: Decimal | None = None
    execution_price: Decimal | None = None
    market_forward_price: Decimal | None = None
    market_price_as_of: datetime | None = None
    market_price_source: str | None = None
    settlement_fixing: Decimal | None = None
    provisional_price: Decimal | None = None
    final_price: Decimal | None = None

    def __post_init__(self):
        for name in ("contract_price", "execution_price", "market_forward_price", "settlement_fixing",
                     "provisional_price", "final_price"):
            object.__setattr__(self, name, _price(getattr(self, name), name))
        if self.provisional_price is not None and self.final_price is not None:
            raise ForwardValidationError("A price cannot be both provisional and final")
        if self.market_forward_price is not None and self.market_price_as_of is None:
            raise ForwardValidationError("A market forward price needs the time it was observed")

    def with_market_price(self, price, *, as_of: datetime, source: str | None = None) -> ForwardPrices:
        """A new record carrying a market forward price; the contractual prices are unchanged."""
        return replace(self, market_forward_price=price, market_price_as_of=as_of, market_price_source=source)


def forward_prices(resolution, *, execution_price=None, trade=None) -> ForwardPrices:
    """The contractual price concepts of a resolved forward.

    ``execution_price`` (or a ``trade`` carrying one) is the executed price.
    A price determined under provisional pricing is a provisional price, never
    a final one; a final price needs fully resolved pricing.
    """
    if trade is not None:
        if execution_price is not None and trade.execution_price not in (None, _price(execution_price, "e")):
            raise ForwardValidationError("Execution price disagrees with the trade record")
        execution_price = trade.execution_price if execution_price is None else execution_price
    pricing = resolution.pricing
    terms = resolution.contract.instrument.pricing_terms
    determined = pricing.unit_price
    provisional = determined if pricing.provisional else None
    final = determined if (not pricing.provisional and pricing.status is ComponentStatus.RESOLVED) else None
    return ForwardPrices(
        instrument_id=resolution.instrument_id, currency=pricing.currency, quotation_unit=pricing.quotation_unit,
        contract_price=terms.fixed_price if terms.fixed_price is not None else final,
        execution_price=execution_price, settlement_fixing=pricing.settlement_price,
        provisional_price=provisional, final_price=final,
    )


__all__ = ["ForwardPrices", "forward_prices"]
