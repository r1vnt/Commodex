"""Agricultural swaps (section 15.5).

* Grains and oilseeds average futures prices, follow crop-year schedules and
  are often quoted in cents per bushel.
* Crush swaps have bean, meal and oil legs at stated yields.
* Softs price an origin differential against futures.
* Dairy and livestock settle on announced or index prices.
* Fertiliser averages assessments in short or metric tons.

Crop-year start months, yields and origin differentials are configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...cashflows.schedules.frequencies import ScheduleFrequency
from ..exceptions import SwapValidationError
from ..pricing.futures_based import FuturesPriceRule
from .common import SectorSwap, decimal, text

__all__ = [
    "CENTS",
    "AnnouncedPriceSwap",
    "CrushSwap",
    "FertiliserSwap",
    "GrainSwap",
    "PriceKind",
    "SoftsSwap",
    "crop_year",
]

CENTS = Decimal("0.01")  # the price multiplier that turns a price in cents into the currency's major unit


class PriceKind(StrEnum):
    ANNOUNCED = "announced"  # one price announced for the period
    INDEX = "index"  # an index, possibly averaged


def crop_year(day: date, start_month: int) -> int:
    """The crop year ``day`` belongs to, named by the calendar year it starts in."""
    if not isinstance(start_month, int) or not 1 <= start_month <= 12:
        raise SwapValidationError("start_month is 1 to 12")
    return day.year if day.month >= start_month else day.year - 1


@dataclass(frozen=True, slots=True, kw_only=True)
class GrainSwap(SectorSwap):
    """Grains and oilseeds: futures averages on a crop-year schedule.

    ``crop_year_start_month`` is the contract's crop-year start. No period
    may straddle it: old-crop and new-crop prices are different harvests.
    ``quoted_in_cents`` means every price leg carries the 0.01 multiplier
    that turns cents per bushel into the currency's major unit.
    """

    sector: ClassVar[str] = "agriculture.grains"

    crop_year_start_month: int
    quoted_in_cents: bool = False
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        start = self.crop_year_start_month
        if not isinstance(start, int) or isinstance(start, bool) or not 1 <= start <= 12:
            self._fail("crop_year_start_month is 1 to 12")
        self._require_floating("A grain swap")
        self._require_averaging("A grain swap")
        if self.futures_rule is not None:
            self._require_benchmarks({"futures": self.futures_rule.benchmark_id})
        if self.quoted_in_cents:
            for leg in self.swap.legs:
                if leg.price_rule.multiplier != CENTS:
                    self._fail(f"leg {leg.leg_id} is quoted in cents; its price multiplier must be 0.01")
        for leg in self.swap.legs:
            for period in self.swap.periods(leg.leg_id):
                if crop_year(period.accrual_start, start) != crop_year(period.accrual_end, start):
                    self._fail(f"period {period.period_id} straddles the crop-year start; split it")

    def crop_years(self) -> dict[str, int]:
        """The crop year of each period of the first leg, keyed by period id."""
        leg = self.swap.legs[0]
        return {str(p.period_id): crop_year(p.accrual_start, self.crop_year_start_month)
                for p in self.swap.periods(leg.leg_id)}

    @property
    def mixes_crop_years(self) -> bool:
        """True when the swap covers more than one crop year, so old and new crop are both priced."""
        return len(set(self.crop_years().values())) > 1


@dataclass(frozen=True, slots=True, kw_only=True)
class CrushSwap(SectorSwap):
    """Bean, meal and oil legs at the contract's stated yields per unit of beans."""

    sector: ClassVar[str] = "agriculture.crush"

    meal_yield: Decimal
    oil_yield: Decimal
    bean_leg: str = "SOYBEANS"
    meal_leg: str = "MEAL"
    oil_leg: str = "OIL"

    def _check(self) -> None:
        meal_yield = decimal(self.meal_yield, "meal_yield", positive=True)
        oil_yield = decimal(self.oil_yield, "oil_yield", positive=True)
        object.__setattr__(self, "meal_yield", meal_yield)
        object.__setattr__(self, "oil_yield", oil_yield)
        beans, meal, oil = self._legs((self.bean_leg, self.meal_leg, self.oil_leg))
        for output, yield_ in ((meal, meal_yield), (oil, oil_yield)):
            for b, o in zip(self.swap.periods(beans.leg_id), self.swap.periods(output.leg_id), strict=False):
                if b.quantity is not None and o.quantity is not None and o.quantity != b.quantity * yield_:
                    self._fail(f"leg {output.leg_id} volume {o.quantity} is not {b.quantity} x yield {yield_}")
        if self.swap.conventions.common_pricing is None:
            self._fail("a crush states whether common pricing applies")


@dataclass(frozen=True, slots=True, kw_only=True)
class SoftsSwap(SectorSwap):
    """Softs: an origin differential against futures, carried on the floating leg's differential."""

    sector: ClassVar[str] = "agriculture.softs"

    origin: str
    origin_differential: Decimal
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        text(self.origin, "origin")
        differential = decimal(self.origin_differential, "origin_differential", allow_negative=True)
        object.__setattr__(self, "origin_differential", differential)
        (leg,) = self._require_floating("A softs swap", count=1)
        if leg.price_rule.differential != differential:
            self._fail(f"the floating leg's differential {leg.price_rule.differential} is not the "
                       f"{self.origin} origin differential {differential}")
        if self.futures_rule is not None:
            self._require_benchmarks({"futures": self.futures_rule.benchmark_id})


@dataclass(frozen=True, slots=True, kw_only=True)
class AnnouncedPriceSwap(SectorSwap):
    """Dairy and livestock: an announced price (one per period) or an index price."""

    sector: ClassVar[str] = "agriculture.dairy_livestock"

    product: str
    price_kind: PriceKind

    def _check(self) -> None:
        text(self.product, "product")
        object.__setattr__(self, "price_kind", PriceKind(self.price_kind))
        self._require_floating("A dairy or livestock swap")
        if self.price_kind is PriceKind.ANNOUNCED:
            self._require_single_fixing("An announced-price swap")


@dataclass(frozen=True, slots=True, kw_only=True)
class FertiliserSwap(SectorSwap):
    """Fertiliser: assessment averages on a volume in short or metric tons."""

    sector: ClassVar[str] = "agriculture.fertiliser"

    product: str

    def _check(self) -> None:
        text(self.product, "product")
        self._require_floating("A fertiliser swap")
        self._require_averaging("A fertiliser swap")
        self._require_dimension("A fertiliser swap", "mass")
        self._require_price_conversion("A fertiliser swap")
        self._require_frequency("A fertiliser swap", (ScheduleFrequency.MONTHLY, ScheduleFrequency.QUARTERLY))
