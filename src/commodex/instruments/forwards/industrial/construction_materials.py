"""Construction material forwards: cement, aggregates and raw materials.

Construction supply is usually called off to named sites over a project.
Each site carries a haulage adjustment to the ex-works price, and every
call-off must meet the order terms (minimum load, multiples, notice). The
product standard (e.g. a cement strength class) is a contractual reference.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.industrial.construction_materials import ConstructionMaterial
from ...spot.pricing import PriceAdjustment, location_adjustment
from ..commodity import is_mass, is_volume, references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward, OrderTerms

__all__ = ["ConstructionMaterial", "ConstructionMaterialForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstructionMaterialForward(IndustrialForward):
    material: ConstructionMaterial
    standard_reference: str
    sites: tuple[str, ...] = ()
    haulage: Mapping[str, Decimal] = field(default_factory=dict)
    call_off: OrderTerms | None = None

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "material", ConstructionMaterial(self.material))
        object.__setattr__(self, "standard_reference", _text(self.standard_reference, "product standard"))
        object.__setattr__(self, "sites", references(self.sites, "site"))
        haulage = {_text(k, "site"): _exact_decimal(v, f"{k} haulage") for k, v in dict(self.haulage).items()}
        if stray := set(haulage) - set(self.sites):
            raise ForwardValidationError(f"Haulage rates for unlisted sites {sorted(stray)}")
        object.__setattr__(self, "haulage", MappingProxyType(haulage))
        if self.call_off is not None:
            if not isinstance(self.call_off, OrderTerms):
                raise ForwardValidationError("Expected call-off order terms")
            self.require_physical("call-off")
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a mass or volume")

    def site_adjustment(self, site: str) -> PriceAdjustment | None:
        """The site's haulage as a location adjustment for :func:`~..commodity.adjusted_price`."""
        if site not in self.sites:
            raise ForwardValidationError(f"{site} is not a contracted delivery site")
        rate = self.haulage.get(site)
        return None if rate is None else location_adjustment(rate, f"haulage:{site}")

    def call_off_problems(self, site: str, quantity: QuantityAmount, *, ordered_on: date,
                          delivery_date: date) -> tuple[str, ...]:
        found = [] if site in self.sites else [f"{site} is not a contracted delivery site"]
        if self.call_off is not None:
            found.extend(self.call_off.problems(quantity, ordered_on=ordered_on, delivery_date=delivery_date))
        terms = self.instrument.delivery_terms
        if terms.delivery_start and terms.delivery_end and not terms.delivery_start <= delivery_date <= terms.delivery_end:
            found.append(f"delivery on {delivery_date} is outside the supply period")
        return tuple(found)
