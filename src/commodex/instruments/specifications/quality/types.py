"""Product-specific grade selection and commercial treatment."""

from dataclasses import dataclass

from .._common import _members
from ..identifiers import _text
from .eligibility import validate_grade
from .grade import CommodityGrade
from .quality_differentials import QualityDifferential
from .substitution import QualitySubstitutionRule


@dataclass(frozen=True, slots=True)
class QualitySpecification:
    grade: CommodityGrade
    differentials: tuple[QualityDifferential, ...] = ()
    substitution: QualitySubstitutionRule | None = None
    approved_origins: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.grade, CommodityGrade):
            raise TypeError("Expected a CommodityGrade")
        if self.substitution is not None and not isinstance(self.substitution, QualitySubstitutionRule):
            raise TypeError("Expected a Core QualitySubstitutionRule")
        origins = _members(self.approved_origins, lambda value: _text(value, "origin_id"))
        if origins and self.grade.origin_id and self.grade.origin_id not in origins:
            raise ValueError("Grade origin is not approved")
        object.__setattr__(self, "approved_origins", origins)
        rules = tuple(self.differentials)
        numeric = {attr.attribute_id: attr for attr in self.grade.attributes if attr.is_numeric}
        seen = set()
        for rule in rules:
            if not isinstance(rule, QualityDifferential):
                raise TypeError("Expected QualityDifferential")
            if rule.attribute_id not in numeric or rule.attribute_id in seen:
                raise ValueError("Differentials require distinct declared numerical attributes")
            if rule.adjustment and rule.adjustment.factor_slope and numeric[rule.attribute_id].limits.target is None:
                raise ValueError("Variable payability requires a contractual target")
            seen.add(rule.attribute_id)
        object.__setattr__(self, "differentials", rules)

    def validate(self, measurements, **evidence):
        return validate_grade(self.grade, measurements, differentials=self.differentials,
                              approved_origins=self.approved_origins, **evidence)
