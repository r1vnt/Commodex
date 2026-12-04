"""Commodex assays industrial industrial_minerals implementation and public interfaces."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
import pint

from commodex.core.units.assays.base import MaterialSpecification


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialMineralAssay(MaterialSpecification):
    mineral: str

    def __post_init__(self):
        from commodex.core.units.assays.base import MaterialSpecification
        from commodex.core.units.assays.energy.petroleum import _converters_petroleum_text
        MaterialSpecification.__post_init__(self)
        object.__setattr__(self, "mineral", _converters_petroleum_text(self.mineral, "mineral"))

    def commercial_component_mass(self, quantity, *, component, mass_basis="dry"):
        return self.contained_mass(quantity, component=component, mass_basis=mass_basis)


from commodex.core.units.assays.base import MaterialSpecification


@dataclass(frozen=True, slots=True, kw_only=True)
class GemstoneAssay(MaterialSpecification):
    def polished_mass(self, quantity, *, recovery_fraction):
        from commodex.core.units.assays.base import scale_mass
        from commodex.core.units.assays.energy.petroleum import _converters_petroleum_fraction
        return scale_mass(quantity, _converters_petroleum_fraction(recovery_fraction, "polishing recovery"))

    def rough_mass(self, quantity, *, recovery_fraction):
        from commodex.core.units.assays.base import scale_mass
        from commodex.core.units.assays.energy.petroleum import _converters_petroleum_fraction
        fraction = _converters_petroleum_fraction(recovery_fraction, "polishing recovery")
        if fraction == 0:
            raise ValueError("Cannot invert zero polishing recovery.")
        return scale_mass(quantity, 1 / fraction)


from commodex.core.units.assays.base import install_api
_generated_exports = install_api(globals(), (IndustrialMineralAssay, GemstoneAssay,))

# Explicit bindings declare the named functions installed by the shared factory.
convert_gemstone = globals()['convert_gemstone']
convert_industrial_mineral = globals()['convert_industrial_mineral']
create_gemstone_context = globals()['create_gemstone_context']
create_industrial_mineral_context = globals()['create_industrial_mineral_context']

__all__ = ('GemstoneAssay', 'IndustrialMineralAssay', 'convert_gemstone', 'convert_industrial_mineral', 'create_gemstone_context', 'create_industrial_mineral_context')
