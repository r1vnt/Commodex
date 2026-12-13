"""Immutable registry with no display-name or latest-version fallback."""

from dataclasses import dataclass, replace

from .grade import CommodityGrade, GradeReference


@dataclass(frozen=True, slots=True)
class GradeRegistry:
    grades: tuple[CommodityGrade, ...] = ()

    def __post_init__(self):
        grades = tuple(self.grades)
        if not all(isinstance(g, CommodityGrade) for g in grades):
            raise TypeError("Expected CommodityGrade records")
        if len({g.reference for g in grades}) != len(grades):
            raise ValueError("Duplicate grade version")
        object.__setattr__(self, "grades", tuple(sorted(grades, key=lambda g: g.reference)))

    def with_grade(self, grade):
        return replace(self, grades=(*self.grades, grade))

    def resolve(self, reference, *, effective_date=None):
        if isinstance(reference, GradeReference):
            matches = [g for g in self.grades if g.reference == reference]
        else:
            key = GradeReference(reference, "1").qualified_id
            matches = [g for g in self.grades if g.reference.qualified_id == key]
        if effective_date is not None:
            matches = [g for g in matches if g.effective_period.contains(effective_date)]
        if not matches:
            raise LookupError(f"No applicable grade {reference}")
        if len(matches) > 1:
            raise ValueError("Ambiguous grade. Supply a version or effective date")
        return matches[0]
