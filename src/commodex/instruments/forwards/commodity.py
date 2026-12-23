"""Shared base for sector forwards (energy, metals, agriculture...).

A sector family wraps one generic :class:`~.contracts.ForwardContract`
(pricing, quantity, settlement and lifecycle stay there) and adds only the
commodity's own terms, as Spot's sector classes wrap a Spot contract.

* :class:`CommodityForward` is that wrapper, with checks for the price basis,
  quantity unit, physical settlement and declared benchmarks.
* :class:`QualityLimit` and :func:`check_quality` test supplied measurements
  against contractual limits. A missing measurement is reported as missing,
  never as a pass.
* :func:`adjusted_price` adds location, freight or other per-unit
  adjustments to any existing price rule without rebuilding it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from ...core.units import Q_
from ..base.references import GradeReference
from ..cashflows.money import _exact_decimal
from ..payoffs.expressions import ContractParameter
from ..specifications.identifiers import _text
from ..spot.energy.common import is_volume
from ..spot.pricing import PriceAdjustment, PriceFixing, formula_price
from ..spot.terms import quotation_expression
from .contracts.outright import ForwardContract
from .exceptions import ForwardValidationError
from .pricing.formula import bind_sources, get_fixings

__all__ = [
    "CommodityForward",
    "QualityCheck",
    "QualityLimit",
    "adjusted_price",
    "check_quality",
    "fraction",
    "is_energy",
    "is_mass",
    "is_volume",
    "positive",
    "references",
]


def fraction(value, name: str):
    """A Decimal between 0 and 1 inclusive."""
    result = _exact_decimal(value, name)
    if not 0 <= result <= 1:
        raise ForwardValidationError(f"{name} must be a fraction between 0 and 1")
    return result


def positive(value, name: str):
    result = _exact_decimal(value, name)
    if result <= 0:
        raise ForwardValidationError(f"{name} must be positive")
    return result


def is_energy(unit: str) -> bool:
    return Q_(1, unit).is_compatible_with("MJ")


def is_mass(unit: str) -> bool:
    return Q_(1, unit).is_compatible_with("kg")


def references(values, label):
    if isinstance(values, str):
        raise ForwardValidationError(f"Supply a collection of {label} references")
    return tuple(_text(v, label) for v in values)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommodityForward:
    """A forward contract with commodity-specific terms supplied by each sector family.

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
                           references(self.quality_adjustment_references, "quality adjustment"))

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

    def check_benchmarks(self, benchmarks: Iterable) -> None:
        """Every fixing in the contract price must observe one of ``benchmarks``."""
        allowed = {b.reference for b in benchmarks}
        if not allowed:
            return
        for fixing in self.fixings():
            if fixing.reference not in allowed:
                raise ForwardValidationError(f"Fixing {fixing.name} does not observe a declared benchmark")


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
