"""Vegetable oil forwards: bulk cargoes, future production and grade specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.agriculture.vegetable_oils import VegetableOil
from ..commodity import is_mass, positive
from ..delivery import CargoTerms
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["OilQualityAllowance", "VegetableOil", "VegetableOilForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class OilQualityAllowance:
    """Above ``maximum_pct`` of ``attribute`` (FFA, moisture and impurities...), a per-unit
    discount of ``discount_per_point`` per point; above ``rejection_pct`` the cargo is rejectable."""

    attribute: str
    maximum_pct: Decimal
    discount_per_point: Decimal
    rejection_pct: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "attribute", _text(self.attribute, "attribute"))
        object.__setattr__(self, "maximum_pct", positive(self.maximum_pct, "maximum"))
        object.__setattr__(self, "discount_per_point", positive(self.discount_per_point, "discount"))
        if self.rejection_pct is not None:
            object.__setattr__(self, "rejection_pct", positive(self.rejection_pct, "rejection level"))
            if self.rejection_pct <= self.maximum_pct:
                raise ForwardValidationError("The rejection level must exceed the maximum")


@dataclass(frozen=True, slots=True, kw_only=True)
class VegetableOilForward(AgriculturalForward):
    oil: VegetableOil
    grade: str
    allowances: tuple[OilQualityAllowance, ...] = ()
    cargo: CargoTerms | None = None
    production_source: str | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "oil", VegetableOil(self.oil))
        object.__setattr__(self, "grade", _text(self.grade, "grade"))
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        object.__setattr__(self, "allowances", tuple(self.allowances))
        if any(not isinstance(a, OilQualityAllowance) for a in self.allowances):
            raise ForwardValidationError("Expected quality allowances")
        if len({a.attribute for a in self.allowances}) != len(self.allowances):
            raise ForwardValidationError("One allowance per attribute")
        if self.cargo is not None:
            if not isinstance(self.cargo, CargoTerms):
                raise ForwardValidationError("Expected cargo terms")
            self.require_physical("Bulk cargo delivery")
        if self.production_source is not None:
            object.__setattr__(self, "production_source", _text(self.production_source, "production source"))

    def quality_discount(self, measurements) -> tuple[Decimal, tuple[str, ...]]:
        """The per-unit discount and any rejectable attributes for measured percentages."""
        discount, rejectable = Decimal(0), []
        for allowance in self.allowances:
            if allowance.attribute not in measurements:
                raise ForwardValidationError(f"Missing {allowance.attribute} measurement")
            value = _exact_decimal(measurements[allowance.attribute], allowance.attribute)
            if allowance.rejection_pct is not None and value > allowance.rejection_pct:
                rejectable.append(allowance.attribute)
            discount += max(value - allowance.maximum_pct, Decimal(0)) * allowance.discount_per_point
        return discount, tuple(rejectable)
