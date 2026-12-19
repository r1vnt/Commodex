"""Validation for benchmark definitions, observations, and assessment ranges (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.units.registry import parse_unit
from .assessment_range import is_range_valid
from .enums import BenchmarkAssessmentType, BenchmarkLifecycleStatus, PublicationStatus
from .types import AssessmentRangeObservation, BenchmarkDefinition, BenchmarkObservation

__all__ = (
    "BenchmarkValidationIssue",
    "BenchmarkValidationResult",
    "validate_benchmark_definition",
    "validate_benchmark_observation",
    "validate_assessment_range",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkValidationIssue:
    """Structured diagnostic emitted during benchmark validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkValidationResult:
    """Immutable validation report for benchmark definitions and observations."""

    is_valid: bool
    issues: tuple[BenchmarkValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_benchmark_definition(
    definition: BenchmarkDefinition,
    *,
    require_registered_unit: bool = False,
    require_publication_calendar: bool = False,
    require_governance_policies: bool = False,
) -> BenchmarkValidationResult:
    """Validate completeness and structural consistency of a :class:`BenchmarkDefinition`."""
    if not isinstance(definition, BenchmarkDefinition):
        raise TypeError("definition must be a BenchmarkDefinition")
    issues: list[BenchmarkValidationIssue] = []

    if len(definition.quotation_currency) < 3 or len(definition.quotation_currency) > 6 or not definition.quotation_currency.isalpha():
        issues.append(
            BenchmarkValidationIssue(
                code="INVALID_QUOTATION_CURRENCY",
                message=f"Quotation currency {definition.quotation_currency!r} is not a valid currency code",
                field_path="quotation_currency",
            )
        )

    try:
        parse_unit(definition.quotation_unit)
    except Exception:
        issues.append(
            BenchmarkValidationIssue(
                code="UNREGISTERED_QUOTATION_UNIT",
                message=f"Quotation unit {definition.quotation_unit!r} is not registered in Core Units",
                severity="error" if require_registered_unit else "warning",
                field_path="quotation_unit",
            )
        )

    if require_publication_calendar and definition.publication_calendar is None:
        issues.append(
            BenchmarkValidationIssue(
                code="MISSING_PUBLICATION_CALENDAR",
                message=f"Benchmark {definition.benchmark_id!r} requires a publication_calendar",
                field_path="publication_calendar",
            )
        )

    if require_governance_policies:
        if definition.correction_policy is None:
            issues.append(
                BenchmarkValidationIssue(
                    code="MISSING_CORRECTION_POLICY",
                    message=f"Benchmark {definition.benchmark_id!r} requires a correction_policy",
                    field_path="correction_policy",
                )
            )
        if definition.fallback_reference is None and definition.fallback_policy is None:
            issues.append(
                BenchmarkValidationIssue(
                    code="MISSING_FALLBACK_MECHANISM",
                    message=f"Benchmark {definition.benchmark_id!r} requires fallback_reference or fallback_policy",
                    field_path="fallback_reference",
                )
            )

    if definition.methodology is not None and definition.methodology.version != definition.methodology_version:
        issues.append(
            BenchmarkValidationIssue(
                code="METHODOLOGY_VERSION_MISMATCH",
                message=(
                    f"Definition methodology_version ({definition.methodology_version!r}) does not match "
                    f"attached methodology.version ({definition.methodology.version!r})"
                ),
                field_path="methodology_version",
            )
        )

    if definition.lifecycle_status is BenchmarkLifecycleStatus.DISCONTINUED:
        issues.append(
            BenchmarkValidationIssue(
                code="BENCHMARK_DISCONTINUED",
                message=f"Benchmark {definition.benchmark_id!r} is marked DISCONTINUED",
                severity="warning",
                field_path="lifecycle_status",
            )
        )

    return BenchmarkValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_benchmark_observation(
    observation: BenchmarkObservation,
    *,
    definition: BenchmarkDefinition | None = None,
    require_published: bool = False,
) -> BenchmarkValidationResult:
    """Validate a :class:`BenchmarkObservation`, optionally cross-checking against its :class:`BenchmarkDefinition`."""
    if not isinstance(observation, BenchmarkObservation):
        raise TypeError("observation must be a BenchmarkObservation")
    issues: list[BenchmarkValidationIssue] = []

    if observation.low is not None and observation.high is not None and observation.low > observation.high:
        issues.append(
            BenchmarkValidationIssue(
                code="INVERTED_ASSESSMENT_RANGE",
                message=f"Assessment low ({observation.low}) exceeds high ({observation.high})",
                field_path="low,high",
            )
        )

    if (
        observation.assessment_type is BenchmarkAssessmentType.DIFFERENTIAL
        and observation.basis_benchmark_id is None
    ):
        issues.append(
            BenchmarkValidationIssue(
                code="DIFFERENTIAL_MISSING_BASIS",
                message="Differential benchmark observation should specify basis_benchmark_id",
                severity="warning",
                field_path="basis_benchmark_id",
            )
        )

    if require_published and observation.publication_status not in {
        PublicationStatus.PUBLISHED,
        PublicationStatus.CORRECTED,
        PublicationStatus.RESTATED,
    }:
        issues.append(
            BenchmarkValidationIssue(
                code="UNPUBLISHED_BENCHMARK_OBSERVATION",
                message=f"Observation has non-published status {observation.publication_status.value!r}",
                field_path="publication_status",
            )
        )

    if definition is not None:
        if not isinstance(definition, BenchmarkDefinition):
            raise TypeError("definition must be a BenchmarkDefinition or None")
        if observation.benchmark_id != definition.benchmark_id:
            issues.append(
                BenchmarkValidationIssue(
                    code="BENCHMARK_ID_MISMATCH",
                    message=(
                        f"Observation benchmark_id ({observation.benchmark_id!r}) != "
                        f"definition benchmark_id ({definition.benchmark_id!r})"
                    ),
                    field_path="benchmark_id",
                )
            )
        if observation.currency != definition.quotation_currency:
            issues.append(
                BenchmarkValidationIssue(
                    code="CURRENCY_MISMATCH",
                    message=(
                        f"Observation currency ({observation.currency!r}) != "
                        f"definition quotation_currency ({definition.quotation_currency!r})"
                    ),
                    field_path="currency",
                )
            )
        if observation.quotation_unit.lower() != definition.quotation_unit.lower():
            issues.append(
                BenchmarkValidationIssue(
                    code="QUOTATION_UNIT_MISMATCH",
                    message=(
                        f"Observation quotation_unit ({observation.quotation_unit!r}) != "
                        f"definition quotation_unit ({definition.quotation_unit!r})"
                    ),
                    field_path="quotation_unit",
                )
            )
        if not definition.is_effective_on(observation.reference_date):
            issues.append(
                BenchmarkValidationIssue(
                    code="OBSERVATION_OUTSIDE_EFFECTIVE_PERIOD",
                    message=(
                        f"Reference date {observation.reference_date} is outside benchmark "
                        f"{definition.benchmark_id!r} effective period"
                    ),
                    field_path="reference_date",
                )
            )

    return BenchmarkValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_assessment_range(obs: AssessmentRangeObservation) -> BenchmarkValidationResult:
    """Validate an :class:`AssessmentRangeObservation` without silently mutating inverted bounds."""
    if not isinstance(obs, AssessmentRangeObservation):
        raise TypeError("obs must be an AssessmentRangeObservation")
    issues: list[BenchmarkValidationIssue] = []
    if obs.is_inverted:
        issues.append(
            BenchmarkValidationIssue(
                code="INVERTED_ASSESSMENT_RANGE",
                message=f"Assessment range low ({obs.low}) exceeds high ({obs.high})",
                field_path="low,high",
            )
        )
    elif not is_range_valid(obs):
        issues.append(
            BenchmarkValidationIssue(
                code="MIDPOINT_OUT_OF_RANGE",
                message=f"Midpoint ({obs.midpoint}) lies outside [low={obs.low}, high={obs.high}]",
                field_path="midpoint",
            )
        )
    return BenchmarkValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
