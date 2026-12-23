"""Petrochemical forwards: olefins, aromatics and feedstocks.

The product's category is inferred for well-known products and must agree
with any category supplied. Feedstock-linked consideration is built with
:func:`~.common.cost_indexed_price`; ``feedstock_references`` names the
feedstocks it follows.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...spot.industrial.petrochemicals import PetrochemicalType
from ..commodity import fraction, is_mass, is_volume, references
from ..exceptions import ForwardValidationError
from .common import IndustrialForward

__all__ = ["KNOWN_PRODUCTS", "PetrochemicalDelivery", "PetrochemicalForward", "PetrochemicalType"]

KNOWN_PRODUCTS = {
    **dict.fromkeys(("ethylene", "propylene", "butadiene", "butylene"), PetrochemicalType.OLEFIN),
    **dict.fromkeys(("benzene", "toluene", "xylene", "paraxylene", "orthoxylene", "styrene"),
                    PetrochemicalType.AROMATIC),
    **dict.fromkeys(("naphtha", "ethane", "propane", "butane", "condensate", "gasoil"), PetrochemicalType.FEEDSTOCK),
}


class PetrochemicalDelivery(StrEnum):
    PIPELINE = "pipeline"
    CARGO = "cargo"
    BARGE = "barge"
    RAIL = "rail"
    TRUCK = "truck"
    TANK_TRANSFER = "tank_transfer"


@dataclass(frozen=True, slots=True, kw_only=True)
class PetrochemicalForward(IndustrialForward):
    product: str
    category: PetrochemicalType | None = None
    delivery_mode: PetrochemicalDelivery = PetrochemicalDelivery.CARGO
    minimum_purity: Decimal | None = None
    feedstock_references: tuple[str, ...] = ()

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        product = self.product.strip().lower() if isinstance(self.product, str) else ""
        if not product:
            raise ForwardValidationError("Name the petrochemical product")
        object.__setattr__(self, "product", product)
        known = KNOWN_PRODUCTS.get(product)
        category = None if self.category is None else PetrochemicalType(self.category)
        if known and category not in (None, known):
            raise ForwardValidationError(f"{product} is an {known.value}, not {category.value}")
        if category is None and known is None:
            raise ForwardValidationError(f"State the category of {product}")
        object.__setattr__(self, "category", category or known)
        object.__setattr__(self, "delivery_mode", PetrochemicalDelivery(self.delivery_mode))
        if self.minimum_purity is not None:
            object.__setattr__(self, "minimum_purity", fraction(self.minimum_purity, "minimum purity"))
        object.__setattr__(self, "feedstock_references", references(self.feedstock_references, "feedstock"))
        if self.feedstock_references and self.category is PetrochemicalType.FEEDSTOCK:
            raise ForwardValidationError("A feedstock cannot be priced off feedstocks")
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a mass or volume")

    def purity_problem(self, measured) -> str | None:
        if self.minimum_purity is None:
            return None
        value = _exact_decimal(measured, "purity")
        if value < self.minimum_purity:
            return f"purity {value} is below the minimum {self.minimum_purity}"
        return None
