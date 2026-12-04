"""Commodex assays metals refined_metals implementation and public interfaces."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
import pint

from commodex.core.units.assays.base import MaterialSpecification


@dataclass(frozen=True, slots=True, kw_only=True)
class RefinedMetalAssay(MaterialSpecification):
    metal: str

    def __post_init__(self):
        from commodex.core.units.assays.base import MaterialSpecification
        MaterialSpecification.__post_init__(self)
        if self.metal not in {"Cu", "Zn", "Ni", "Pb", "Sn", "Al"}:
            raise ValueError("Refined metal must be Cu, Zn, Ni, Pb, Sn or Al.")
        if self.composition is None or self.composition.fraction(self.metal) <= 0:
            raise ValueError("Declare a positive assayed metal purity.")

    def fine_mass(self, quantity):
        return self.contained_mass(quantity, component=self.metal)

    def gross_mass_from_fine(self, quantity):
        from commodex.core.units.assays.base import scale_mass
        return scale_mass(quantity, 1 / self.composition.fraction(self.metal))


from commodex.core.units.assays.base import install_api
_generated_exports = install_api(globals(), (RefinedMetalAssay,))

# Explicit bindings declare the named functions installed by the shared factory.
convert_refined_metal = globals()['convert_refined_metal']
create_refined_metal_context = globals()['create_refined_metal_context']

__all__ = ('RefinedMetalAssay', 'convert_refined_metal', 'create_refined_metal_context')
