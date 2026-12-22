"""Location spread: equivalent or related commodities delivered at different locations.

Different commodities are allowed only when the caller names them as related;
the structure never assumes that two commodities are interchangeable.
"""

from __future__ import annotations

from .multi_leg import ForwardStructure, StructureKind, _distinct, _require

__all__ = ["location_spread"]


def location_spread(structure_id: str, legs, *, related_commodities=(), **options) -> ForwardStructure:
    legs = tuple(legs)
    _require(all(leg.location is not None for leg in legs), "Each leg needs its delivery location")
    _distinct(legs, lambda leg: leg.location, "delivery location")
    commodities = {leg.commodity_id for leg in legs}
    _require(len(commodities) == 1 or commodities <= set(related_commodities),
             "Different commodities must be named as related")
    _require({leg.direction for leg in legs} == {"buy", "sell"}, "A spread buys at one location and sells at another")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.LOCATION_SPREAD, legs=legs,
                            attributes={"related_commodities": tuple(sorted(related_commodities))}, **options)
