"""Quality spread: the same commodity in different grades or specifications."""

from __future__ import annotations

from .multi_leg import ForwardStructure, StructureKind, _distinct, _require

__all__ = ["quality_spread"]


def quality_spread(structure_id: str, legs, **options) -> ForwardStructure:
    legs = tuple(legs)
    _require(len({leg.commodity_id for leg in legs}) == 1, "A quality spread is in one commodity")
    _distinct(legs, lambda leg: (leg.grade, leg.specification_id), "grade or specification")
    _require({leg.direction for leg in legs} == {"buy", "sell"}, "A spread buys one grade and sells another")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.QUALITY_SPREAD, legs=legs, **options)
