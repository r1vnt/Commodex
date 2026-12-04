"""Commodex logistics_units implementation and public interfaces."""
from __future__ import annotations





LOGISTICS_UNITS = ("item", "dozen", "contract", "lot", "delivery_unit", "crate", "sack", "gross_tonnage", "net_tonnage")





def logistics_unit(name):
    from commodex.core.units.registry import parse_unit
    if name not in LOGISTICS_UNITS:
        raise ValueError(f"Unknown logistics unit: {name!r}")
    return parse_unit(name)

__all__ = ('LOGISTICS_UNITS', 'logistics_unit')
