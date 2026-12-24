"""Cash-settled futures: final settlement against an exchange or index price.

A contract settling against its own exchange settlement price, or an index,
needs nothing beyond its final price terms. A contract settling against
*another* future (a micro contract against the standard one, a regional
contract against the benchmark) stores a :class:`PinnedFuturesReference` to
that exact listed contract. A product states the rule ("the same maturity of
product X"); each listed maturity pins its own reference contract when it is
created, and never follows whichever contract is at the front.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar

from ..base import FuturesProduct, replace_variant
from ..enums import ContractVariant, FinalPriceSource, FinalSettlementStyle, PinnedPrice
from ..exceptions import InvalidFuturesContractError
from ..identifiers import InstrumentId, ProductId
from ..references import PinnedFuturesReference
from ..terms import ContractVariantTerms, FinalPriceTerms, FuturesSettlementTerms

__all__ = ["CashSettlementRules", "cash_settled_product"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CashSettlementRules(ContractVariantTerms):
    """How a cash-settled contract takes its final price.

    ``reference_product`` (product level) settles each maturity against the
    same maturity of that product; ``settles_against`` (listed contract) is
    the pinned contract itself. ``reference_price`` says which of its prices
    is used: its final settlement (the default) or its daily settlement on
    this contract's last trading day.
    """

    variant: ClassVar[ContractVariant] = ContractVariant.CASH_SETTLED
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset({ContractVariant.PHYSICAL})

    reference_product: ProductId | None = None
    settles_against: PinnedFuturesReference | None = None
    reference_price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT

    def __post_init__(self):
        if self.reference_product is not None:
            object.__setattr__(self, "reference_product", ProductId(self.reference_product))
        object.__setattr__(self, "reference_price", PinnedPrice(self.reference_price))
        if self.settles_against is not None:
            if not isinstance(self.settles_against, PinnedFuturesReference):
                raise InvalidFuturesContractError("settles_against is a PinnedFuturesReference")
            if self.reference_product is not None and self.settles_against.product_id != self.reference_product:
                raise InvalidFuturesContractError(
                    f"The pinned contract is in {self.settles_against.product_id}, not {self.reference_product}")
            if self.settles_against.price is not self.reference_price:
                raise InvalidFuturesContractError("The pinned reference uses a different price from the rules")

    @property
    def references_future(self) -> bool:
        return self.reference_product is not None or self.settles_against is not None

    def pinned_to(self, instrument) -> CashSettlementRules:
        """These rules pinned to the listed ``instrument``."""
        pin = PinnedFuturesReference.to(instrument, price=self.reference_price)
        return replace(self, reference_product=self.reference_product or pin.product_id, settles_against=pin)

    def check_product(self, product) -> None:
        _check_cash(product.settlement_terms, self)
        if self.settles_against is not None:
            raise InvalidFuturesContractError(
                "A product cannot pin one reference contract for every maturity; give reference_product")
        if self.reference_product == product.product_id:
            raise InvalidFuturesContractError("A product settling on its own price needs no reference product")

    def check(self, instrument) -> None:
        _check_cash(instrument.settlement_terms, self)
        if self.reference_product is not None and self.settles_against is None:
            raise InvalidFuturesContractError(
                f"{instrument.instrument_id} settles against {self.reference_product}: pin the listed contract")
        pin = self.settles_against
        if pin is None:
            return
        if pin.instrument_id == instrument.instrument_id:
            raise InvalidFuturesContractError("A contract cannot settle against itself as a reference")
        month = instrument.maturity.contract_month
        if self.reference_product is not None and pin.contract_month is not None and month is not None \
                and pin.contract_month != month:
            raise InvalidFuturesContractError(
                f"{instrument.instrument_id} is pinned to {pin.instrument_id}, a different contract month")

    def specialise(self, product, maturity, terms: dict) -> dict:
        if self.reference_product is None or self.settles_against is not None:
            return terms
        pin = PinnedFuturesReference(
            instrument_id=InstrumentId(f"{self.reference_product}-{maturity.name}"),
            product_id=self.reference_product, maturity=maturity.name, contract_month=maturity.contract_month,
            price=self.reference_price)
        return replace_variant(terms, self, replace(self, settles_against=pin))


def _check_cash(settlement: FuturesSettlementTerms, rules: CashSettlementRules) -> None:
    if settlement.final_settlement is not FinalSettlementStyle.CASH:
        raise InvalidFuturesContractError("A cash-settled contract has cash final settlement")
    source = settlement.final_price.source
    if rules.references_future and source is not FinalPriceSource.EXCHANGE_SETTLEMENT:
        raise InvalidFuturesContractError(
            "A contract settling against another future takes that contract's exchange settlement price")


def cash_settled_product(*, product_id, specification, commodity, market_reference, economics,
                         final_price: FinalPriceTerms | None = None, reference_product: ProductId | str | None = None,
                         reference_price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT,
                         settlement_options: dict | None = None, extra_variants=(), **product_terms) -> FuturesProduct:
    """A cash-settled product.

    Give ``final_price`` for an index fixing (or another source), or
    ``reference_product`` to settle each maturity against the same maturity
    of another future. Without either it settles on its own exchange
    settlement price.
    """
    final_price = final_price or FinalPriceTerms(source=FinalPriceSource.EXCHANGE_SETTLEMENT,
                                                 description=f"final settlement of {reference_product}"
                                                 if reference_product else "")
    settlement = FuturesSettlementTerms(final_settlement=FinalSettlementStyle.CASH, final_price=final_price,
                                        **(settlement_options or {}))
    rules = CashSettlementRules(reference_product=reference_product, reference_price=reference_price)
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement,
                          variants=(rules, *extra_variants), **product_terms)
