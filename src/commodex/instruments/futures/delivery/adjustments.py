"""Grade, location, weight and age adjustments to a delivery invoice.

The invoice formula is ``I = Q_delivered × (F × f + d) + A``. This module
supplies ``f`` (a grade factor) and ``d`` (a per-unit premium or discount,
the sum of the grade, location and age terms), each with the line that
produced it. A product uses only the terms its rules define: a term that is
not configured contributes nothing and is not listed.

Weight is handled through ``Q_delivered`` itself: :func:`delivered_quantity`
checks the delivered quantity against the contract quantity and its
tolerance rather than inventing a weight premium.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ..exceptions import FuturesValidationError, InvalidFuturesQuantityError
from ..types import exact_decimal
from .eligibility import DeliveryCandidate

__all__ = [
    "AdjustmentLine",
    "AgeAllowance",
    "DeliveryAdjustmentTerms",
    "InvoiceAdjustments",
    "QuantityVariance",
    "adjustments_for",
    "delivered_quantity",
    "quantity_variance",
]


def _table(values: Mapping, name: str) -> Mapping[str, Decimal]:
    return MappingProxyType({str(k): exact_decimal(v, f"{name} for {k}") for k, v in dict(values).items()})


@dataclass(frozen=True, slots=True, kw_only=True)
class AgeAllowance:
    """A discount of ``per_period`` per unit for each whole ``period_days`` beyond ``free_days`` of age."""

    free_days: int
    period_days: int
    per_period: Decimal  # negative: a discount, in quoted price units
    cap_periods: int | None = None

    def __post_init__(self):
        for name in ("free_days", "period_days"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 0:
                raise FuturesValidationError(f"{name} is a non-negative whole number of days")
        if self.period_days == 0:
            raise FuturesValidationError("period_days must be positive")
        object.__setattr__(self, "per_period", exact_decimal(self.per_period, "per_period"))

    def periods(self, produced_on: date, delivered_on: date) -> int:
        age = (delivered_on - produced_on).days
        count = max(age - self.free_days, 0) // self.period_days
        return min(count, self.cap_periods) if self.cap_periods is not None else count


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryAdjustmentTerms:
    """The adjustment rules of one product. Every table is optional."""

    grade_factors: Mapping[str, Decimal] = field(default_factory=dict)  # f, by grade
    grade_differentials: Mapping[str, Decimal] = field(default_factory=dict)  # d, by grade, quoted units
    location_differentials: Mapping[str, Decimal] = field(default_factory=dict)  # d, by location
    age_allowance: AgeAllowance | None = None
    quantity_tolerance: Decimal | None = None  # e.g. 0.02 for ±2% of the contract quantity
    source: str = "product rules"

    def __post_init__(self):
        object.__setattr__(self, "grade_factors", _table(self.grade_factors, "grade factor"))
        object.__setattr__(self, "grade_differentials", _table(self.grade_differentials, "grade differential"))
        object.__setattr__(self, "location_differentials",
                           _table(self.location_differentials, "location differential"))
        if any(v <= 0 for v in self.grade_factors.values()):
            raise FuturesValidationError("Grade factors are positive")
        if self.quantity_tolerance is not None:
            object.__setattr__(self, "quantity_tolerance", exact_decimal(self.quantity_tolerance,
                                                                         "quantity_tolerance"))
            if not 0 <= self.quantity_tolerance < 1:
                raise FuturesValidationError("quantity_tolerance is a fraction between 0 and 1")


@dataclass(frozen=True, slots=True, kw_only=True)
class AdjustmentLine:
    term: str  # "grade_factor", "grade_differential", "location_differential", "age_allowance"
    key: str
    value: Decimal
    note: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class InvoiceAdjustments:
    factor: Decimal  # f
    differential: Decimal  # d, per unit, quoted price units
    lines: tuple[AdjustmentLine, ...] = ()


def _lookup(table, key, term, lines, required: bool):
    if not table:
        return None
    if key is None or key not in table:
        if required:
            raise FuturesValidationError(f"No {term.replace('_', ' ')} is defined for {key!r}")
        return None
    lines.append(AdjustmentLine(term=term, key=key, value=table[key]))
    return table[key]


def adjustments_for(terms: DeliveryAdjustmentTerms | None, candidate: DeliveryCandidate) -> InvoiceAdjustments:
    """``f`` and ``d`` for ``candidate``. A configured table without an entry for the candidate is an error."""
    if terms is None:
        return InvoiceAdjustments(factor=Decimal(1), differential=Decimal(0))
    lines: list[AdjustmentLine] = []
    factor = _lookup(terms.grade_factors, candidate.grade, "grade_factor", lines, True)
    differential = Decimal(0)
    for table, key, term in ((terms.grade_differentials, candidate.grade, "grade_differential"),
                             (terms.location_differentials, candidate.location, "location_differential")):
        value = _lookup(table, key, term, lines, True)
        if value is not None:
            differential += value
    if terms.age_allowance is not None:
        if candidate.produced_on is None or candidate.delivery_day is None:
            raise FuturesValidationError("An age allowance needs the production and delivery days")
        periods = terms.age_allowance.periods(candidate.produced_on, candidate.delivery_day)
        if periods:
            value = terms.age_allowance.per_period * periods
            differential += value
            lines.append(AdjustmentLine(term="age_allowance", key=str(periods), value=value,
                                        note=f"{periods} period(s) beyond {terms.age_allowance.free_days} days"))
    return InvoiceAdjustments(factor=factor if factor is not None else Decimal(1), differential=differential,
                              lines=tuple(lines))


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityVariance:
    """How a delivered quantity compares with the contract quantity, without raising."""

    delivered: Decimal
    contracted: Decimal
    tolerance: Decimal | None  # fraction; None: the product defines no tolerance
    allowed: Decimal  # absolute band either side

    @property
    def difference(self) -> Decimal:
        return self.delivered - self.contracted

    @property
    def within_tolerance(self) -> bool:
        return abs(self.difference) <= self.allowed

    @property
    def shortfall(self) -> Decimal:
        """Quantity missing beyond the tolerance band (zero if none)."""
        return max(self.contracted - self.allowed - self.delivered, Decimal(0))

    @property
    def excess(self) -> Decimal:
        """Quantity delivered beyond the tolerance band (zero if none)."""
        return max(self.delivered - self.contracted - self.allowed, Decimal(0))

    @property
    def suggested_failure(self) -> str | None:
        """The :class:`~.failures.FailureKind` value to record if the delivery is not accepted as is."""
        return "quantity_shortfall" if self.shortfall else None


def quantity_variance(terms: DeliveryAdjustmentTerms | None, *, delivered, contracted) -> QuantityVariance:
    """Measure ``delivered`` against ``contracted`` and the product's tolerance; never raises for a variance."""
    delivered = exact_decimal(delivered, "delivered", positive=True)
    contracted = exact_decimal(contracted, "contracted", positive=True, allow_zero=False)
    tolerance = terms.quantity_tolerance if terms is not None else None
    allowed = contracted * tolerance if tolerance is not None else Decimal(0)
    return QuantityVariance(delivered=delivered, contracted=contracted, tolerance=tolerance, allowed=allowed)


def delivered_quantity(terms: DeliveryAdjustmentTerms | None, *, delivered, contracted) -> Decimal:
    """The quantity invoiced: the delivered quantity, checked against the contract quantity and its tolerance."""
    delivered = exact_decimal(delivered, "delivered", positive=True, allow_zero=False)
    contracted = exact_decimal(contracted, "contracted", positive=True, allow_zero=False)
    tolerance = terms.quantity_tolerance if terms is not None else None
    if tolerance is None:
        if delivered != contracted:
            raise InvalidFuturesQuantityError(
                f"Delivered {delivered} differs from the contract quantity {contracted} and no tolerance is defined")
        return delivered
    if abs(delivered - contracted) > contracted * tolerance:
        raise InvalidFuturesQuantityError(
            f"Delivered {delivered} is outside {contracted} ± {tolerance * 100}%; treat it as a delivery failure")
    return delivered
