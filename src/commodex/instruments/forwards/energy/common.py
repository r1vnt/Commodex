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

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ...base.references import GradeReference
from ...cashflows.money import _exact_decimal
from ...observables.types import ObservableReference, ObservationKey
from ...payoffs.expressions import ContractParameter
from ...specifications.identifiers import _text
from ...spot.energy.common import (
    BalanceKind,
    BalanceObligation,
    HeatingValue,
    is_volume,
)
from ...spot.pricing import PriceAdjustment, PriceFixing, formula_price
from ...spot.terms import quotation_expression
from ..contracts.outright import ForwardContract
from ..exceptions import ForwardValidationError
from ..pricing.formula import bind_sources, get_fixings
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


def is_energy(unit: str) -> bool:
    return Q_(1, unit).is_compatible_with("MJ")


def is_mass(unit: str) -> bool:
    return Q_(1, unit).is_compatible_with("kg")


def _references(values, label):
    if isinstance(values, str):
        raise ForwardValidationError(f"Supply a collection of {label} references")
    return tuple(_text(v, label) for v in values)


# --------------------------------------------------------------------------- the shared wrapper


@dataclass(frozen=True, slots=True, kw_only=True)
class EnergyForward:
    """A forward contract with energy-specific terms supplied by each family.

    ``grades`` lists the eligible grades; the instrument's contracted grade,
    if any, must be one of them.
    """

    contract: ForwardContract
    grades: tuple[GradeReference, ...] = ()
    quality_adjustment_references: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.contract, ForwardContract):
            raise ForwardValidationError("Expected a forward contract")
        grades = tuple(self.grades)
        commodity = self.instrument.commodity.commodity_id
        if any(not isinstance(g, GradeReference) or g.commodity_id not in (None, commodity) for g in grades):
            raise ForwardValidationError("Incompatible commodity grade")
        selected = self.instrument.delivery_terms.grade_reference
        if selected is not None and grades and selected not in grades:
            raise ForwardValidationError("The contracted grade is not one of the eligible grades")
        object.__setattr__(self, "grades", grades)
        object.__setattr__(self, "quality_adjustment_references",
                           _references(self.quality_adjustment_references, "quality adjustment"))

    @property
    def instrument(self):
        return self.contract.instrument

    @property
    def financial(self) -> bool:
        return self.contract.financial

    @property
    def physical(self) -> bool:
        return not self.contract.financial

    @property
    def quantity_unit(self) -> str | None:
        return self.instrument.quantity_terms.unit

    def require_price_basis(self, *units: str) -> None:
        """The contract price must be quoted per one of ``units`` (or a compatible unit)."""
        terms = self.instrument.pricing_terms
        if not terms.quotation_unit or not terms.currency:
            raise ForwardValidationError("The contract price needs a currency and quotation unit")
        quote = quotation_expression(terms.quotation_unit, terms.currency)
        if not any(Q_(1, quote).is_compatible_with(f"{terms.currency}/({unit})") for unit in units):
            raise ForwardValidationError(f"Incompatible quotation {quote}: expected a price per {', '.join(units)}")

    def require_quantity_unit(self, check, label: str) -> None:
        unit = self.quantity_unit
        if unit is None or not check(unit):
            raise ForwardValidationError(f"The contract quantity must be {label}")

    def require_physical(self, feature: str) -> None:
        if self.financial:
            raise ForwardValidationError(f"{feature} only applies to a physically settled forward")

    def fixings(self) -> tuple[PriceFixing, ...]:
        return get_fixings(self.instrument.pricing_terms)

    def check_benchmarks(self, benchmarks: Iterable[EnergyBenchmark]) -> None:
        """Every fixing in the contract price must observe one of ``benchmarks``."""
        allowed = {b.reference for b in benchmarks}
        if not allowed:
            return
        for fixing in self.fixings():
            if fixing.reference not in allowed:
                raise ForwardValidationError(f"Fixing {fixing.name} does not observe a declared benchmark")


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


# --------------------------------------------------------------------------- quality limits


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityLimit:
    """A contractual minimum and/or maximum for one measured attribute, in ``unit``."""

    attribute_id: str
    unit: str
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    reference: str = ""

    def __post_init__(self):
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "quality attribute"))
        object.__setattr__(self, "unit", _text(self.unit, "quality unit"))
        for name in ("minimum", "maximum"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _exact_decimal(value, name))
        if self.minimum is None and self.maximum is None:
            raise ForwardValidationError("A quality limit needs a minimum, a maximum or both")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ForwardValidationError("A quality minimum cannot exceed its maximum")

    def breach(self, value) -> str | None:
        value = _exact_decimal(value, self.attribute_id)
        if self.minimum is not None and value < self.minimum:
            return f"{self.attribute_id} {value} {self.unit} is below the minimum {self.minimum}"
        if self.maximum is not None and value > self.maximum:
            return f"{self.attribute_id} {value} {self.unit} is above the maximum {self.maximum}"
        return None


@dataclass(frozen=True, slots=True)
class QualityCheck:
    """``breaches`` by attribute; ``missing`` attributes have no measurement yet."""

    breaches: Mapping[str, str]
    missing: tuple[str, ...]

    @property
    def conforms(self) -> bool | None:
        """True or False once every limit is measured; None while any is missing."""
        if self.breaches:
            return False
        return None if self.missing else True


def check_quality(limits: Iterable[QualityLimit], measurements: Mapping[str, object]) -> QualityCheck:
    """Test ``measurements`` (attribute -> value in the limit's unit) against every limit."""
    breaches, missing = {}, []
    for limit in limits:
        if not isinstance(limit, QualityLimit):
            raise ForwardValidationError("Expected quality limits")
        if limit.attribute_id not in measurements:
            missing.append(limit.attribute_id)
            continue
        problem = limit.breach(measurements[limit.attribute_id])
        if problem:
            breaches[limit.attribute_id] = problem
    return QualityCheck(breaches, tuple(dict.fromkeys(missing)))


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


# --------------------------------------------------------------------------- price adjustments


def adjusted_price(terms, adjustments: Iterable[PriceAdjustment]):
    """``terms`` plus signed per-unit adjustments (location, freight, transport...).

    The original rule is kept intact as a bound source, so its own fixings,
    caps and floors still apply; the adjustments are added to its result.
    """
    adjustments = tuple(adjustments)
    if not adjustments:
        return terms
    if any(not isinstance(a, PriceAdjustment) for a in adjustments):
        raise ForwardValidationError("Expected price adjustments")
    unit = quotation_expression(terms.quotation_unit, terms.currency)
    wrapper = formula_price(ContractParameter("base", unit), currency=terms.currency, quotation_unit=unit,
                            adjustments=adjustments)
    return bind_sources(wrapper, {"base": terms})
