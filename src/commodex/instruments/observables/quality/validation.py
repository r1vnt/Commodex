"""Validation for physical quality observations, assays, and chemical compositions (Section 18)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import QualityObservationStatus
from .types import AssayRecord, CompositionObservation, QualityObservation

__all__ = (
    "QualityValidationIssue",
    "QualityValidationResult",
    "validate_quality_observation",
    "validate_assay_record",
    "validate_composition_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityValidationIssue:
    """Structured diagnostic emitted during quality observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityValidationResult:
    """Immutable validation report for quality observables."""

    is_valid: bool
    issues: tuple[QualityValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_quality_observation(
    obs: QualityObservation,
    *,
    require_laboratory_provenance: bool = False,
    require_uncertainty: bool = False,
    allow_disputed: bool = False,
    allow_preliminary: bool = True,
) -> QualityValidationResult:
    """Validate sampling/testing timestamps, provenance, uncertainty, and dispute status."""
    if not isinstance(obs, QualityObservation):
        raise TypeError("obs must be a QualityObservation")
    issues: list[QualityValidationIssue] = []

    if obs.sampled_at is not None and obs.tested_at is not None and obs.tested_at < obs.sampled_at:
        issues.append(
            QualityValidationIssue(
                code="TESTED_BEFORE_SAMPLED",
                message=f"tested_at ({obs.tested_at}) precedes sampled_at ({obs.sampled_at})",
                field_path="tested_at",
            )
        )
    if obs.tested_at is not None and obs.reported_at is not None and obs.reported_at < obs.tested_at:
        issues.append(
            QualityValidationIssue(
                code="REPORTED_BEFORE_TESTED",
                message=f"reported_at ({obs.reported_at}) precedes tested_at ({obs.tested_at})",
                field_path="reported_at",
            )
        )

    if require_laboratory_provenance:
        if obs.laboratory_reference is None:
            issues.append(
                QualityValidationIssue(
                    code="MISSING_LABORATORY_REFERENCE",
                    message=f"Observation {obs.attribute_reference!r} requires laboratory_reference",
                    field_path="laboratory_reference",
                )
            )
        if obs.measurement_method_reference is None:
            issues.append(
                QualityValidationIssue(
                    code="MISSING_METHOD_REFERENCE",
                    message=f"Observation {obs.attribute_reference!r} requires measurement_method_reference",
                    field_path="measurement_method_reference",
                )
            )

    if require_uncertainty and obs.uncertainty is None:
        issues.append(
            QualityValidationIssue(
                code="MISSING_UNCERTAINTY",
                message=f"Observation {obs.attribute_reference!r} requires LaboratoryUncertainty",
                field_path="uncertainty",
            )
        )

    if obs.is_disputed and not allow_disputed:
        issues.append(
            QualityValidationIssue(
                code="DISPUTED_QUALITY_OBSERVATION",
                message=f"Observation {obs.attribute_reference!r} is marked {obs.status.value!r}",
                field_path="status",
            )
        )

    if not allow_preliminary and obs.status in {
        QualityObservationStatus.PRELIMINARY,
        QualityObservationStatus.PROVISIONAL,
    }:
        issues.append(
            QualityValidationIssue(
                code="PRELIMINARY_QUALITY_OBSERVATION",
                message=f"Observation {obs.attribute_reference!r} is still {obs.status.value!r}",
                field_path="status",
            )
        )

    return QualityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_assay_record(
    assay: AssayRecord,
    *,
    allow_disputed: bool = False,
) -> QualityValidationResult:
    """Validate all observations inside an :class:`AssayRecord` and flag dispute status."""
    if not isinstance(assay, AssayRecord):
        raise TypeError("assay must be an AssayRecord")
    issues: list[QualityValidationIssue] = []

    if assay.is_disputed and not allow_disputed:
        issues.append(
            QualityValidationIssue(
                code="DISPUTED_ASSAY",
                message=f"Assay {assay.assay_id!r} is currently disputed",
                field_path="is_disputed",
            )
        )
    for idx, obs in enumerate(assay.observations):
        res = validate_quality_observation(obs, allow_disputed=allow_disputed)
        for iss in res.issues:
            issues.append(
                QualityValidationIssue(
                    code=iss.code,
                    message=f"[{idx}] {iss.message}",
                    severity=iss.severity,
                    field_path=f"observations[{idx}].{iss.field_path}",
                )
            )

    return QualityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_composition_observation(
    comp: CompositionObservation,
    *,
    expected_total: Decimal = Decimal("100"),
    tolerance: Decimal = Decimal("0.5"),
) -> QualityValidationResult:
    """Validate that a percentage/mol% composition sums within ``tolerance`` of ``expected_total``."""
    if not isinstance(comp, CompositionObservation):
        raise TypeError("comp must be a CompositionObservation")
    issues: list[QualityValidationIssue] = []
    if abs(comp.total_concentration - expected_total) > tolerance:
        issues.append(
            QualityValidationIssue(
                code="COMPOSITION_TOTAL_OUT_OF_TOLERANCE",
                message=(
                    f"Composition {comp.composition_id!r} sums to {comp.total_concentration} {comp.unit}, "
                    f"outside {expected_total} +/- {tolerance}"
                ),
                field_path="components",
            )
        )
    return QualityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
