"""Monetary and non-monetary payoff definitions of a forward.

Resolution never re-implements a formula: the commercial price and any
financial settlement reference are Payoffs expressions stored on the pricing
terms, and these definitions point at the same expressions. A physical
forward also carries a non-monetary payoff, the commodity transfer.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffDefinition:
    """``monetary`` payoffs reference a Payoffs expression; non-monetary ones a commodity transfer.

    ``sign`` is +1 when the selected side receives the payoff, -1 when it pays
    or delivers it.
    """

    role: str
    monetary: bool
    sign: int
    expression: object = None
    currency: str | None = None
    quotation_unit: str | None = None
    commodity_id: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None


def payoff_references(contract) -> tuple[tuple[str, object], ...]:
    """``(role, expression)`` pairs: ``price`` and, for cash settlement, ``settlement_reference``."""
    references = []
    for role, terms in (("price", contract.instrument.pricing_terms), ("settlement_reference",
                                                                       contract.settlement_reference)):
        if terms is None:
            continue
        expression = terms.parameters.get("spot_expression")
        if expression is not None:
            references.append((role, expression))
    return tuple(references)


def payoff_definitions(contract, *, quantity: Decimal | None = None) -> tuple[PayoffDefinition, ...]:
    """The forward's payoffs from the selected side.

    A physical purchase pays the price and receives the commodity; a
    cash-settled long receives the settlement reference and pays the agreed
    price. ``quantity`` is the determined quantity, when known.
    """
    instrument, sign = contract.instrument, contract.direction.sign
    unit = instrument.get_quantity_definition().unit
    result = []
    for role, terms in (("price", instrument.pricing_terms), ("settlement_reference", contract.settlement_reference)):
        if terms is None:
            continue
        receives = role == "settlement_reference"
        result.append(PayoffDefinition(
            role=role, monetary=True, sign=sign if receives else -sign,
            expression=terms.parameters.get("spot_expression") or terms.fixed_price, currency=terms.currency,
            quotation_unit=terms.quotation_unit, quantity=quantity, unit=unit))
    if not contract.financial:
        result.append(PayoffDefinition(role="commodity_transfer", monetary=False, sign=sign,
                                       commodity_id=instrument.commodity.commodity_id, quantity=quantity, unit=unit))
    return tuple(result)


__all__ = ["PayoffDefinition", "payoff_definitions", "payoff_references"]
