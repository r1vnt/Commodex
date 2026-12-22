"""Basis package: an outright leg plus one or more basis legs.

The outright leg fixes the commodity exposure at one reference; each basis
leg moves it to another reference, location or period. Roles are explicit:
``role="outright"`` and ``role="basis"``.
"""

from __future__ import annotations

from .multi_leg import ForwardStructure, StructureKind, _require

__all__ = ["basis_package"]


def basis_package(structure_id: str, legs, **options) -> ForwardStructure:
    legs = tuple(legs)
    roles = [leg.role for leg in legs]
    _require(roles.count("outright") == 1, "A basis package has exactly one outright leg")
    _require(roles.count("basis") >= 1 and set(roles) == {"outright", "basis"},
             "The other legs of a basis package are basis legs")
    _require(len({leg.commodity_id for leg in legs}) == 1, "A basis package is in one commodity")
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.BASIS_PACKAGE, legs=legs, **options)
