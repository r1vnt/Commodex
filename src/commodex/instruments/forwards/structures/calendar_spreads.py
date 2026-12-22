"""Calendar spread: the same commodity bought and sold for two or more different delivery periods."""

from __future__ import annotations

from .multi_leg import ForwardStructure, StructureKind, _distinct, _require

__all__ = ["calendar_spread"]


def calendar_spread(structure_id: str, legs, **options) -> ForwardStructure:
    legs = tuple(legs)
    _require(len({leg.commodity_id for leg in legs}) == 1, "A calendar spread is in one commodity")
    _require(all(leg.delivery_period != (None, None) for leg in legs), "Each leg needs its delivery period")
    _distinct(legs, lambda leg: leg.delivery_period, "delivery period")
    _require({leg.direction for leg in legs} == {"buy", "sell"}, "A spread buys one period and sells another")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.CALENDAR_SPREAD, legs=legs, **options)
