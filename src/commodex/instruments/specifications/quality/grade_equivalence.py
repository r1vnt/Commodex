"""Directed, version-specific declarations. No similarity or transitive inference."""

from dataclasses import dataclass

from ....core.conventions import EffectivePeriod
from ..identifiers import _text
from .enums import GradeEquivalenceType
from .grade import GradeReference


@dataclass(frozen=True, slots=True)
class GradeEquivalence:
    source: GradeReference
    target: GradeReference
    relationship: GradeEquivalenceType
    condition_id: str | None = None
    effective_period: EffectivePeriod = EffectivePeriod()

    def __post_init__(self):
        if not isinstance(self.source, GradeReference) or not isinstance(self.target, GradeReference):
            raise TypeError("Supply versioned grade references")
        object.__setattr__(self, "relationship", GradeEquivalenceType(self.relationship))
        if self.relationship == GradeEquivalenceType.CONDITIONAL:
            object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        elif self.condition_id is not None:
            raise ValueError("Only conditional equivalence takes a condition")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected EffectivePeriod")


def get_grade_equivalence(source, target, mappings=(), *, effective_date=None):
    if not isinstance(source, GradeReference) or not isinstance(target, GradeReference):
        raise TypeError("Supply versioned grade references")
    matches = []
    for rule in mappings:
        if rule.source != source or rule.target != target:
            continue
        if rule.effective_period != EffectivePeriod():
            if effective_date is None:
                raise ValueError("Dated mappings require effective_date")
            if not rule.effective_period.contains(effective_date):
                continue
        matches.append(rule)
    if len(matches) > 1:
        raise ValueError("Ambiguous grade equivalence declarations")
    return matches[0].relationship if matches else GradeEquivalenceType.UNKNOWN
