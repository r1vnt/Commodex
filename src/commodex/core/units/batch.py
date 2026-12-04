"""Commodex batch implementation and public interfaces."""
from __future__ import annotations






def convert_many(quantities, target_unit, **options):
    """Convert in input order; failures propagate without returning partial data."""
    from commodex.core.units.conversions import convert
    return tuple(convert(quantity, target_unit, **options) for quantity in quantities)

__all__ = ('convert_many',)
