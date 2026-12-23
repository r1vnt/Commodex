"""Battery metal forwards: lithium, cobalt, nickel, manganese and their compounds.

Battery materials are often quoted on a contained basis: lithium carbonate
equivalent, contained cobalt or contained nickel. The conversion between
compound mass and contained basis is a supplied contractual factor, never a
built-in stoichiometric constant. Intermediates such as cobalt hydroxide are
commonly priced as a payable percentage of a metal benchmark.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import QualityCheck, QualityLimit, check_quality, fraction
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import MetalDeliveryTerms, MetalForward

__all__ = ["BatteryMaterial", "BatteryMetalForward", "ContainedBasis"]


class BatteryMaterial(StrEnum):
    LITHIUM_CARBONATE = "lithium_carbonate"
    LITHIUM_HYDROXIDE = "lithium_hydroxide"
    SPODUMENE_CONCENTRATE = "spodumene_concentrate"
    COBALT_METAL = "cobalt_metal"
    COBALT_HYDROXIDE = "cobalt_hydroxide"
    COBALT_SULPHATE = "cobalt_sulphate"
    NICKEL_SULPHATE = "nickel_sulphate"
    NICKEL_MATTE = "nickel_matte"
    MIXED_HYDROXIDE_PRECIPITATE = "mixed_hydroxide_precipitate"
    MANGANESE_SULPHATE = "manganese_sulphate"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContainedBasis:
    """``factor`` units of the contained basis per unit of compound, e.g. 0.2 contained Co in hydroxide."""

    basis: str
    factor: Decimal
    reference: str

    def __post_init__(self):
        object.__setattr__(self, "basis", _text(self.basis, "contained basis"))
        factor = fraction(self.factor, "contained factor")
        if factor == 0:
            raise ForwardValidationError("A contained factor must be positive")
        object.__setattr__(self, "factor", factor)
        object.__setattr__(self, "reference", _text(self.reference, "basis reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class BatteryMetalForward(MetalForward):
    material: BatteryMaterial
    chemical_form: str
    contained: ContainedBasis | None = None
    payable_fraction: Decimal | None = None
    specification: tuple[QualityLimit, ...] = ()
    delivery: MetalDeliveryTerms | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "material", BatteryMaterial(self.material))
        object.__setattr__(self, "chemical_form", _text(self.chemical_form, "chemical form"))
        if self.contained is not None and not isinstance(self.contained, ContainedBasis):
            raise ForwardValidationError("Expected a contained basis")
        if self.payable_fraction is not None:
            payable = fraction(self.payable_fraction, "payable fraction")
            if payable == 0:
                raise ForwardValidationError("A payable fraction must be positive")
            object.__setattr__(self, "payable_fraction", payable)
        object.__setattr__(self, "specification", tuple(self.specification))
        if any(not isinstance(limit, QualityLimit) for limit in self.specification):
            raise ForwardValidationError("Expected quality limits")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")

    def contained_quantity(self, compound: QuantityAmount) -> QuantityAmount:
        if self.contained is None:
            raise ForwardValidationError("No contained basis is agreed")
        return compound.scaled(self.contained.factor)

    def payable_price(self, metal_price) -> Decimal:
        """The material price as the agreed payable percentage of a metal benchmark price."""
        if self.payable_fraction is None:
            raise ForwardValidationError("No payable percentage is agreed")
        return _exact_decimal(metal_price, "metal price") * self.payable_fraction

    def check_specification(self, measurements: Mapping[str, object]) -> QualityCheck:
        return check_quality(self.specification, measurements)
