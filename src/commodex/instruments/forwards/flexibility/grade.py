"""Selection among eligible commodity grades.

Built from the core :class:`QualityOptionalityRule` where one exists. The
elected grade carries its quality adjustment reference for pricing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from ....core.conventions.contract import QualityOptionalityRule
from ..exceptions import ForwardValidationError
from .rights import ChoiceElection, ChoiceOutcome, ChoiceRight, resolve_choice

__all__ = ["GradeFlexibility", "GradeOutcome", "resolve_grade"]


@dataclass(frozen=True, slots=True)
class GradeFlexibility:
    right: ChoiceRight
    base_grade: str
    adjustments: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if self.base_grade not in self.right.options:
            raise ForwardValidationError("The base grade must be an eligible option")
        object.__setattr__(self, "adjustments", dict(self.adjustments))

    @classmethod
    def from_rule(cls, rule: QualityOptionalityRule, *, right_id: str, holder: str, deadline: datetime,
                  amendable: bool = False) -> GradeFlexibility:
        options = (rule.base_grade, *rule.substitute_grades)
        right = ChoiceRight(right_id, holder, options, deadline, default=rule.base_grade, amendable=amendable)
        adjustments = {g: rule.adjustment_reference for g in rule.substitute_grades} if rule.adjustment_reference else {}
        return cls(right, rule.base_grade, adjustments)


@dataclass(frozen=True, slots=True)
class GradeOutcome:
    outcome: ChoiceOutcome
    grade: str | None
    adjustment_reference: str | None


def resolve_grade(flex: GradeFlexibility, elections: Iterable[ChoiceElection], *, as_of: datetime) -> GradeOutcome:
    outcome = resolve_choice(flex.right, elections, as_of=as_of)
    grade = outcome.choice
    return GradeOutcome(outcome, grade, flex.adjustments.get(grade) if grade else None)
