"""Fertiliser forwards: seasonal and forward bulk fertiliser procurement.

A fertiliser is sold on a guaranteed nutrient analysis (N-P2O5-K2O-S, in
percent by mass, e.g. urea 46-0-0). Procurement is seasonal: delivery must
fall within the agreed application season. Nutrient deficits against the
guarantee reduce the price pro rata to the nutrient units lost; surpluses are
not paid for unless the contract says so.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.industrial.fertilisers import FertiliserType
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["FertiliserForward", "FertiliserType", "NutrientAnalysis"]

_NUTRIENTS = ("N", "P2O5", "K2O", "S")


@dataclass(frozen=True, slots=True)
class NutrientAnalysis:
    """Nutrient content in percent by mass."""

    N: Decimal = Decimal(0)
    P2O5: Decimal = Decimal(0)
    K2O: Decimal = Decimal(0)
    S: Decimal = Decimal(0)

    def __post_init__(self):
        for name in _NUTRIENTS:
            value = _exact_decimal(getattr(self, name), name)
            if value < 0:
                raise ForwardValidationError(f"{name} cannot be negative")
            object.__setattr__(self, name, value)
        if self.total > 100:
            raise ForwardValidationError("Nutrient content cannot exceed 100 percent")

    @property
    def total(self) -> Decimal:
        return sum((getattr(self, n) for n in _NUTRIENTS), Decimal(0))

    def as_dict(self) -> Mapping[str, Decimal]:
        return {n: getattr(self, n) for n in _NUTRIENTS}

    @property
    def label(self) -> str:
        grade = "-".join(f"{getattr(self, n).normalize():f}" for n in _NUTRIENTS[:3])
        return grade + (f"-{self.S.normalize():f}S" if self.S else "")


@dataclass(frozen=True, slots=True, kw_only=True)
class FertiliserForward(IndustrialForward):
    product: FertiliserType
    guaranteed: NutrientAnalysis
    season: str
    season_start: date
    season_end: date
    pay_for_surplus: bool = False

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "product", FertiliserType(self.product))
        if not isinstance(self.guaranteed, NutrientAnalysis) or self.guaranteed.total == 0:
            raise ForwardValidationError("State the guaranteed nutrient analysis")
        object.__setattr__(self, "season", _text(self.season, "season"))
        if not isinstance(self.season_start, date) or not isinstance(self.season_end, date) \
                or self.season_end < self.season_start:
            raise ForwardValidationError("A season needs dates with end on or after start")
        self.require_quantity_unit(is_mass, "a mass")
        terms = self.instrument.delivery_terms
        if self.physical and terms.delivery_start is not None and terms.delivery_end is not None and not (
                self.season_start <= terms.delivery_start and terms.delivery_end <= self.season_end):
            raise ForwardValidationError(f"Delivery must fall within the {self.season} season")

    def nutrient_quantities(self, product: QuantityAmount) -> dict[str, QuantityAmount]:
        """Nutrient mass contained in ``product`` at the guaranteed analysis."""
        return {name: product.scaled(value / 100) for name, value in self.guaranteed.as_dict().items() if value}

    def deficits(self, measured: NutrientAnalysis) -> dict[str, Decimal]:
        return {name: value - getattr(measured, name) for name, value in self.guaranteed.as_dict().items()
                if getattr(measured, name) < value}

    def price_adjustment(self, measured: NutrientAnalysis, *, unit_price) -> Decimal:
        """Signed per-unit adjustment: unit price x net nutrient units gained or lost / guaranteed units."""
        if not isinstance(measured, NutrientAnalysis):
            raise ForwardValidationError("Expected a measured nutrient analysis")
        price = _exact_decimal(unit_price, "unit price")
        change = Decimal(0)
        for name, guaranteed in self.guaranteed.as_dict().items():
            difference = getattr(measured, name) - guaranteed
            if difference < 0 or (self.pay_for_surplus and guaranteed):
                change += difference
        return price * change / self.guaranteed.total
