"""Environmental swaps (section 15.6).

* Carbon swaps average allowance prices; spreads price two schemes or two
  delivery years against each other.
* Certificate swaps price a fixed price against a published one, for a
  stated vintage.
* Clean spreads add an emissions leg to a spark or dark spread: the carbon
  volume is the power volume times the stated emission factor.

Schemes, vintages and emission factors are configuration.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import ClassVar

from ...base.references import BenchmarkReference
from ..structures.processing import ProcessingComponent, processing_swap
from ..types import LegQuantityRule
from .common import SectorSwap, decimal, text

__all__ = [
    "CarbonSpreadSwap",
    "CarbonSwap",
    "CertificateSwap",
    "CleanSpreadSwap",
    "clean_spread_swap",
]

EMISSIONS_LEG = "EMISSIONS"


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonSwap(SectorSwap):
    """An allowance price average for one scheme, optionally one delivery year."""

    sector: ClassVar[str] = "environmental.carbon"

    scheme: str
    delivery_year: int | None = None

    def _check(self) -> None:
        text(self.scheme, "scheme")
        if self.delivery_year is not None and (not isinstance(self.delivery_year, int) or self.delivery_year < 1900):
            self._fail("delivery_year is a calendar year")
        self._require_floating("A carbon swap")
        self._require_averaging("A carbon swap")


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonSpreadSwap(SectorSwap):
    """Two allowance prices against each other: different schemes, or one scheme's two delivery years."""

    sector: ClassVar[str] = "environmental.carbon_spread"

    first: str  # a benchmark id
    second: str
    first_scheme: str
    second_scheme: str
    first_year: int | None = None
    second_year: int | None = None

    def _check(self) -> None:
        self._require_benchmarks({"first": text(self.first, "first"), "second": text(self.second, "second")})
        first = (text(self.first_scheme, "first_scheme"), self.first_year)
        second = (text(self.second_scheme, "second_scheme"), self.second_year)
        if first == second:
            self._fail("a carbon spread prices two schemes or two delivery years")
        self._require_floating("A carbon spread", count=2)
        self._require_averaging("A carbon spread")
        self._require_common_pricing("A carbon spread")


@dataclass(frozen=True, slots=True, kw_only=True)
class CertificateSwap(SectorSwap):
    """A fixed price against a published certificate price, for a stated programme and vintage."""

    sector: ClassVar[str] = "environmental.certificate"

    programme: str
    vintage: int

    def _check(self) -> None:
        text(self.programme, "programme")
        if not isinstance(self.vintage, int) or isinstance(self.vintage, bool) or self.vintage < 1900:
            self._fail("a certificate swap states its vintage year")
        self._require_floating("A certificate swap", count=1)
        if len(self.fixed_legs) != 1:
            self._fail("a certificate swap has one fixed price leg")


@dataclass(frozen=True, slots=True, kw_only=True)
class CleanSpreadSwap(SectorSwap):
    """A spark or dark spread with an emissions leg sized at power volume x emission factor."""

    sector: ClassVar[str] = "environmental.clean_spread"

    emission_factor: Decimal  # tonnes of allowance per unit of power
    power_leg: str = "POWER"
    emissions_leg: str = EMISSIONS_LEG

    def _check(self) -> None:
        factor = decimal(self.emission_factor, "emission_factor", positive=True)
        object.__setattr__(self, "emission_factor", factor)
        power, emissions = self._legs((self.power_leg, self.emissions_leg))
        if emissions.payer != power.receiver:
            self._fail("the emissions leg is a cost: the spread holder pays it")
        for p, e in zip(self.swap.periods(power.leg_id), self.swap.periods(emissions.leg_id), strict=False):
            if p.quantity is not None and e.quantity is not None and e.quantity != p.quantity * factor:
                self._fail(f"emissions volume {e.quantity} is not power {p.quantity} x {factor}")
        if self.swap.conventions.common_pricing is None:
            self._fail("a clean spread states whether common pricing applies")


def clean_spread_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                      termination_date: date, power: BenchmarkReference, fuel: ProcessingComponent,
                      carbon: BenchmarkReference, emission_factor, power_quantity: LegQuantityRule,
                      fixed_spread, currency: str, schedule, common_pricing, carbon_unit: str = "t",
                      extra: Sequence[ProcessingComponent] = (), **options) -> CleanSpreadSwap:
    """A clean spark or dark spread: power out; fuel and allowances in.

    ``fuel`` is the gas or coal component (its ratio the heat rate or tonnes
    per MWh); the emissions leg's ratio is ``emission_factor`` tonnes per
    unit of power.
    """
    factor = decimal(emission_factor, "emission_factor", positive=True)
    swap = processing_swap(
        instrument_id=instrument_id, specification=specification, trade_date=trade_date,
        effective_date=effective_date, termination_date=termination_date, reference_quantity=power_quantity,
        components=(ProcessingComponent(leg_id="POWER", benchmark=power, unit=power_quantity.unit), fuel,
                    ProcessingComponent(leg_id=EMISSIONS_LEG, benchmark=carbon, unit=carbon_unit, ratio=str(factor),
                                        output=False), *extra),
        fixed_spread=fixed_spread, currency=currency, schedule=schedule, common_pricing=common_pricing, **options)
    return CleanSpreadSwap(swap=swap, emission_factor=factor)
