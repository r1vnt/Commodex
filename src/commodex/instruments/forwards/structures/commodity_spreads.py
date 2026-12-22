"""Intercommodity spread: forwards in related but different commodities.

Legs quoted in different units need an agreed conversion into a common unit
(for example a crack spread's barrels of crude and tonnes of product), set on
each leg; nothing is converted by assumption.
"""

from __future__ import annotations

from .multi_leg import ForwardStructure, StructureKind, _require

__all__ = ["intercommodity_spread"]


def intercommodity_spread(structure_id: str, legs, *, common_unit: str | None = None, **options) -> ForwardStructure:
    legs = tuple(legs)
    _require(len({leg.commodity_id for leg in legs}) >= 2, "An intercommodity spread spans different commodities")
    units = {leg.unit for leg in legs}
    _require(len(units) == 1 or common_unit is not None,
             "Legs in different units need a common unit and an agreed conversion for each leg")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.INTERCOMMODITY_SPREAD, legs=legs,
                            common_unit=common_unit or next(iter(units)), **options)
