"""Oil and refined product swaps (section 15.1).

Each class wraps a generic swap and checks only what its product needs:

* crude fixed-floating swaps settle on an average of nearby futures (with the
  contract pinned for every fixing day) or of a published assessment;
* crude differentials price a physical benchmark against a futures benchmark;
* short-dated crude differentials use weekly pricing windows and a
  forward-month reference;
* product cracks state their barrels-per-tonne factors and whether common
  pricing applies;
* jet, diesel and fuel oil hedges average a regional assessment and convert
  units with stated factors;
* LPG swaps price propane or butane references on a mass-based volume.

Factors are configuration, stated on the leg that needs them (a floating
rule's ``conversion_factors`` or a processing component's), so settlement
uses the same number the sector check saw.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from ...cashflows.schedules.frequencies import ScheduleFrequency
from ..pricing.futures_based import FuturesPriceRule
from .common import (
    SectorSwap,
    names,
    price_quantity_unit,
    text,
    unit_dimension,
)

__all__ = [
    "CrudeDifferentialSwap",
    "CrudePriceSource",
    "CrudeSwap",
    "LpgProduct",
    "LpgSwap",
    "ProductCrackSwap",
    "RefinedProduct",
    "RefinedProductSwap",
    "ShortDatedDifferentialSwap",
]


class CrudePriceSource(StrEnum):
    NEARBY_FUTURES = "nearby_futures"  # an average of a pinned nearby futures contract
    ASSESSMENT = "assessment"  # an average of a published physical assessment


class RefinedProduct(StrEnum):
    JET = "jet"
    DIESEL = "diesel"
    GASOIL = "gasoil"
    GASOLINE = "gasoline"
    FUEL_OIL = "fuel_oil"
    NAPHTHA = "naphtha"
    OTHER = "other"


class LpgProduct(StrEnum):
    PROPANE = "propane"
    BUTANE = "butane"
    MIXED = "mixed"


@dataclass(frozen=True, slots=True, kw_only=True)
class CrudeSwap(SectorSwap):
    """Crude fixed-floating swap on an average of nearby futures or of an assessment.

    With ``NEARBY_FUTURES`` the ``futures_rule`` must be given: it pins the
    exact contract for every fixing day and states the last-trading-day
    choice. Prices are never read from an adjusted continuous series.
    """

    sector: ClassVar[str] = "oil.crude"

    price_source: CrudePriceSource
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        object.__setattr__(self, "price_source", CrudePriceSource(self.price_source))
        self._require_floating("A crude fixed-floating swap", count=1)
        self._require_averaging("A crude swap")
        if self.price_source is CrudePriceSource.NEARBY_FUTURES:
            if not isinstance(self.futures_rule, FuturesPriceRule):
                self._fail("an average of nearby futures needs a futures rule that pins each day's contract")
            self._require_benchmarks({"futures": self.futures_rule.benchmark_id})
        elif self.futures_rule is not None:
            self._fail("an assessment-priced swap has no futures rule")
        self._require_price_conversion("A crude swap")


@dataclass(frozen=True, slots=True, kw_only=True)
class CrudeDifferentialSwap(SectorSwap):
    """A physical crude benchmark against a futures benchmark, both named."""

    sector: ClassVar[str] = "oil.crude_differential"

    physical_benchmark: str
    futures_benchmark: str
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        physical = text(self.physical_benchmark, "physical_benchmark")
        futures = text(self.futures_benchmark, "futures_benchmark")
        if physical == futures:
            self._fail("the physical and futures benchmarks must differ")
        self._require_benchmarks({"physical": physical, "futures": futures})
        if self.futures_rule is not None and self.futures_rule.benchmark_id != futures:
            self._fail(f"the futures rule pins {self.futures_rule.benchmark_id}, not {futures}")
        self._require_averaging("A crude differential")
        self._require_common_pricing("A crude differential")


@dataclass(frozen=True, slots=True, kw_only=True)
class ShortDatedDifferentialSwap(SectorSwap):
    """A weekly crude differential against a forward-month reference.

    Every floating leg prices in weekly windows; ``forward_month`` says how
    many months ahead the forward reference is (1 for the first forward month).
    """

    sector: ClassVar[str] = "oil.short_dated_differential"

    forward_reference: str
    forward_month: int = 1

    def _check(self) -> None:
        self._require_benchmarks({"forward": text(self.forward_reference, "forward_reference")})
        if not isinstance(self.forward_month, int) or isinstance(self.forward_month, bool) or self.forward_month < 1:
            self._fail("forward_month is a whole number of months ahead, 1 or more")
        self._require_frequency("Short-dated differentials", (ScheduleFrequency.WEEKLY,))
        self._require_averaging("A short-dated differential")
        self._require_common_pricing("A short-dated differential")


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductCrackSwap(SectorSwap):
    """A product crack: every product leg states how it converts, and the common pricing choice is made.

    A product priced per tonne against crude per barrel needs a stated
    barrels-per-tonne factor on that leg (a ``PhysicalFactor`` with its source
    in the component's ``conversion_factors``); the factor depends on the
    grade and is never assumed.
    """

    sector: ClassVar[str] = "oil.product_crack"

    crude_leg: str

    def _check(self) -> None:
        crude = self._legs((text(self.crude_leg, "crude_leg"),))[0]
        if len(self.floating_legs) < 2 or crude not in self.floating_legs:
            self._fail("a crack prices crude against at least one product leg")
        if self.swap.conventions.common_pricing is None:
            self._fail("a crack states whether common pricing applies")
        self._require_averaging("A product crack")
        self._require_price_conversion("A product crack")


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinedProductSwap(SectorSwap):
    """Jet, diesel or fuel oil hedge on a regional assessment's monthly average."""

    sector: ClassVar[str] = "oil.refined_product"

    product: RefinedProduct
    region: str

    def _check(self) -> None:
        object.__setattr__(self, "product", RefinedProduct(self.product))
        text(self.region, "region")
        self._require_floating("A refined product hedge")
        self._require_averaging("A refined product hedge")
        self._require_frequency("A refined product hedge", (ScheduleFrequency.MONTHLY,))
        self._require_price_conversion("A refined product hedge")


@dataclass(frozen=True, slots=True, kw_only=True)
class LpgSwap(SectorSwap):
    """Propane, butane or mixed LPG on a mass-based volume.

    ``references`` names the propane and butane benchmarks the swap may use
    (role -> benchmark id, e.g. ``{"propane": "SYN.C3"}``); each must be priced.
    """

    sector: ClassVar[str] = "oil.lpg"

    product: LpgProduct
    references: Mapping[str, str] = field(default_factory=dict)

    def _check(self) -> None:
        object.__setattr__(self, "product", LpgProduct(self.product))
        roles = names(self.references, "references")
        wanted = {"propane", "butane"} if self.product is LpgProduct.MIXED else {self.product.value}
        if roles != wanted:
            self._fail(f"a {self.product.value} swap names its {' and '.join(sorted(wanted))} reference(s)")
        self._require_benchmarks(dict(self.references))
        self._require_dimension("LPG volume", "mass")
        for leg in self.floating_legs:
            per = price_quantity_unit(leg)
            if per is not None and unit_dimension(per) not in ("mass", None):
                self._require_price_conversion("An LPG swap priced per volume", (leg,))
        if self.product is LpgProduct.MIXED:
            self._require_common_pricing("A mixed LPG swap")
