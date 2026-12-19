"""Validation for derived observations and transformation provenance completeness (Section 32)."""

from __future__ import annotations

from dataclasses import dataclass

from ..enums import ObservationOrigin
from .types import TransformableObservation

__all__ = (
    "TransformationValidationIssue",
    "TransformationValidationResult",
    "validate_derived_observation_provenance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationValidationIssue:
    """Structured diagnostic emitted during transformation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class TransformationValidationResult:
    """Immutable validation report for derived observations."""

    is_valid: bool
    issues: tuple[TransformationValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_derived_observation_provenance(
    obs: TransformableObservation,
    *,
    require_assumptions: bool = True,
) -> TransformationValidationResult:
    """Verify every derived observation retains its original source observations and conversion assumptions."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    issues: list[TransformationValidationIssue] = []

    if obs.origin is ObservationOrigin.CALCULATED and obs.provenance is None:
        issues.append(
            TransformationValidationIssue(
                code="MISSING_TRANSFORMATION_PROVENANCE",
                message=f"Derived observation {obs.observation_id!r} lacks TransformationProvenance",
                field_path="provenance",
            )
        )
    elif obs.provenance is not None:
        if not obs.provenance.source_observations:
            issues.append(
                TransformationValidationIssue(
                    code="MISSING_SOURCE_OBSERVATIONS",
                    message=f"Derived observation {obs.observation_id!r} does not retain original source_observations",
                    field_path="provenance.source_observations",
                )
            )
        if require_assumptions and not obs.provenance.assumptions:
            issues.append(
                TransformationValidationIssue(
                    code="MISSING_CONVERSION_ASSUMPTIONS",
                    message=f"Derived observation {obs.observation_id!r} does not record conversion assumptions",
                    field_path="provenance.assumptions",
                )
            )

    return TransformationValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
