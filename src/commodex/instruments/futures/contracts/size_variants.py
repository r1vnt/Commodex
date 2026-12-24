"""Mini and micro futures: smaller contracts with a declared conversion ratio.

A size variant is its own product with its own contract size, but it declares
exactly how it relates to its standard ("parent") contract: ``ratio`` is the
variant's size divided by the parent's (``0.1`` for a micro contract one
tenth the size). The ratio is checked against both contract sizes, so
position aggregation and limit checks can convert variant contracts into
standard equivalents exactly.

Most size variants are cash settled against the same-month standard
contract; :func:`size_variant_of` builds that by default, pinning each
listed maturity to its parent contract.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import ClassVar

from ..base import FuturesProduct
from ..enums import (
    ContractSizeClass,
    ContractVariant,
    FinalPriceSource,
    FinalSettlementStyle,
)
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesContractError,
    InvalidFuturesQuantityError,
)
from ..identifiers import ProductId
from ..terms import ContractVariantTerms, FinalPriceTerms, FuturesSettlementTerms
from ..types import exact_decimal
from .cash_settled import CashSettlementRules

__all__ = ["SizeVariantRules", "size_variant_of"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SizeVariantRules(ContractVariantTerms):
    """How a mini or micro contract relates to its standard contract.

    ``parent_contract_size`` and ``parent_size_unit`` are declared so the
    ratio can be checked without loading the parent. ``fungible`` says
    whether the exchange offsets variant and standard positions against each
    other (rare; most variants are separate contracts).
    """

    variant: ClassVar[ContractVariant] = ContractVariant.SIZE_VARIANT

    parent_product: ProductId
    ratio: Decimal
    parent_contract_size: Decimal
    parent_size_unit: str
    fungible: bool = False

    def __post_init__(self):
        object.__setattr__(self, "parent_product", ProductId(self.parent_product))
        ratio = exact_decimal(self.ratio, "ratio", positive=True, allow_zero=False)
        if ratio >= 1:
            raise FuturesValidationError("A mini or micro contract is smaller than its parent (ratio below 1)")
        object.__setattr__(self, "ratio", ratio)
        object.__setattr__(self, "parent_contract_size", exact_decimal(
            self.parent_contract_size, "parent_contract_size", positive=True, allow_zero=False))
        if not isinstance(self.parent_size_unit, str) or not self.parent_size_unit.strip():
            raise FuturesValidationError("parent_size_unit is required")

    def _check(self, owner_id, economics) -> None:
        if economics.size_class is ContractSizeClass.STANDARD:
            raise InvalidFuturesContractError("A size variant is a mini or micro contract")
        if owner_id == self.parent_product:
            raise InvalidFuturesContractError("A size variant is a different product from its parent")
        if economics.size_unit != self.parent_size_unit:
            raise InvalidFuturesContractError(
                f"The variant is sized in {economics.size_unit}, its parent in {self.parent_size_unit}")
        expected = self.parent_contract_size * self.ratio
        if economics.contract_size != expected:
            raise InvalidFuturesContractError(
                f"Contract size {economics.contract_size} is not {self.ratio} × {self.parent_contract_size} "
                f"= {expected} {self.parent_size_unit}")

    def check_product(self, product) -> None:
        self._check(product.product_id, product.economics)

    def check(self, instrument) -> None:
        self._check(instrument.product_id, instrument.economics)

    def standard_equivalent(self, contracts: int) -> Decimal:
        """``contracts`` variant contracts in standard contracts (exact; may be fractional)."""
        if type(contracts) is not int:
            raise InvalidFuturesQuantityError("Contracts are a whole number")
        return self.ratio * contracts

    def variant_contracts_for(self, standard_contracts: int) -> int:
        """Variant contracts equal to ``standard_contracts`` standard contracts."""
        if type(standard_contracts) is not int:
            raise InvalidFuturesQuantityError("Contracts are a whole number")
        count = Decimal(standard_contracts) / self.ratio
        if count != count.to_integral_value():
            raise InvalidFuturesQuantityError(
                f"{standard_contracts} standard contracts are not a whole number of variant contracts")
        return int(count)


def size_variant_of(parent: FuturesProduct, *, product_id, ratio, size_class: ContractSizeClass,
                    specification, tick_size=None, settle_against_parent: bool = True, **product_terms
                    ) -> FuturesProduct:
    """A mini or micro product derived from the standard ``parent`` product.

    The variant keeps the parent's quotation, currency and price scale, with
    its size scaled by ``ratio``. By default it is cash settled against the
    same-month parent contract's final settlement price (each listed
    maturity pins its parent). With ``settle_against_parent=False`` it
    inherits the parent's own settlement and delivery terms.
    """
    if not isinstance(parent, FuturesProduct):
        raise FuturesValidationError("Derive a size variant from a FuturesProduct")
    ratio = exact_decimal(ratio, "ratio", positive=True, allow_zero=False)
    if ContractSizeClass(size_class) is ContractSizeClass.STANDARD:
        raise FuturesValidationError("A size variant is a mini or micro contract")
    base = parent.economics
    economics = replace(base.with_contract_size(base.contract_size * ratio), size_class=size_class,
                        tick_size=base.tick_size if tick_size is None else tick_size, tick_value=None)
    rules = SizeVariantRules(parent_product=parent.product_id, ratio=ratio,
                             parent_contract_size=base.contract_size, parent_size_unit=base.size_unit)
    inherited = {"commodity": parent.commodity, "market_reference": parent.market_reference,
                 "conventions": parent.conventions, "maturity_type": parent.maturity_type,
                 "listing_cycle_id": parent.listing_cycle_id, "price_limits": parent.price_limits}
    if settle_against_parent:
        settlement = FuturesSettlementTerms(
            final_settlement=FinalSettlementStyle.CASH,
            final_price=FinalPriceTerms(source=FinalPriceSource.EXCHANGE_SETTLEMENT,
                                        description=f"final settlement of {parent.product_id}"),
            variation=parent.settlement_terms.variation,
            settlement_currency=parent.settlement_terms.settlement_currency,
            calendar_reference=parent.settlement_terms.calendar_reference)
        variants = (rules, CashSettlementRules(reference_product=parent.product_id))
        delivery = None
    else:
        settlement, delivery = parent.settlement_terms, parent.delivery_terms
        variants = (rules, *(v for v in parent.variants if v.variant is not ContractVariant.SIZE_VARIANT))
    terms = {**inherited, "delivery_terms": delivery, **product_terms}
    return FuturesProduct(product_id=product_id, specification=specification, economics=economics,
                          settlement_terms=settlement, variants=variants, **terms)
