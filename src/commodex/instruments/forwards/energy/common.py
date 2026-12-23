"""Shared terms for energy forwards: one forward contract plus commodity-specific terms.

Every energy family wraps a generic :class:`~..contracts.ForwardContract`
(pricing, quantity, settlement and lifecycle stay there) and adds only what
the commodity needs, mirroring how Spot's ``EnergySpot`` wraps a Spot
contract. Nothing here reimplements pricing, delivery or settlement.

* :class:`EnergyBenchmark` names a price reference by observable identity.
  It may be a physical assessment or a futures-derived benchmark; no
  commercial data source is required or assumed.
* :class:`PricingWindow` turns a contractual window ("five quotations
  after bill of lading") into observation dates, and says whether it falls
  before, during or after delivery.
* :class:`QualityLimit` and :func:`check_quality` test supplied
  measurements against contractual limits. A missing measurement is
  reported as missing, never as a pass.
* :func:`energy_of` and :func:`energy_conversion` use a measured
  :class:`HeatingValue` (reused from Spot) to move between mass or volume and
  energy, for quantities and for prices respectively.
* :func:`adjusted_price` adds location, transport or freight adjustments to
  any existing price rule without rebuilding it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum

from ...observables.types import ObservableReference, ObservationKey
from ...specifications.identifiers import _text
from ...spot.energy.common import (
    BalanceKind,
    BalanceObligation,
    HeatingValue,
    is_volume,
)
from ...spot.pricing import PriceFixing
from ..commodity import (
    CommodityForward,
    QualityCheck,
    QualityLimit,
    adjusted_price,
    check_quality,
    is_energy,
    is_mass,
)
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount

__all__ = [
    "BalanceKind",
    "BalanceObligation",
    "BenchmarkKind",
    "EnergyBenchmark",
    "EnergyForward",
    "HeatingValue",
    "PricingWindow",
    "PricingWindowAnchor",
    "PricingWindowTiming",
    "QualityCheck",
    "QualityLimit",
    "adjusted_price",
    "check_quality",
    "energy_conversion",
    "energy_of",
    "is_energy",
    "is_mass",
    "is_volume",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class EnergyForward(CommodityForward):
    """A forward contract with energy-specific terms supplied by each energy family."""


# --------------------------------------------------------------------------- benchmarks


class BenchmarkKind(StrEnum):
    PHYSICAL_ASSESSMENT = "physical_assessment"
    FUTURES_SETTLEMENT = "futures_settlement"
    FUTURES_DERIVED = "futures_derived"
    EXCHANGE_INDEX = "exchange_index"
    HUB_INDEX = "hub_index"
    CONTRACTUAL = "contractual"


@dataclass(frozen=True, slots=True, kw_only=True)
class EnergyBenchmark:
    """A price reference identified by observable, independent of any data vendor.

    A futures-derived benchmark (for example a front-month settlement rolled
    under an agreed rule) must state its ``contract_month_rule``.
    """

    benchmark_id: str
    kind: BenchmarkKind
    reference: ObservableReference
    contract_month_rule: str | None = None
    provider: str | None = None
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "benchmark_id", _text(self.benchmark_id, "benchmark"))
        object.__setattr__(self, "kind", BenchmarkKind(self.kind))
        if not isinstance(self.reference, ObservableReference):
            raise ForwardValidationError("A benchmark needs an observable reference")
        if self.futures_based and not self.contract_month_rule:
            raise ForwardValidationError("A futures-based benchmark must state its contract-month rule")
        for name in ("contract_month_rule", "provider"):
            value = getattr(self, name)
            if value is not None:
                _text(value, name)

    @property
    def futures_based(self) -> bool:
        return self.kind in (BenchmarkKind.FUTURES_SETTLEMENT, BenchmarkKind.FUTURES_DERIVED)

    def fixing(self, day: date, *, name: str | None = None, **policy) -> PriceFixing:
        """One dated occurrence of this benchmark."""
        return PriceFixing(name=name or f"{self.benchmark_id}@{day.isoformat()}", reference=self.reference,
                           key=ObservationKey(observation_date=day), **policy)

    def fixings(self, days: Iterable[date], **policy) -> tuple[PriceFixing, ...]:
        return tuple(self.fixing(day, **policy) for day in days)


# --------------------------------------------------------------------------- pricing windows


class PricingWindowAnchor(StrEnum):
    BILL_OF_LADING = "bill_of_lading"
    LOADING_COMPLETION = "loading_completion"
    NOTICE_OF_READINESS = "notice_of_readiness"
    DISCHARGE_COMPLETION = "discharge_completion"
    DELIVERY_DATE = "delivery_date"
    DELIVERY_MONTH_START = "delivery_month_start"
    CONTRACTUAL_DATE = "contractual_date"


class PricingWindowTiming(StrEnum):
    BEFORE_DELIVERY = "before_delivery"
    DURING_DELIVERY = "during_delivery"
    AFTER_DELIVERY = "after_delivery"
    SPANNING_DELIVERY = "spanning_delivery"


@dataclass(frozen=True, slots=True, kw_only=True)
class PricingWindow:
    """Quotation days around a contractual event, such as "3-1-1 around bill of lading".

    ``before`` and ``after`` count qualifying days on each side of the anchor;
    ``include_anchor`` adds the anchor day itself. With a ``calendar`` (any
    object with ``is_business_day(date)``) only its business days count, so a
    holiday is skipped rather than priced.
    """

    anchor: PricingWindowAnchor
    before: int = 0
    after: int = 0
    include_anchor: bool = True
    calendar: object | None = field(default=None, compare=False)
    calendar_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "anchor", PricingWindowAnchor(self.anchor))
        for name in ("before", "after"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ForwardValidationError(f"{name} must be a non-negative whole number of days")
        if type(self.include_anchor) is not bool:
            raise ForwardValidationError("include_anchor must be True or False")
        if not (self.before or self.after or self.include_anchor):
            raise ForwardValidationError("A pricing window needs at least one quotation day")
        if self.calendar is not None and not hasattr(self.calendar, "is_business_day"):
            raise ForwardValidationError("A pricing calendar needs is_business_day(date)")

    @property
    def label(self) -> str:
        return f"{self.before}-{int(self.include_anchor)}-{self.after} {self.anchor.value}"

    def _qualifies(self, day: date) -> bool:
        return self.calendar is None or self.calendar.is_business_day(day)

    def _walk(self, anchor: date, step: int, count: int) -> list[date]:
        days, day = [], anchor
        while len(days) < count:
            day += timedelta(days=step)
            if self._qualifies(day):
                days.append(day)
        return days

    def dates(self, anchor_date: date) -> tuple[date, ...]:
        """Quotation dates for an anchor event on ``anchor_date``, in date order.

        An anchor falling on a non-qualifying day is not priced itself; only
        the counted days either side are.
        """
        if type(anchor_date) is not date:
            raise ForwardValidationError("Supply the anchor event's date")
        before = sorted(self._walk(anchor_date, -1, self.before))
        middle = [anchor_date] if self.include_anchor and self._qualifies(anchor_date) else []
        return tuple(before + middle + self._walk(anchor_date, 1, self.after))

    def timing(self, anchor_date: date, delivery_start: date, delivery_end: date) -> PricingWindowTiming:
        """Whether the window prices before, during or after the delivery period (inclusive dates)."""
        days = self.dates(anchor_date)
        if days[-1] < delivery_start:
            return PricingWindowTiming.BEFORE_DELIVERY
        if days[0] > delivery_end:
            return PricingWindowTiming.AFTER_DELIVERY
        if delivery_start <= days[0] and days[-1] <= delivery_end:
            return PricingWindowTiming.DURING_DELIVERY
        return PricingWindowTiming.SPANNING_DELIVERY

    def fixings(self, benchmark: EnergyBenchmark, anchor_date: date, **policy) -> tuple[PriceFixing, ...]:
        return benchmark.fixings(self.dates(anchor_date), **policy)


# --------------------------------------------------------------------------- energy content


def energy_of(amount: QuantityAmount, heating_value: HeatingValue, *, target_unit: str | None = None) -> QuantityAmount:
    """Energy in a measured mass or volume, using a supplied heating value.

    The amount is first expressed in the heating value's own denominator, so
    a value quoted per kilogram is never applied to tonnes unconverted.
    """
    if not isinstance(amount, QuantityAmount) or not isinstance(heating_value, HeatingValue):
        raise ForwardValidationError("Supply a quantity and a measured heating value")
    measured = amount.to(heating_value.per_unit)
    energy = QuantityAmount(measured.magnitude * heating_value.value, heating_value.energy_unit)
    return energy if target_unit is None else energy.to(target_unit)


def energy_conversion(heating_value: HeatingValue):
    """An agreed quotation conversion from a per-mass or per-volume price to a per-energy price."""
    from ..pricing.currency import QuotationConversion

    if not isinstance(heating_value, HeatingValue):
        raise ForwardValidationError("Supply a measured heating value")
    return QuotationConversion(from_unit=heating_value.per_unit, to_unit=heating_value.energy_unit,
                               factor=heating_value.value,
                               reference=f"heating value {heating_value.measurement_reference} "
                                         f"({heating_value.basis.value})")


