"""Strip: one commodity over consecutive delivery periods, each its own forward.

The period-generation and strip-settlement machinery already lives with the
forward definitions (``ForwardStrip``, ``generate_strip``, ``settle_strip``);
this module re-exports it and adds the leg-level structure view.
"""

from __future__ import annotations

from ..base import ForwardStrip
from ..periods.strips import (
    StripAllocation,
    StripSettlement,
    generate_strip,
    settle_strip,
)
from ._spans import gaps, ordered, overlapping
from .multi_leg import ForwardStructure, StructureKind, StructureLeg, _require

__all__ = [
    "ForwardStrip",
    "StripAllocation",
    "StripSettlement",
    "generate_strip",
    "settle_strip",
    "strip_from_definitions",
    "strip_structure",
]


def strip_structure(structure_id: str, legs, *, allow_gaps: bool = False, **options) -> ForwardStructure:
    legs = ordered(tuple(legs))
    _require(len({leg.commodity_id for leg in legs}) == 1, "A strip is in one commodity")
    _require(len({leg.direction for leg in legs}) == 1, "A strip is bought or sold as a whole")
    _require(not overlapping(legs), "Strip periods cannot overlap")
    _require(allow_gaps or not gaps(legs), "Strip periods must be consecutive")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.STRIP, legs=legs, **options)


def strip_from_definitions(strip: ForwardStrip, *, direction, buyer, seller, **options) -> ForwardStructure:
    """The leg view of an existing :class:`ForwardStrip`'s active children, as outright contracts."""
    from ..contracts.outright import ForwardContract

    legs = [StructureLeg(leg_id=str(child.instrument_id), contract=ForwardContract(instrument=child,
                                                                                   direction=direction),
                         buyer=buyer, seller=seller, role="period")
            for child in strip.active_forwards]
    return strip_structure(strip.strip_id, legs, allow_gaps=strip.allow_gaps, **options)
