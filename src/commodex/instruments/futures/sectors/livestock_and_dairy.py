"""Livestock and dairy futures.

Livestock settles by live delivery (with weight and grade adjustments) or
against an index; which one is read from the contract's settlement terms.
Dairy settles in cash against an announced price. Weight bands, grade
adjustments and the announcing source are configuration supplied by the
user.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise
from typing import ClassVar

from ...base.references import BenchmarkReference
from ..enums import FinalPriceSource
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .common import SectorContract, table, text

__all__ = [
    "DairyFuture",
    "LivestockAdjustment",
    "LivestockFuture",
    "LivestockSettlement",
    "WeightBand",
]


def _check_benchmark(contract: SectorContract, benchmark: BenchmarkReference | None, why: str) -> None:
    if not isinstance(benchmark, BenchmarkReference):
        contract._fail(f"{why} names its benchmark")
    observable = contract.contract.settlement_terms.final_price.observable_id
    if observable is not None and observable != benchmark.benchmark_id:
        contract._fail(f"the final price observes {observable}, not {benchmark.benchmark_id}")


class LivestockSettlement(StrEnum):
    LIVE_DELIVERY = "live_delivery"
    INDEX = "index"


@dataclass(frozen=True, slots=True, kw_only=True)
class WeightBand:
    """Average weights from ``low`` (inclusive) to ``high`` (exclusive) take ``differential`` per unit."""

    low: Decimal
    high: Decimal
    differential: Decimal = Decimal(0)

    def __post_init__(self):
        object.__setattr__(self, "low", exact_decimal(self.low, "low", positive=True))
        object.__setattr__(self, "high", exact_decimal(self.high, "high", positive=True, allow_zero=False))
        object.__setattr__(self, "differential", exact_decimal(self.differential, "differential"))
        if self.high <= self.low:
            raise FuturesValidationError("A weight band ends above where it starts")

    def contains(self, weight: Decimal) -> bool:
        return self.low <= weight < self.high


@dataclass(frozen=True, slots=True, kw_only=True)
class LivestockAdjustment:
    deliverable: bool
    differential: Decimal  # weight plus grade, per unit in quoted price units
    weight_band: WeightBand | None = None
    missing: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class LivestockFuture(SectorContract):
    """Livestock: live delivery with weight and grade adjustments, or index settlement."""

    sector: ClassVar[str] = "livestock"

    weight_unit: str = ""
    weight_bands: tuple[WeightBand, ...] = ()
    grade_adjustments: Mapping[str, Decimal] = field(default_factory=dict)
    index: BenchmarkReference | None = None
    source: str = ""

    def _check(self) -> None:
        object.__setattr__(self, "grade_adjustments", table(self.grade_adjustments, "grade adjustment"))
        bands = tuple(sorted(self.weight_bands, key=lambda b: b.low))
        object.__setattr__(self, "weight_bands", bands)
        for a, b in pairwise(bands):
            if b.low < a.high:
                self._fail("weight bands overlap")
        if self.settlement is LivestockSettlement.LIVE_DELIVERY:
            self._require_deliverable("Live delivery")
            if bands:
                object.__setattr__(self, "weight_unit", text(self.weight_unit, "weight_unit"))
            self._require_known_grades(self.grade_adjustments, "grade_adjustments")
            if (bands or self.grade_adjustments) and not self.source.strip():
                self._fail("weight and grade adjustments name their source")
            if self.index is not None:
                self._fail("a live-delivery contract has no settlement index")
        else:
            if bands or self.grade_adjustments:
                self._fail("an index-settled contract has no weight or grade adjustments")
            self._require_final_price("An index-settled livestock contract", FinalPriceSource.INDEX_FIXING,
                                      FinalPriceSource.PERIOD_AVERAGE)
            _check_benchmark(self, self.index, "An index-settled livestock contract")

    @property
    def settlement(self) -> LivestockSettlement:
        return LivestockSettlement.LIVE_DELIVERY if self.deliverable else LivestockSettlement.INDEX

    def adjustment(self, *, average_weight=None, unit: str | None = None, grade: str | None = None
                   ) -> LivestockAdjustment:
        """Weight and grade adjustment for a delivered lot; a missing input is reported as missing."""
        if self.settlement is not LivestockSettlement.LIVE_DELIVERY:
            raise FuturesValidationError(f"{self.instrument_id} settles against an index; nothing is delivered")
        missing, reasons, differential, band = [], [], Decimal(0), None
        if self.weight_bands:
            if average_weight is None:
                missing.append("average weight")
            elif unit != self.weight_unit:
                reasons.append(f"weighed in {unit}, bands are in {self.weight_unit}")
            else:
                weight = exact_decimal(average_weight, "average_weight", positive=True, allow_zero=False)
                band = next((b for b in self.weight_bands if b.contains(weight)), None)
                if band is None:
                    reasons.append(f"average weight {weight} {unit} is outside every deliverable band")
                else:
                    differential += band.differential
        if self.grade_adjustments:
            if grade is None:
                missing.append("grade")
            elif grade not in self.grade_adjustments:
                reasons.append(f"grade {grade} is not deliverable")
            else:
                differential += self.grade_adjustments[grade]
        return LivestockAdjustment(deliverable=not missing and not reasons, differential=differential,
                                   weight_band=band, missing=tuple(missing), reasons=tuple(reasons))


@dataclass(frozen=True, slots=True, kw_only=True)
class DairyFuture(SectorContract):
    """Dairy: cash settlement to an announced price."""

    sector: ClassVar[str] = "dairy"

    announced_price: BenchmarkReference
    announcement: str = ""  # who announces it and when, as configured

    def _check(self) -> None:
        self._require_cash("Settlement to an announced price")
        self._require_final_price("A dairy contract", FinalPriceSource.INDEX_FIXING)
        _check_benchmark(self, self.announced_price, "A dairy contract")
