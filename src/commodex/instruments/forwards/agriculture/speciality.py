"""Speciality agricultural forwards: tea, spices, horticultural and other specialist products.

These products trade on named grades, identified lots and required
certifications rather than a standard scale, so the contract lists them and
deliveries are checked against those lists.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ...specifications.identifiers import _text
from ...spot.agriculture.speciality import SpecialityType
from ..commodity import is_mass, is_volume
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["SpecialityForward", "SpecialityType"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SpecialityForward(AgriculturalForward):
    product: SpecialityType
    name: str
    named_grades: frozenset[str] = frozenset()
    lot_ids: tuple[str, ...] = ()
    required_certifications: frozenset[str] = frozenset()
    estate: str | None = None

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "product", SpecialityType(self.product))
        object.__setattr__(self, "name", _text(self.name, "product name"))
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a mass or volume")
        object.__setattr__(self, "named_grades", frozenset(_text(g, "grade") for g in self.named_grades))
        lots = tuple(_text(lot, "lot") for lot in self.lot_ids)
        if len(set(lots)) != len(lots):
            raise ForwardValidationError("Lot identifiers must be unique")
        object.__setattr__(self, "lot_ids", lots)
        object.__setattr__(self, "required_certifications",
                           frozenset(_text(c, "certification") for c in self.required_certifications))
        if self.estate is not None:
            object.__setattr__(self, "estate", _text(self.estate, "estate"))

    def delivery_problems(self, *, grade: str | None = None, lot_ids: Iterable[str] = (),
                          certifications: Iterable[str] = ()) -> tuple[str, ...]:
        problems = []
        if self.named_grades and grade not in self.named_grades:
            problems.append(f"grade {grade} is not an eligible grade")
        lots = set(lot_ids)
        if self.lot_ids:
            problems.extend(f"lot {lot} not delivered" for lot in self.lot_ids if lot not in lots)
            problems.extend(f"lot {lot} is not a contracted lot" for lot in sorted(lots - set(self.lot_ids)))
        missing = self.required_certifications - set(certifications)
        problems.extend(f"missing certification {c}" for c in sorted(missing))
        return tuple(problems)
