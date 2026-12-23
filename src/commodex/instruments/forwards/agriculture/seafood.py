"""Seafood forwards: future catch or production-linked deliveries.

A catch-linked contract uses :class:`~.common.ProductionTerms` with the
fishing season as the harvest period and the permitted catch areas as the
production locations. Size grade, preservation and catch documentation are
checked per delivery.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from .common import AgriculturalForward

__all__ = ["SeafoodForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SeafoodForward(AgriculturalForward):
    species: str
    size_grades: frozenset[str]
    preservation: str
    catch_areas: frozenset[str] = frozenset()
    catch_certificate_required: bool = True
    aquaculture: bool = False

    def __post_init__(self):
        AgriculturalForward.__post_init__(self)
        object.__setattr__(self, "species", _text(self.species, "species"))
        object.__setattr__(self, "preservation", _text(self.preservation, "preservation"))
        object.__setattr__(self, "size_grades", frozenset(_text(s, "size grade") for s in self.size_grades))
        object.__setattr__(self, "catch_areas", frozenset(_text(a, "catch area") for a in self.catch_areas))
        if not self.size_grades:
            raise ForwardValidationError("Name the eligible size grades")
        self.require_quantity_unit(is_mass, "a mass")
        self.require_price_basis("kg")
        if self.production is not None and self.catch_areas and self.production.locations and (
                self.production.locations - self.catch_areas):
            raise ForwardValidationError("Production locations must be permitted catch areas")

    def delivery_problems(self, *, size_grade: str, preservation: str, catch_area: str | None = None,
                          catch_certificate: str | None = None) -> tuple[str, ...]:
        problems = []
        if size_grade not in self.size_grades:
            problems.append(f"size grade {size_grade} is not eligible")
        if preservation != self.preservation:
            problems.append(f"{preservation} product where {self.preservation} was agreed")
        if self.catch_areas and catch_area not in self.catch_areas:
            problems.append(f"catch area {catch_area} is not permitted")
        if self.catch_certificate_required and not catch_certificate:
            problems.append("no catch certificate")
        return tuple(problems)
