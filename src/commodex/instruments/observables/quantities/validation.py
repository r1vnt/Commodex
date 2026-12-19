"""Validation for physical and contractual quantity observations (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.units.registry import parse_unit
from .types import (
    CalorificBasis,
    MeasurementBasis,
    QuantityObservation,
    QuantityProvenanceKind,
    QuantityStage,
)

__all__ = (
    "QuantityValidationIssue",
    "QuantityValidationResult",
    "validate_quantity_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityValidationIssue:
    """Structured diagnostic emitted during quantity observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class QuantityValidationResult:
    """Immutable validation report for physical quantity observations."""

    is_valid: bool
    issues: tuple[QuantityValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_quantity_observation(
    obs: QuantityObservation,
    *,
    require_registered_unit: bool = False,
    require_external_source_for_actuals: bool = False,
    require_uncertainty_for_metered: bool = False,
) -> QuantityValidationResult:
    """Validate unit registration, provenance alignment, and basis-specific metadata on a :class:`QuantityObservation`."""
    if not isinstance(obs, QuantityObservation):
        raise TypeError("obs must be a QuantityObservation")
    issues: list[QuantityValidationIssue] = []

    try:
        parse_unit(obs.unit)
    except Exception:
        issues.append(
            QuantityValidationIssue(
                code="UNREGISTERED_QUANTITY_UNIT",
                message=f"Quantity unit {obs.unit!r} is not registered in Core Units",
                severity="error" if require_registered_unit else "warning",
                field_path="quantity.unit",
            )
        )

    if obs.quantity_stage is QuantityStage.METERED and obs.provenance_kind is QuantityProvenanceKind.CONTRACTUAL_TERM:
        issues.append(
            QuantityValidationIssue(
                code="METERED_QUANTITY_CONTRACTUAL_PROVENANCE",
                message="Metered physical quantity cannot originate from CONTRACTUAL_TERM provenance",
                field_path="provenance_kind",
            )
        )

    if require_external_source_for_actuals and obs.quantity_stage in {
        QuantityStage.METERED,
        QuantityStage.DELIVERED,
        QuantityStage.ALLOCATED,
    }:
        if obs.source_reference is None:
            issues.append(
                QuantityValidationIssue(
                    code="MISSING_EXTERNAL_SOURCE_REFERENCE",
                    message=f"Actual {obs.quantity_stage.value} quantity requires source_reference",
                    field_path="source_reference",
                )
            )

    if require_uncertainty_for_metered and obs.quantity_stage is QuantityStage.METERED and obs.measurement_uncertainty is None:
        issues.append(
            QuantityValidationIssue(
                code="MISSING_MEASUREMENT_UNCERTAINTY",
                message="Metered quantity requires measurement_uncertainty metadata",
                field_path="measurement_uncertainty",
            )
        )

    if obs.measurement_basis is MeasurementBasis.STANDARD_CONDITIONS:
        if (
            obs.reference_conditions is None
            or obs.reference_conditions.temperature is None
            or obs.reference_conditions.pressure is None
        ):
            issues.append(
                QuantityValidationIssue(
                    code="STANDARD_CONDITIONS_MISSING_TP",
                    message="STANDARD_CONDITIONS quantity requires reference temperature and pressure",
                    field_path="reference_conditions",
                )
            )

    if obs.measurement_basis is MeasurementBasis.ENERGY_EQUIVALENT:
        if (
            obs.reference_conditions is None
            or obs.reference_conditions.calorific_basis is CalorificBasis.NOT_APPLICABLE
        ):
            issues.append(
                QuantityValidationIssue(
                    code="ENERGY_EQUIVALENT_MISSING_CALORIFIC_BASIS",
                    message="ENERGY_EQUIVALENT quantity should declare GCV_HHV or NCV_LHV calorific_basis",
                    severity="warning",
                    field_path="reference_conditions.calorific_basis",
                )
            )

    return QuantityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
