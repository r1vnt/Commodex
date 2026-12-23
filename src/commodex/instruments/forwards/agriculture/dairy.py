"""Dairy forwards: fixed or component-linked future consideration.

A component-linked contract pays agreed rates per kilogram of milk
components (butterfat, protein, lactose, solids-not-fat or total solids),
measured on each delivery. Overlapping components are rejected, so nothing is
paid twice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType

from ...cashflows.money import Money, _exact_decimal
from ...spot.agriculture.dairy import DairyProduct
from ..commodity import is_mass
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import AgriculturalForward

__all__ = ["MILK_COMPONENTS", "DairyForward", "DairyProduct"]

MILK_COMPONENTS = frozenset({"butterfat", "protein", "lactose", "solids_not_fat", "total_solids"})
_OVERLAPS = (
    ("total_solids", MILK_COMPONENTS - {"total_solids"}),
    ("solids_not_fat", frozenset({"protein", "lactose"})),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DairyForward(AgriculturalForward):
    product: DairyProduct
    component_rates: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "product", DairyProduct(self.product))
        self.require_quantity_unit(is_mass, "a mass")
        rates = {k: _exact_decimal(v, f"{k} rate") for k, v in dict(self.component_rates).items()}
        if set(rates) - MILK_COMPONENTS:
            raise ForwardValidationError(f"Unknown milk components {sorted(set(rates) - MILK_COMPONENTS)}")
        for whole, parts in _OVERLAPS:
            if whole in rates and parts & rates.keys():
                raise ForwardValidationError(f"{whole} overlaps {sorted(parts & rates.keys())}")
        if rates and self.product is not DairyProduct.MILK:
            raise ForwardValidationError("Component pricing applies to milk")
        if not rates:
            self.require_price_basis("kg")
        object.__setattr__(self, "component_rates", MappingProxyType(rates))

    @property
    def component_linked(self) -> bool:
        return bool(self.component_rates)

    def consideration(self, milk: QuantityAmount, *, composition: Mapping[str, object] | None = None,
                      unit_price=None) -> Money:
        """Component value from measured percentages, or quantity x the fixed unit price."""
        currency = self.instrument.pricing_terms.currency
        if not self.component_linked:
            if unit_price is None:
                raise MissingForwardInputError("Supply the contract unit price")
            billed = milk.to(self.instrument.pricing_terms.quotation_unit.split("/", 1)[1])
            return Money(amount=billed.magnitude * _exact_decimal(unit_price, "unit price"), currency=currency)
        composition = dict(composition or {})
        if missing := set(self.component_rates) - set(composition):
            raise MissingForwardInputError(f"Missing component measurements {sorted(missing)}")
        kg = milk.to("kg").magnitude
        total = sum((kg * _exact_decimal(composition[name], name) / 100 * rate
                     for name, rate in self.component_rates.items()), Decimal(0))
        return Money(amount=total, currency=currency)
