"""Back-to-back forwards: a purchase and a sale linked by reference, never merged.

The merchant buys on one contract and sells on the other. Each contract keeps
its own counterparty, delivery obligation, pricing, payment dates, credit
arrangement, quality and settlement records. Matching quantities say nothing
about matching timing, quality or netting rights: :func:`differences` lists
every way the two legs diverge, and netting exists only where a package
settlement agreement is supplied.

The contracted commercial margin before other costs, for fixed-price legs in
the same currency and unit, is ``Q_matched x (P_sale - P_purchase)``; with
10,000 t bought at $200/t and sold at $210/t that is $100,000.

A longer chain with intermediaries (producer -> merchant -> trader -> end
buyer) is a :func:`trade_chain`: every intermediary has its own purchase and
sale contract, and :func:`chain_margins` gives each one's contracted margin.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

from ...cashflows.money import Money
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .linked_forwards import ForwardLink, LinkRelation, linked_forwards
from .multi_leg import ForwardStructure, StructureKind, StructureLeg, _require

__all__ = [
    "ContractedMargin",
    "back_to_back",
    "chain_margins",
    "contracted_margin",
    "differences",
    "intermediaries",
    "trade_chain",
]


def back_to_back(structure_id: str, purchase: StructureLeg, sale: StructureLeg, *, link_reference: str,
                 **options) -> ForwardStructure:
    _require(isinstance(purchase, StructureLeg) and isinstance(sale, StructureLeg), "Supply two structure legs")
    _require(purchase.direction == "buy" and sale.direction == "sell",
             "Back-to-back is a purchase leg and a sale leg")
    _require(purchase.buyer == sale.seller, "The same merchant buys on one leg and sells on the other")
    purchase = purchase if purchase.role != "leg" else _role(purchase, "purchase")
    sale = sale if sale.role != "leg" else _role(sale, "sale")
    link = ForwardLink(link_id=f"{structure_id}:link", from_leg=purchase.leg_id, to_leg=sale.leg_id,
                       relation=LinkRelation.BACK_TO_BACK, reference=link_reference)
    return linked_forwards(structure_id, (purchase, sale), (link,), kind=StructureKind.BACK_TO_BACK, **options)


def _role(leg, role):
    from dataclasses import replace

    return replace(leg, role=role)


def _pair(structure: ForwardStructure):
    if structure.kind is not StructureKind.BACK_TO_BACK:
        raise ForwardValidationError("Expected a back-to-back structure")
    purchase = next(leg for leg in structure.legs if leg.direction == "buy")
    sale = next(leg for leg in structure.legs if leg.direction == "sell")
    return purchase, sale


def differences(structure: ForwardStructure) -> dict[str, tuple]:
    """Every attribute on which the purchase and sale differ: ``{name: (purchase, sale)}``."""
    purchase, sale = _pair(structure)
    unit = structure.common_unit or purchase.unit
    checks = {
        "counterparty": (purchase.seller, sale.buyer),
        "quantity": (purchase.quantity_in(unit), sale.quantity_in(unit)),
        "delivery_period": (purchase.delivery_period, sale.delivery_period),
        "location": (purchase.location, sale.location),
        "grade": (purchase.grade, sale.grade),
        "specification": (purchase.specification_id, sale.specification_id),
        "commodity": (purchase.commodity_id, sale.commodity_id),
        "payment_dates": (purchase.instrument.periods.payment_dates, sale.instrument.periods.payment_dates),
        "credit_arrangement": (purchase.credit_reference, sale.credit_reference),
        "pricing": (purchase.instrument.pricing_terms, sale.instrument.pricing_terms),
    }
    differ = {name: pair for name, pair in checks.items() if pair[0] != pair[1]}
    if structure.package_settlement is None:
        differ["netting"] = ("none agreed", "none agreed")
    return differ


@dataclass(frozen=True, slots=True)
class ContractedMargin:
    """``amount`` is ``None`` when the margin cannot be stated from the contracts alone; ``reason`` says why."""

    matched_quantity: QuantityAmount
    amount: Money | None
    reason: str = ""


def contracted_margin(structure: ForwardStructure) -> ContractedMargin:
    """Contracted commercial margin on the matched quantity, before freight, financing and other costs."""
    purchase, sale = _pair(structure)
    return _margin(purchase, sale, structure.common_unit or purchase.unit)


def _margin(purchase: StructureLeg, sale: StructureLeg, unit: str) -> ContractedMargin:
    bought, sold = purchase.quantity_in(unit), sale.quantity_in(unit)
    matched = bought if bought.magnitude <= sold.magnitude else sold
    buy_terms, sell_terms = purchase.instrument.pricing_terms, sale.instrument.pricing_terms
    if buy_terms.fixed_price is None or sell_terms.fixed_price is None:
        return ContractedMargin(matched, None, "a leg is not fixed-price; the margin depends on future prices")
    if buy_terms.currency != sell_terms.currency:
        return ContractedMargin(matched, None, "the legs are priced in different currencies")
    for leg, terms in ((purchase, buy_terms), (sale, sell_terms)):
        if terms.quotation_unit != f"{terms.currency}/{unit}":
            return ContractedMargin(matched, None, f"leg {leg.leg_id} is quoted per another unit")
    amount = matched.magnitude * (sell_terms.fixed_price - buy_terms.fixed_price)
    return ContractedMargin(matched, Money(amount=amount, currency=buy_terms.currency))


# --------------------------------------------------------------------------- chains with intermediaries


def trade_chain(structure_id: str, legs, *, link_reference: str, **options) -> ForwardStructure:
    """Contracts passing the same cargo down a chain: producer -> intermediaries -> end buyer.

    ``legs`` run from the first seller to the last buyer, and each leg's buyer
    is the next leg's seller. Every intermediary therefore has its own purchase
    and its own sale, and each contract keeps its own parties and terms. The
    contracts are linked in order; linking them creates no netting rights.
    """
    legs = tuple(legs)
    _require(len(legs) >= 2 and all(isinstance(leg, StructureLeg) for leg in legs),
             "A chain has at least two contracts")
    for earlier, later in itertools.pairwise(legs):
        _require(earlier.buyer == later.seller,
                 f"{later.leg_id} must be sold by the buyer of {earlier.leg_id}")
    parties = [legs[0].seller, *(leg.buyer for leg in legs)]
    _require(len(set(parties)) == len(parties), "A party appears twice in the chain")
    links = tuple(ForwardLink(link_id=f"{structure_id}:link:{i}", from_leg=a.leg_id, to_leg=b.leg_id,
                              relation=LinkRelation.CHAIN, reference=link_reference)
                  for i, (a, b) in enumerate(itertools.pairwise(legs), 1))
    attributes = dict(options.pop("attributes", {}), chain=tuple(leg.leg_id for leg in legs))
    return linked_forwards(structure_id, legs, links, kind=StructureKind.TRADE_CHAIN, attributes=attributes,
                           **options)


def _chain(structure: ForwardStructure) -> tuple[StructureLeg, ...]:
    if structure.kind is not StructureKind.TRADE_CHAIN:
        raise ForwardValidationError("Expected a trade chain")
    return tuple(structure.leg(key) for key in structure.attributes["chain"])


def intermediaries(structure: ForwardStructure):
    """Each intermediary with its purchase and sale legs: ``(party, purchase, sale)``, in chain order."""
    legs = _chain(structure)
    return tuple((purchase.buyer, purchase, sale) for purchase, sale in itertools.pairwise(legs))


def chain_margins(structure: ForwardStructure) -> dict[str, ContractedMargin]:
    """Each intermediary's contracted margin, keyed by party id."""
    unit = structure.common_unit or _chain(structure)[0].unit
    return {party.party_id: _margin(purchase, sale, unit) for party, purchase, sale in intermediaries(structure)}
