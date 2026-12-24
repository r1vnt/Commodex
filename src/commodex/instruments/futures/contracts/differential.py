"""Differential futures: a contract quoted as a spread to a benchmark.

The quoted price is the differential itself (location, grade, time or
pricing-method basis), so it is routinely negative: these contracts must allow
negative prices, and a price floor at or above zero is refused. The benchmark
is an index, or another future pinned per maturity.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import ClassVar

from ..base import FuturesProduct, replace_variant
from ..enums import (
    ContractVariant,
    DifferentialBasis,
    FinalPriceSource,
    FinalSettlementStyle,
    PinnedPrice,
)
from ..exceptions import FuturesValidationError, InvalidFuturesContractError
from ..identifiers import InstrumentId, ProductId
from ..references import BenchmarkReference, PinnedFuturesReference
from ..terms import ContractVariantTerms, FinalPriceTerms, FuturesSettlementTerms
from ..types import exact_decimal

__all__ = ["DifferentialRules", "differential_product"]


@dataclass(frozen=True, slots=True, kw_only=True)
class DifferentialRules(ContractVariantTerms):
    """What a differential contract is quoted against.

    Exactly one benchmark: ``benchmark`` (an index or assessed price),
    ``benchmark_product`` (product level; each maturity pins the same
    maturity of that future) or ``benchmark_future`` (the pinned contract on a
    listed maturity). ``basis`` says what the spread is for.
    """

    variant: ClassVar[ContractVariant] = ContractVariant.DIFFERENTIAL

    basis: DifferentialBasis
    benchmark: BenchmarkReference | None = None
    benchmark_product: ProductId | None = None
    benchmark_future: PinnedFuturesReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "basis", DifferentialBasis(self.basis))
        if self.benchmark_product is not None:
            object.__setattr__(self, "benchmark_product", ProductId(self.benchmark_product))
        if self.benchmark is not None and not isinstance(self.benchmark, BenchmarkReference):
            raise FuturesValidationError("benchmark is a BenchmarkReference")
        if self.benchmark_future is not None and not isinstance(self.benchmark_future, PinnedFuturesReference):
            raise FuturesValidationError("benchmark_future is a PinnedFuturesReference")
        if self.benchmark is not None and (self.benchmark_product or self.benchmark_future):
            raise FuturesValidationError("A differential has one benchmark: an index or a future")
        if self.benchmark is None and self.benchmark_product is None and self.benchmark_future is None:
            raise FuturesValidationError("Name the benchmark the differential is quoted against")
        if self.benchmark_future is not None and self.benchmark_product is not None \
                and self.benchmark_future.product_id != self.benchmark_product:
            raise FuturesValidationError("The pinned benchmark contract is in a different product")

    def check_product(self, product) -> None:
        _check_negative_allowed(product.price_limits)
        if self.benchmark_future is not None:
            raise InvalidFuturesContractError(
                "A product cannot pin one benchmark contract for every maturity; give benchmark_product")

    def check(self, instrument) -> None:
        _check_negative_allowed(instrument.price_limits)
        if self.benchmark_product is not None and self.benchmark_future is None:
            raise InvalidFuturesContractError(
                f"{instrument.instrument_id} is quoted against {self.benchmark_product}: pin the listed contract")
        if self.benchmark_future is not None and self.benchmark_future.instrument_id == instrument.instrument_id:
            raise InvalidFuturesContractError("A differential cannot be quoted against itself")

    def specialise(self, product, maturity, terms: dict) -> dict:
        if self.benchmark_product is None or self.benchmark_future is not None:
            return terms
        pin = PinnedFuturesReference(
            instrument_id=InstrumentId(f"{self.benchmark_product}-{maturity.name}"),
            product_id=self.benchmark_product, maturity=maturity.name, contract_month=maturity.contract_month,
            price=PinnedPrice.DAILY_SETTLEMENT)
        return replace_variant(terms, self, replace(self, benchmark_future=pin))

    def pinned_to(self, instrument) -> DifferentialRules:
        pin = PinnedFuturesReference.to(instrument, price=PinnedPrice.DAILY_SETTLEMENT)
        return replace(self, benchmark_product=pin.product_id, benchmark_future=pin)

    @staticmethod
    def outright_price(differential, benchmark_price) -> Decimal:
        """The outright price implied by a differential and the benchmark price."""
        return exact_decimal(benchmark_price, "benchmark_price") + exact_decimal(differential, "differential")

    @staticmethod
    def differential(outright_price, benchmark_price) -> Decimal:
        """The differential implied by an outright price and the benchmark price (may be negative)."""
        return exact_decimal(outright_price, "outright_price") - exact_decimal(benchmark_price, "benchmark_price")


def _check_negative_allowed(price_limits) -> None:
    if price_limits is not None and price_limits.floor is not None and price_limits.floor >= 0:
        raise InvalidFuturesContractError(
            f"A differential contract allows negative prices; the price floor {price_limits.floor} bars them")


def differential_product(*, product_id, specification, commodity, market_reference, economics,
                         basis: DifferentialBasis, final_price: FinalPriceTerms, benchmark: BenchmarkReference | None = None,
                         benchmark_product: ProductId | str | None = None,
                         final_settlement: FinalSettlementStyle = FinalSettlementStyle.CASH,
                         settlement_options: dict | None = None, extra_variants=(), **product_terms) -> FuturesProduct:
    """A differential product, usually cash settled against the final differential.

    ``final_price`` says how the final differential is determined (an index
    of the spread, or the average of daily differentials).
    """
    if final_price.source is FinalPriceSource.AUCTION:
        raise FuturesValidationError("A differential's final price is a fixing, an average or exchange settlement")
    settlement = FuturesSettlementTerms(final_settlement=final_settlement, final_price=final_price,
                                        **(settlement_options or {}))
    rules = DifferentialRules(basis=basis, benchmark=benchmark, benchmark_product=benchmark_product)
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement,
                          variants=(rules, *extra_variants), **product_terms)
