"""Plastics forwards: future polymer deliveries by grade.

Polymers are bought by producer grade. :class:`PolymerGrade` names the
grade, its producer and its agreed melt flow index and density ranges; the
forward lists the eligible grades and whether off-grade or wide-spec
material may be delivered. Packed polymer always needs a packaging
requirement (bags, octabins or bulk).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...spot.industrial.plastics import Polymer
from ..commodity import is_mass
from ..exceptions import ForwardValidationError
from .common import IndustrialForward

__all__ = ["PlasticForward", "Polymer", "PolymerGrade"]


def _range(low, high, name):
    low = None if low is None else _exact_decimal(low, f"minimum {name}")
    high = None if high is None else _exact_decimal(high, f"maximum {name}")
    if low is not None and high is not None and low > high:
        raise ForwardValidationError(f"The minimum {name} cannot exceed the maximum")
    return low, high


@dataclass(frozen=True, slots=True, kw_only=True)
class PolymerGrade:
    """A producer grade. Melt flow index in g/10 min, density in g/cm^3."""

    grade_id: str
    polymer: Polymer
    manufacturer: str
    melt_flow_index: tuple[Decimal | None, Decimal | None] = (None, None)
    density: tuple[Decimal | None, Decimal | None] = (None, None)
    prime: bool = True

    def __post_init__(self):
        object.__setattr__(self, "grade_id", _text(self.grade_id, "grade_id"))
        object.__setattr__(self, "polymer", Polymer(self.polymer))
        object.__setattr__(self, "manufacturer", _text(self.manufacturer, "manufacturer"))
        object.__setattr__(self, "melt_flow_index", _range(*self.melt_flow_index, "melt flow index"))
        object.__setattr__(self, "density", _range(*self.density, "density"))

    def problems(self, *, melt_flow_index=None, density=None) -> tuple[str, ...]:
        found = []
        for name, value, (low, high) in (("melt flow index", melt_flow_index, self.melt_flow_index),
                                         ("density", density, self.density)):
            if low is None and high is None:
                continue
            if value is None:
                found.append(f"{name} not measured")
                continue
            value = _exact_decimal(value, name)
            if (low is not None and value < low) or (high is not None and value > high):
                found.append(f"{name} {value} is outside {low}-{high} for {self.grade_id}")
        return tuple(found)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlasticForward(IndustrialForward):
    polymer: Polymer
    eligible_grades: tuple[PolymerGrade, ...]
    off_grade_allowed: bool = False

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "polymer", Polymer(self.polymer))
        grades = tuple(self.eligible_grades)
        if not grades or any(not isinstance(g, PolymerGrade) for g in grades):
            raise ForwardValidationError("List the eligible polymer grades")
        if len({g.grade_id for g in grades}) != len(grades):
            raise ForwardValidationError("Grade ids must be unique")
        if any(g.polymer is not self.polymer for g in grades):
            raise ForwardValidationError(f"Every eligible grade must be {self.polymer.value}")
        if not self.off_grade_allowed and any(not g.prime for g in grades):
            raise ForwardValidationError("Off-grade material is listed but not allowed")
        object.__setattr__(self, "eligible_grades", grades)
        self.require_quantity_unit(is_mass, "a mass")
        if self.physical and self.packaging is None:
            raise ForwardValidationError("Physical polymer delivery needs a packaging requirement")

    def grade(self, grade_id: str) -> PolymerGrade:
        for grade in self.eligible_grades:
            if grade.grade_id == grade_id:
                return grade
        raise ForwardValidationError(f"{grade_id} is not an eligible grade")

    def lot_problems(self, grade_id: str, *, manufacturer: str, melt_flow_index=None,
                     density=None) -> tuple[str, ...]:
        if grade_id not in {g.grade_id for g in self.eligible_grades}:
            return (f"{grade_id} is not an eligible grade",)
        grade = self.grade(grade_id)
        found = [] if manufacturer == grade.manufacturer else [
            f"{grade_id} is produced by {grade.manufacturer}, not {manufacturer}"]
        found.extend(grade.problems(melt_flow_index=melt_flow_index, density=density))
        return tuple(found)
