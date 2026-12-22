"""Block: a defined collection of delivery intervals, for example peak hours over a week.

Each interval set is a leg of its own. The intervals may leave gaps (that is
what makes a block different from a strip) but they never overlap.
"""

from __future__ import annotations

from ._spans import ordered, overlapping, span
from .multi_leg import ForwardStructure, StructureKind, _require

__all__ = ["block", "block_intervals"]


def block(structure_id: str, legs, **options) -> ForwardStructure:
    legs = ordered(tuple(legs))
    _require(len({leg.commodity_id for leg in legs}) == 1, "A block is in one commodity")
    _require(len({leg.direction for leg in legs}) == 1, "A block is bought or sold as a whole")
    _require(not overlapping(legs), "Block intervals cannot overlap")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.BLOCK, legs=legs, **options)


def block_intervals(structure: ForwardStructure):
    """The block's delivery intervals, in order, as ``(start, end)`` with an exclusive end."""
    _require(structure.kind is StructureKind.BLOCK, "Expected a block")
    return tuple(span(leg) for leg in ordered(structure.active_legs))
