"""Commodex assays agriculture pulses implementation and public interfaces."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar
import pint

from commodex.core.units.assays.base import _agricultural_families_AgriculturalFamilyAssay


@dataclass(frozen=True, slots=True, kw_only=True)
class PulseAssay(_agricultural_families_AgriculturalFamilyAssay):
    """Dry pulses with optional whole-to-split processing yield."""
    split_yield_fraction: Decimal | None = None
    _commodities = frozenset({"peas", "lentils", "chickpeas", "dry-beans"})

    def __post_init__(self):
        from commodex.core.units.analytical_basis import _agricultural_families_yield
        from commodex.core.units.assays.base import _agricultural_families_AgriculturalFamilyAssay
        _agricultural_families_AgriculturalFamilyAssay.__post_init__(self)
        object.__setattr__(self, "split_yield_fraction", _agricultural_families_yield(self.split_yield_fraction, "split yield"))

    def split_mass(self, quantity):
        from commodex.core.units.analytical_basis import _agricultural_families_forward
        return _agricultural_families_forward(quantity, self.split_yield_fraction, "split yield")

    def whole_pulse_required(self, quantity):
        from commodex.core.units.analytical_basis import _agricultural_families_inverse
        return _agricultural_families_inverse(quantity, self.split_yield_fraction, "split yield")


from commodex.core.units.assays.base import install_api
_generated_exports = install_api(globals(), (PulseAssay,))

# Explicit bindings declare the named functions installed by the shared factory.
convert_pulse = globals()['convert_pulse']
create_pulse_context = globals()['create_pulse_context']

__all__ = ('PulseAssay', 'convert_pulse', 'create_pulse_context')
