"""Refined product forwards: seasonal grades, quality limits, regional grades and batches.

Covers gasoline, diesel, gasoil, jet fuel, fuel oil, marine fuels, naphtha,
blending components, bitumen and petroleum coke (the product list is
Spot's :class:`RefinedProduct`).

* :class:`SeasonalSpecification` switches the applicable specification by
  date (summer and winter gasoline grades, for example). Seasons must cover
  the delivery period without overlapping.
* Sulphur limits, density ranges and blending characteristics are
  :class:`QualityLimit` records; :func:`sulphur_limit` and
  :func:`density_range` build the common ones.
* :class:`RegionalGrade` adds region-specific limits and grade identity.
* Location premiums and discounts are price adjustments added to the
  contract's own price rule with :meth:`RefinedProductForward.priced_terms`.
* Quality substitution uses the flexibility layer's
  :class:`ProductSubstitutionRight`, so elections, deadlines and consent
  follow one set of rules.
* :class:`BatchSize` checks each delivery batch against agreed minimum,
  maximum and increment.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from ...base.references import GradeReference
from ...specifications.identifiers import _text
from ...spot.energy.refined_products import RefinedProduct
from ...spot.pricing import PriceAdjustment
from ..exceptions import ForwardValidationError
from ..flexibility.substitution import ProductSubstitutionRight
from ..quantities.fixed import QuantityAmount
from .common import (
    EnergyForward,
    QualityCheck,
    QualityLimit,
    adjusted_price,
    check_quality,
    is_mass,
    is_volume,
)

__all__ = [
    "BatchSize",
    "RefinedProduct",
    "RefinedProductForward",
    "RegionalGrade",
    "SeasonalSpecification",
    "density_range",
    "specification_on",
    "sulphur_limit",
]

_MASS_PRICED = frozenset({RefinedProduct.BITUMEN, RefinedProduct.PETROLEUM_COKE})


def sulphur_limit(maximum, *, unit: str = "mg/kg", reference: str = "") -> QualityLimit:
    return QualityLimit(attribute_id="sulphur", unit=unit, maximum=maximum, reference=reference)


def density_range(minimum=None, maximum=None, *, unit: str = "kg/m^3", reference: str = "at 15 degC") -> QualityLimit:
    return QualityLimit(attribute_id="density", unit=unit, minimum=minimum, maximum=maximum, reference=reference)


@dataclass(frozen=True, slots=True, kw_only=True)
class SeasonalSpecification:
    """A specification applying each year from ``start`` (month, day) up to ``end`` (exclusive).

    A season may wrap the year end, such as winter from (10, 1) to (4, 1).
    """

    label: str
    specification_id: str
    start: tuple[int, int]
    end: tuple[int, int]
    limits: tuple[QualityLimit, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "label", _text(self.label, "season"))
        object.__setattr__(self, "specification_id", _text(self.specification_id, "specification"))
        for name in ("start", "end"):
            month, day = getattr(self, name)
            date(2024, month, day)  # validates, allowing 29 February
        if tuple(self.start) == tuple(self.end):
            raise ForwardValidationError("A season must have different start and end days")
        object.__setattr__(self, "limits", tuple(self.limits))
        if any(not isinstance(limit, QualityLimit) for limit in self.limits):
            raise ForwardValidationError("Expected quality limits")

    def applies_on(self, day: date) -> bool:
        key = (day.month, day.day)
        start, end = tuple(self.start), tuple(self.end)
        return start <= key < end if start < end else key >= start or key < end


def specification_on(seasons: Iterable[SeasonalSpecification], day: date) -> SeasonalSpecification:
    """The single seasonal specification in force on ``day``."""
    matches = [season for season in seasons if season.applies_on(day)]
    if not matches:
        raise ForwardValidationError(f"No seasonal specification covers {day}")
    if len(matches) > 1:
        raise ForwardValidationError(f"Seasonal specifications overlap on {day}")
    return matches[0]


@dataclass(frozen=True, slots=True, kw_only=True)
class RegionalGrade:
    region: str
    grade: GradeReference
    specification_id: str
    limits: tuple[QualityLimit, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "region", _text(self.region, "region"))
        object.__setattr__(self, "specification_id", _text(self.specification_id, "specification"))
        if not isinstance(self.grade, GradeReference):
            raise ForwardValidationError("A regional grade needs a grade reference")
        object.__setattr__(self, "limits", tuple(self.limits))
        if any(not isinstance(limit, QualityLimit) for limit in self.limits):
            raise ForwardValidationError("Expected quality limits")


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchSize:
    """Agreed size of each delivery batch: ``minimum <= batch <= maximum``, in steps of ``increment``."""

    minimum: QuantityAmount
    maximum: QuantityAmount
    increment: QuantityAmount | None = None

    def __post_init__(self):
        if not isinstance(self.minimum, QuantityAmount) or not isinstance(self.maximum, QuantityAmount):
            raise ForwardValidationError("Batch sizes are quantity amounts")
        self.minimum.compatible(self.maximum)
        if self.maximum.to(self.minimum.unit).magnitude < self.minimum.magnitude or self.minimum.magnitude <= 0:
            raise ForwardValidationError("Batch minimum must be positive and not exceed the maximum")
        if self.increment is not None and self.increment.to(self.minimum.unit).magnitude <= 0:
            raise ForwardValidationError("A batch increment must be positive")

    def violation(self, batch: QuantityAmount) -> str | None:
        size = batch.to(self.minimum.unit).magnitude
        if size < self.minimum.magnitude:
            return f"batch {size} {self.minimum.unit} is below the minimum {self.minimum.magnitude}"
        if size > self.maximum.to(self.minimum.unit).magnitude:
            return f"batch {size} {self.minimum.unit} is above the maximum"
        if self.increment is not None:
            step = self.increment.to(self.minimum.unit).magnitude
            if (size - self.minimum.magnitude) % step:
                return f"batch {size} {self.minimum.unit} is not in steps of {step}"
        return None

    def violations(self, batches: Iterable[QuantityAmount]) -> dict[int, str]:
        return {i: problem for i, batch in enumerate(batches) if (problem := self.violation(batch))}


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinedProductForward(EnergyForward):
    product: RefinedProduct
    seasonal_specifications: tuple[SeasonalSpecification, ...] = ()
    quality_limits: tuple[QualityLimit, ...] = ()
    regional_grades: tuple[RegionalGrade, ...] = ()
    delivery_region: str | None = None
    location_adjustments: tuple[PriceAdjustment, ...] = ()
    substitution: ProductSubstitutionRight | None = None
    batch_size: BatchSize | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "product", RefinedProduct(self.product))
        for name in ("seasonal_specifications", "quality_limits", "regional_grades", "location_adjustments"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if any(not isinstance(s, SeasonalSpecification) for s in self.seasonal_specifications):
            raise ForwardValidationError("Expected seasonal specifications")
        if any(not isinstance(limit, QualityLimit) for limit in self.quality_limits):
            raise ForwardValidationError("Expected quality limits")
        if any(not isinstance(g, RegionalGrade) for g in self.regional_grades):
            raise ForwardValidationError("Expected regional grades")
        regions = [g.region for g in self.regional_grades]
        if len(set(regions)) != len(regions):
            raise ForwardValidationError("One regional grade per region")
        if self.delivery_region is not None:
            _text(self.delivery_region, "delivery region")
            if regions and self.delivery_region not in regions:
                raise ForwardValidationError(f"No grade is agreed for region {self.delivery_region}")
        if any(not isinstance(a, PriceAdjustment) or a.kind != "location" for a in self.location_adjustments):
            raise ForwardValidationError("Location premiums and discounts are location price adjustments")
        if self.substitution is not None and not isinstance(self.substitution, ProductSubstitutionRight):
            raise ForwardValidationError("Expected a product substitution right")
        if self.batch_size is not None and not isinstance(self.batch_size, BatchSize):
            raise ForwardValidationError("Expected a batch size")
        if self.product in _MASS_PRICED:
            self.require_price_basis("kg")
        else:
            self.require_price_basis("bbl", "kg")
        self.require_quantity_unit(lambda u: is_volume(u) or is_mass(u), "a volume or mass")
        self._check_season_coverage()

    def _check_season_coverage(self):
        """Seasons must not overlap, and must cover every delivery day when any is given."""
        if not self.seasonal_specifications:
            return
        terms = self.instrument.delivery_terms
        start, end = terms.delivery_start, terms.delivery_end
        if start is None or end is None:
            return
        from datetime import timedelta

        day = start
        while day <= end:
            specification_on(self.seasonal_specifications, day)
            day += timedelta(days=1)

    # -- quality --------------------------------------------------------------

    @property
    def regional_grade(self) -> RegionalGrade | None:
        if self.delivery_region is None:
            return None
        return next((g for g in self.regional_grades if g.region == self.delivery_region), None)

    def specification_on(self, day: date) -> SeasonalSpecification | None:
        return specification_on(self.seasonal_specifications, day) if self.seasonal_specifications else None

    def limits_on(self, day: date) -> tuple[QualityLimit, ...]:
        """Base limits, then seasonal, then regional ones; the strictest of each attribute applies."""
        limits = list(self.quality_limits)
        season = self.specification_on(day)
        if season is not None:
            limits.extend(season.limits)
        regional = self.regional_grade
        if regional is not None:
            limits.extend(regional.limits)
        return tuple(limits)

    def check_quality(self, day: date, measurements: Mapping[str, object]) -> QualityCheck:
        return check_quality(self.limits_on(day), measurements)

    # -- pricing and batches --------------------------------------------------

    def priced_terms(self):
        """The contract price rule plus agreed location premiums and discounts."""
        return adjusted_price(self.instrument.pricing_terms, self.location_adjustments)

    def check_batches(self, batches: Iterable[QuantityAmount]) -> dict[int, str]:
        if self.batch_size is None:
            raise ForwardValidationError("No agreed batch size")
        return self.batch_size.violations(batches)
