"""Grain forwards: crop year, bushels or tonnes, moisture shrink and protein schedules.

A bushel is a volume, but grain trades by a contractual bushel weight (for
example 60 lb of wheat). Converting between bushels and mass always uses the
contract's ``bushel_weight``; there is no built-in density per grain.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...spot.agriculture.grains import Grain
from ..commodity import is_mass, is_volume, positive
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import AgriculturalForward

__all__ = ["Grain", "GrainForward", "MoistureShrink", "ProteinSchedule"]


def _pct(value, name):
    result = _exact_decimal(value, name)
    if not 0 <= result <= 100:
        raise ForwardValidationError(f"{name} must be a percentage")
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class MoistureShrink:
    """``shrink_per_point`` percent of weight is deducted per point of moisture above ``base_pct``."""

    base_pct: Decimal
    shrink_per_point: Decimal
    rejection_pct: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "base_pct", _pct(self.base_pct, "base moisture"))
        object.__setattr__(self, "shrink_per_point", positive(self.shrink_per_point, "shrink per point"))
        if self.rejection_pct is not None:
            object.__setattr__(self, "rejection_pct", _pct(self.rejection_pct, "moisture rejection"))
            if self.rejection_pct <= self.base_pct:
                raise ForwardValidationError("The rejection moisture must exceed the base")

    def factor(self, moisture_pct) -> Decimal:
        moisture = _pct(moisture_pct, "moisture")
        if self.rejection_pct is not None and moisture > self.rejection_pct:
            raise ForwardValidationError(f"Moisture {moisture}% exceeds the rejection level")
        shrink = max(moisture - self.base_pct, Decimal(0)) * self.shrink_per_point / 100
        if shrink >= 1:
            raise ForwardValidationError("Moisture shrink removes the whole quantity")
        return 1 - shrink


@dataclass(frozen=True, slots=True, kw_only=True)
class ProteinSchedule:
    """Per-unit premium per whole ``step_pct`` above ``base_pct``, discount per step below."""

    base_pct: Decimal
    step_pct: Decimal
    premium_per_step: Decimal
    discount_per_step: Decimal
    minimum_pct: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "base_pct", _pct(self.base_pct, "base protein"))
        object.__setattr__(self, "step_pct", positive(self.step_pct, "protein step"))
        for name in ("premium_per_step", "discount_per_step"):
            value = _exact_decimal(getattr(self, name), name)
            if value < 0:
                raise ForwardValidationError(f"{name} is stated as a positive amount")
            object.__setattr__(self, name, value)
        if self.minimum_pct is not None:
            object.__setattr__(self, "minimum_pct", _pct(self.minimum_pct, "minimum protein"))

    def adjustment(self, protein_pct) -> Decimal:
        protein = _pct(protein_pct, "protein")
        if self.minimum_pct is not None and protein < self.minimum_pct:
            raise ForwardValidationError(f"Protein {protein}% is below the contractual minimum")
        steps = (abs(protein - self.base_pct) / self.step_pct).to_integral_value(rounding=ROUND_FLOOR)
        return steps * (self.premium_per_step if protein >= self.base_pct else -self.discount_per_step)


@dataclass(frozen=True, slots=True, kw_only=True)
class GrainForward(AgriculturalForward):
    grain: Grain
    bushel_weight: QuantityAmount | None = None
    moisture: MoistureShrink | None = None
    protein: ProteinSchedule | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "grain", Grain(self.grain))
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a mass or bushels")
        self.require_price_basis("kg", "bushel")
        if self.bushel_weight is not None and (
                not isinstance(self.bushel_weight, QuantityAmount) or not is_mass(self.bushel_weight.unit)
                or self.bushel_weight.magnitude <= 0):
            raise ForwardValidationError("The bushel weight is a positive mass")
        terms = self.instrument.pricing_terms
        if self.bushel_weight is None and (is_volume(self.quantity_unit) or not Q_(
                1, terms.quotation_unit.split("/", 1)[1]).is_compatible_with("kg")):
            raise ForwardValidationError("Trading in bushels needs the contractual bushel weight")
        for name, kind in (("moisture", MoistureShrink), ("protein", ProteinSchedule)):
            if getattr(self, name) is not None and not isinstance(getattr(self, name), kind):
                raise ForwardValidationError(f"Expected a {kind.__name__}")

    def to_mass(self, quantity: QuantityAmount, unit: str = "tonne") -> QuantityAmount:
        if is_mass(quantity.unit):
            return quantity.to(unit)
        if self.bushel_weight is None:
            raise ForwardValidationError("No bushel weight is agreed")
        bushels = quantity.to("bushel").magnitude
        return QuantityAmount(bushels * self.bushel_weight.to(unit).magnitude, unit)

    def to_bushels(self, quantity: QuantityAmount) -> QuantityAmount:
        if is_volume(quantity.unit):
            return quantity.to("bushel")
        if self.bushel_weight is None:
            raise ForwardValidationError("No bushel weight is agreed")
        return QuantityAmount.from_fraction(
            quantity.to(self.bushel_weight.unit).exact / self.bushel_weight.exact, "bushel")

    def payable_quantity(self, gross: QuantityAmount, *, moisture_pct) -> QuantityAmount:
        """Gross quantity after moisture shrink."""
        if self.moisture is None:
            raise ForwardValidationError("No moisture shrink is agreed")
        return gross.scaled(self.moisture.factor(moisture_pct))

    def protein_adjustment(self, protein_pct) -> Decimal:
        if self.protein is None:
            raise ForwardValidationError("No protein schedule is agreed")
        return self.protein.adjustment(protein_pct)
