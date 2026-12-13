"""Contractual grade substitution rules for physical commodity quality."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

__all__ = [
    "QualitySubstitutionGrade",
    "QualitySubstitutionRule",
    "validate_quality_substitution",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class QualitySubstitutionGrade:
    """One contractually approved substitute grade and its price differential."""

    grade_id: str
    price_differential: Decimal = Decimal(0)
    differential_unit: str | None = None
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "grade_id", _text(self.grade_id, "grade_id"))
        object.__setattr__(
            self, "price_differential", _decimal(self.price_differential, "price_differential")
        )
        object.__setattr__(
            self, "differential_unit", _opt_text(self.differential_unit, "differential_unit")
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class QualitySubstitutionRule:
    """Specifies permitted substitute commodity grades and approval conditions."""

    allowed: bool = False
    substitute_grades: Iterable[QualitySubstitutionGrade] = ()
    requires_buyer_consent: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise TypeError("allowed must be a bool")
        grades = tuple(self.substitute_grades)
        if not all(isinstance(g, QualitySubstitutionGrade) for g in grades):
            raise TypeError("substitute_grades must contain QualitySubstitutionGrade instances")
        if not self.allowed and grades:
            raise ValueError("substitute_grades cannot be populated when allowed=False")
        if len({g.grade_id for g in grades}) != len(grades):
            raise ValueError("Duplicate grade_id in substitute_grades")
        object.__setattr__(self, "substitute_grades", grades)
        if type(self.requires_buyer_consent) is not bool:
            raise TypeError("requires_buyer_consent must be a bool")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


def validate_quality_substitution(
    rule: QualitySubstitutionRule,
    proposed_grade_id: str,
    *,
    buyer_consented: bool = False,
) -> QualitySubstitutionGrade:
    """Validate a proposed grade substitution and return the approved :class:`QualitySubstitutionGrade`."""
    if not isinstance(rule, QualitySubstitutionRule):
        raise TypeError("rule must be a QualitySubstitutionRule")
    if not rule.allowed:
        raise ValueError("Quality grade substitution is not permitted by convention")
    if rule.requires_buyer_consent and not buyer_consented:
        raise ValueError("Quality grade substitution requires buyer consent")
    target = _text(proposed_grade_id, "proposed_grade_id")
    for grade in rule.substitute_grades:
        if grade.grade_id == target:
            return grade
    raise ValueError(f"Grade {target!r} is not an approved substitute grade")
