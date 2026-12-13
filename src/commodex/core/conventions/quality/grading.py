"""Contractual commodity grade definitions and classification."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from .enums import GradeMatchStatus
from .specifications import (
    AttributeEvaluation,
    QualitySpecification,
    evaluate_attribute_specification,
)

__all__ = [
    "GradeClassificationResult",
    "GradeDefinition",
    "classify_grade",
]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class GradeDefinition:
    """Contractual grade defined by an explicit set of :class:`QualitySpecification` rules."""

    grade_id: str
    specifications: Iterable[QualitySpecification]
    rank: int = 0
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "grade_id", _text(self.grade_id, "grade_id"))
        specs = tuple(self.specifications)
        if not specs:
            raise ValueError("GradeDefinition requires at least one QualitySpecification")
        if not all(isinstance(s, QualitySpecification) for s in specs):
            raise TypeError("specifications must contain QualitySpecification instances")
        if len({s.attribute_id for s in specs}) != len(specs):
            raise ValueError("Duplicate attribute_id in GradeDefinition specifications")
        object.__setattr__(self, "specifications", specs)
        if isinstance(self.rank, bool) or not isinstance(self.rank, int):
            raise TypeError("rank must be an integer")
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class GradeClassificationResult:
    """Result of classifying measured attributes against a ranked list of grades."""

    matched_grade_id: str | None
    status: GradeMatchStatus
    evaluations: tuple[AttributeEvaluation, ...]


def classify_grade(
    measurements: Mapping[str, Decimal | int],
    grades: Iterable[GradeDefinition],
) -> GradeClassificationResult:
    """Classify ``measurements`` against ordered ``grades`` (ascending ``rank`` = highest priority)."""
    if not isinstance(measurements, Mapping):
        raise TypeError("measurements must be a mapping of attribute_id to Decimal/int")
    ordered = tuple(sorted(grades, key=lambda g: g.rank))
    if not ordered:
        raise ValueError("At least one GradeDefinition is required")
    if not all(isinstance(g, GradeDefinition) for g in ordered):
        raise TypeError("grades must contain GradeDefinition instances")

    last_evals: tuple[AttributeEvaluation, ...] = ()
    for idx, grade in enumerate(ordered):
        evals: list[AttributeEvaluation] = []
        missing_mandatory = False
        for spec in grade.specifications:
            if spec.attribute_id not in measurements:
                if spec.mandatory:
                    missing_mandatory = True
                    break
                continue
            evals.append(evaluate_attribute_specification(spec, measurements[spec.attribute_id]))
        last_evals = tuple(evals)
        if missing_mandatory:
            continue
        if all(ev.within_spec and not ev.rejected for ev in evals):
            status = GradeMatchStatus.ON_SPEC if idx == 0 else GradeMatchStatus.DOWNGRADED
            return GradeClassificationResult(
                matched_grade_id=grade.grade_id,
                status=status,
                evaluations=last_evals,
            )

    return GradeClassificationResult(
        matched_grade_id=None,
        status=GradeMatchStatus.REJECTED,
        evaluations=last_evals,
    )
