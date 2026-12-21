"""Dairy purchases and explicit milk-component price formulas."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ....core.units.assays.agriculture.dairy import DairyProductAssay, MilkQualitySpec
from ...payoffs.expressions import Constant
from ..exceptions import SpotValidationError
from ..pricing import component_price
from .common import AgriculturalSpot, reference_volume


class DairyProduct(StrEnum):
    MILK = "milk"
    BUTTER = "butter"
    CHEESE = "cheese"
    MILK_POWDER = "milk_powder"


@dataclass(frozen=True, slots=True, kw_only=True)
class DairySpot(AgriculturalSpot):
    product: DairyProduct
    assay: DairyProductAssay | None = None
    quality_types = (MilkQualitySpec,)

    def __post_init__(self):
        AgriculturalSpot.__post_init__(self)
        object.__setattr__(self, "product", DairyProduct(self.product))
        if self.quality and self.product != DairyProduct.MILK:
            raise SpotValidationError("Milk composition requires a milk purchase")
        if self.assay is not None:
            allowed = ("smp", "wmp") if self.product == DairyProduct.MILK_POWDER else (self.product.value,)
            if not isinstance(self.assay, DairyProductAssay) or self.assay.commodity not in allowed:
                raise SpotValidationError("Dairy product and assay differ")


def milk_component_price(quality: MilkQualitySpec, rates, *, currency, milk_unit):
    """Create Spot pricing terms from supplied currency-per-mass rates for disjoint components."""
    if not isinstance(quality, MilkQualitySpec):
        raise SpotValidationError("Expected milk composition measurements")
    masses = quality.component_masses(reference_volume(Q_(Decimal(1), milk_unit)), target_unit="kg")
    if not rates or set(rates) - masses.keys():
        raise SpotValidationError("Supply recognised milk component rates")
    if (
        ("total_solids" in rates and len(rates) > 1)
        or ("milk_solids" in rates and {"butterfat", "protein", "solids_not_fat"} & rates.keys())
        or ("solids_not_fat" in rates and {"protein", "lactose"} & rates.keys())
    ):
        raise SpotValidationError("Overlapping milk components")
    quote = f"{currency}/{milk_unit}"
    parts = []
    for name, rate in sorted(rates.items()):
        amount = (masses[name] * rate).to(currency).magnitude
        parts.append((1, Constant(amount, quote)))
    return component_price(parts, currency=currency, quotation_unit=quote)
