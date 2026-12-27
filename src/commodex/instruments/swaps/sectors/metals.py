"""Metals swaps (section 15.4).

* Base metals average a month of official prices, with the price side
  (bid, offer or mean) stated because the official prices differ by side.
* Regional premium swaps price a published premium against a fixed one; a
  premium may be negative.
* Iron ore and steel average an index and state the content basis the index
  is quoted on (for example 62% Fe, dry).
* Precious metals are measured in fine weight; spot-forward exchanges use the
  linked physical exchange from ``contracts/physical_exchange.py``.
* Battery metals average assessments and convert a compound to contained
  metal with a stated factor.
* Quotational period hedges exchange one averaging month for another.

Content bases, fineness and contained-metal factors are configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...cashflows.schedules.frequencies import ScheduleFrequency
from ..contracts.physical_exchange import ExchangeKind, PhysicalExchange
from ..exceptions import SwapValidationError
from ..structures.calendar import EARLIER_LEG, LATER_LEG
from .common import PhysicalFactor, SectorSwap, decimal, text

__all__ = [
    "BaseMetalSwap",
    "BatteryMetalSwap",
    "ContentBasis",
    "IronOreSwap",
    "PreciousMetalSwap",
    "PriceSide",
    "QuotationalPeriodSwap",
    "RegionalPremiumSwap",
]


class PriceSide(StrEnum):
    BID = "bid"
    OFFER = "offer"
    MEAN = "mean"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContentBasis:
    """What an index is quoted on: an element at a stated content, wet or dry (e.g. Fe 62%, dry)."""

    element: str
    content: Decimal  # a fraction, 0.62 for 62%
    dry: bool = True

    def __post_init__(self):
        text(self.element, "element")
        content = decimal(self.content, "content", positive=True)
        if content > 1:
            raise SwapValidationError("content is a fraction of 1 (0.62 for 62%)")
        object.__setattr__(self, "content", content)

    def describe(self) -> str:
        return f"{self.element} {self.content * 100:f}% {'dry' if self.dry else 'wet'}"


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseMetalSwap(SectorSwap):
    """A monthly average of official prices, on a stated price side."""

    sector: ClassVar[str] = "metals.base"

    price_side: PriceSide
    official_price: str

    def _check(self) -> None:
        object.__setattr__(self, "price_side", PriceSide(self.price_side))
        self._require_benchmarks({"official": text(self.official_price, "official_price")})
        self._require_floating("A base metal swap")
        self._require_averaging("A base metal swap")
        self._require_frequency("A base metal swap", (ScheduleFrequency.MONTHLY,))
        self._require_dimension("A base metal swap", "mass")


@dataclass(frozen=True, slots=True, kw_only=True)
class RegionalPremiumSwap(SectorSwap):
    """A published regional premium against a fixed premium."""

    sector: ClassVar[str] = "metals.regional_premium"

    region: str
    premium: str  # the benchmark id of the published premium

    def _check(self) -> None:
        text(self.region, "region")
        self._require_benchmarks({"premium": text(self.premium, "premium")})
        self._require_floating("A regional premium swap", count=1)
        if len(self.fixed_legs) != 1:
            self._fail("a regional premium swap has one fixed premium leg")
        self._require_dimension("A regional premium swap", "mass")


@dataclass(frozen=True, slots=True, kw_only=True)
class IronOreSwap(SectorSwap):
    """Iron ore or steel: a monthly index average on a stated content basis."""

    sector: ClassVar[str] = "metals.iron_ore_steel"

    content_basis: ContentBasis | None = None
    product: str = "iron_ore"

    def _check(self) -> None:
        product = text(self.product, "product")
        if product == "iron_ore" and not isinstance(self.content_basis, ContentBasis):
            self._fail("an iron ore index is quoted on a content basis; state it (e.g. Fe 62% dry)")
        self._require_floating("An iron ore or steel swap")
        self._require_averaging("An iron ore or steel swap")
        self._require_dimension("An iron ore or steel swap", "mass")


@dataclass(frozen=True, slots=True, kw_only=True)
class PreciousMetalSwap(SectorSwap):
    """Precious metal averages in fine weight; a spot-forward exchange is linked, not modelled as cash legs.

    ``fineness`` (a fraction) turns a gross bar weight into fine weight with
    :meth:`fine_weight`. ``spot_forward`` is the linked physical exchange of a
    spot-forward swap; leasing and repo belong in ``financing/``.
    """

    sector: ClassVar[str] = "metals.precious"

    fineness: Decimal | None = None
    spot_forward: PhysicalExchange | None = None

    def _check(self) -> None:
        if self.fineness is not None:
            fineness = decimal(self.fineness, "fineness", positive=True)
            if fineness > 1:
                self._fail("fineness is a fraction of 1 (0.995 for 995 fine)")
            object.__setattr__(self, "fineness", fineness)
        if self.spot_forward is not None:
            if not isinstance(self.spot_forward, PhysicalExchange):
                self._fail("spot_forward is a PhysicalExchange")
            if self.spot_forward.kind is not ExchangeKind.SPOT_FORWARD:
                self._fail(f"the linked exchange is a {self.spot_forward.kind.value} exchange, not spot-forward")
        self._require_floating("A precious metal swap")
        self._require_averaging("A precious metal swap")
        self._require_dimension("Precious metal volume (fine weight)", "mass")

    def fine_weight(self, gross) -> Decimal:
        if self.fineness is None:
            self._fail("no fineness is stated; the volume is already fine weight")
        return decimal(gross, "gross weight") * self.fineness


@dataclass(frozen=True, slots=True, kw_only=True)
class BatteryMetalSwap(SectorSwap):
    """Battery metals: assessment averages, with a compound converted to contained metal.

    ``contained_factor`` gives the contained metal per unit of compound (for
    example lithium per tonne of lithium carbonate), in its ``to_unit``; it
    names its source. Without it the swap settles on the compound itself.
    """

    sector: ClassVar[str] = "metals.battery"

    chemical_form: str
    contained_factor: PhysicalFactor | None = None

    def _check(self) -> None:
        text(self.chemical_form, "chemical_form")
        if self.contained_factor is not None and not isinstance(self.contained_factor, PhysicalFactor):
            self._fail("contained_factor is a PhysicalFactor with a source")
        self._require_floating("A battery metal swap")
        self._require_averaging("A battery metal swap")
        self._require_price_conversion("A battery metal swap")

    def contained(self, compound_quantity) -> Decimal:
        """Contained metal in a quantity of the compound, by the stated factor."""
        factor = self.contained_factor
        if factor is None:
            self._fail("no contained-metal factor is stated")
        # The factor is applied directly: compound and contained metal may share a unit (t), so a
        # plain unit conversion must not be taken in its place.
        return decimal(compound_quantity, "compound quantity") * factor.factor


@dataclass(frozen=True, slots=True, kw_only=True)
class QuotationalPeriodSwap(SectorSwap):
    """One averaging month exchanged for another on the same benchmark.

    Built with :func:`..structures.calendar.calendar_spread_swap`: the earlier
    leg averages ``months_apart`` months before the later one.
    """

    sector: ClassVar[str] = "metals.quotational_period"

    months_apart: int

    def _check(self) -> None:
        later, earlier = self._legs((LATER_LEG, EARLIER_LEG))
        if {b.benchmark_id for b in later.benchmarks} != {b.benchmark_id for b in earlier.benchmarks}:
            self._fail("both averaging months price the same benchmark")
        gap = earlier.price_rule.lag_months - later.price_rule.lag_months
        if not isinstance(self.months_apart, int) or self.months_apart < 1 or gap != self.months_apart:
            self._fail(f"the legs average {gap} month(s) apart, not {self.months_apart}")
        self._require_averaging("A quotational period hedge")
