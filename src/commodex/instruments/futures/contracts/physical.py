"""Physically delivered futures: delivery through tender and assignment.

A short holding open after the last trading day tenders delivery; the
clearing house assigns each tender to a long holding under the product's
published assignment method. This module states those rules on the contract.
The tender, assignment and invoicing records themselves belong to
``futures.delivery``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise
from typing import ClassVar

from ....core.calendar.lifecycle.enums import ContractEventType
from ..base import FuturesProduct
from ..enums import (
    AssignmentMethod,
    ContractVariant,
    FinalPriceSource,
    FinalSettlementStyle,
)
from ..exceptions import InvalidFuturesContractError, InvalidFuturesQuantityError
from ..terms import (
    ContractVariantTerms,
    FinalPriceTerms,
    FuturesDeliveryTerms,
    FuturesSettlementTerms,
)

__all__ = ["PhysicalDeliveryRules", "physical_product"]

#: Delivery events that always fall in this order (first notice day is left out: exchanges place it
#: before or after the intention day under their own rules).
_NOTICE_ORDER = (ContractEventType.DEL_INTENT, ContractEventType.DEL_ASSIGN, ContractEventType.DEL_END)


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalDeliveryRules(ContractVariantTerms):
    """Tender and assignment rules of a physically delivered contract.

    ``delivery_unit`` is the number of contracts one delivery covers (1 for
    most products; several where one warrant or cargo spans many contracts).
    ``notice_events`` are the lifecycle events the delivery runs on; the
    lifecycle may not publish all of them yet, which :meth:`missing_notices`
    reports rather than treating the contract as invalid. ``retender`` allows
    a long who receives a tender to pass it on, where the rules permit.
    """

    variant: ClassVar[ContractVariant] = ContractVariant.PHYSICAL
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset({ContractVariant.CASH_SETTLED})

    assignment_method: AssignmentMethod
    delivery_unit: int = 1
    notice_events: tuple[ContractEventType, ...] = (ContractEventType.DEL_INTENT, ContractEventType.DEL_ASSIGN)
    retender: bool = False
    notes: tuple[str, ...] = field(default=())

    def __post_init__(self):
        object.__setattr__(self, "assignment_method", AssignmentMethod(self.assignment_method))
        if type(self.delivery_unit) is not int or self.delivery_unit <= 0:
            raise InvalidFuturesContractError("A delivery unit is a positive whole number of contracts")
        events = tuple(ContractEventType(e) for e in self.notice_events)
        if len(set(events)) != len(events):
            raise InvalidFuturesContractError("Each notice event is listed once")
        object.__setattr__(self, "notice_events", events)
        object.__setattr__(self, "notes", tuple(self.notes))

    def check_product(self, product) -> None:
        _check_deliverable(product.settlement_terms, product.delivery_terms)

    def check(self, instrument) -> None:
        _check_deliverable(instrument.settlement_terms, instrument.delivery_terms)
        dates = [(event, instrument.event_date(event)) for event in _NOTICE_ORDER]
        known = [(event, day) for event, day in dates if day is not None]
        for (first, a), (second, b) in pairwise(known):
            if b < a:
                raise InvalidFuturesContractError(f"{second.value} on {b} falls before {first.value} on {a}")

    def missing_notices(self, instrument) -> tuple[ContractEventType, ...]:
        """Notice events the rules need that the contract's lifecycle does not yet date."""
        return tuple(e for e in self.notice_events if instrument.event_date(e) is None)

    def tendering_side(self, instrument) -> str:
        """``seller``, ``buyer`` or ``either``: who starts delivery under the delivery terms."""
        return instrument.delivery_terms.tender_by

    def delivery_units(self, contracts: int) -> int:
        """Deliveries for ``contracts`` contracts; contracts must fill whole delivery units."""
        if type(contracts) is not int or contracts < 0:
            raise InvalidFuturesQuantityError("Contracts are a non-negative whole number")
        units, rest = divmod(contracts, self.delivery_unit)
        if rest:
            raise InvalidFuturesQuantityError(
                f"{contracts} contracts do not fill whole delivery units of {self.delivery_unit}")
        return units


def _check_deliverable(settlement: FuturesSettlementTerms, delivery) -> None:
    if not settlement.deliverable:
        raise InvalidFuturesContractError("A physically delivered contract has physical or elective final settlement")
    if delivery is None:
        raise InvalidFuturesContractError("A physically delivered contract has delivery terms")


def physical_product(*, product_id, specification, commodity, market_reference, economics,
                     delivery_terms: FuturesDeliveryTerms, assignment_method: AssignmentMethod,
                     final_price: FinalPriceTerms | None = None, elective_default: FinalSettlementStyle | None = None,
                     delivery_unit: int = 1, settlement_options: dict | None = None,
                     extra_variants=(), **product_terms) -> FuturesProduct:
    """A physically delivered product.

    ``final_price`` defaults to the exchange's own final settlement price,
    which is the invoice price of delivery. Give ``elective_default`` to make
    final settlement elective (physical or cash, with that default).
    ``settlement_options`` passes further FuturesSettlementTerms fields.
    """
    settlement = FuturesSettlementTerms(
        final_settlement=FinalSettlementStyle.ELECTIVE if elective_default else FinalSettlementStyle.PHYSICAL,
        final_price=final_price or FinalPriceTerms(source=FinalPriceSource.EXCHANGE_SETTLEMENT),
        elective_default=elective_default, **(settlement_options or {}))
    rules = PhysicalDeliveryRules(assignment_method=assignment_method, delivery_unit=delivery_unit)
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement,
                          delivery_terms=delivery_terms, variants=(rules, *extra_variants), **product_terms)
