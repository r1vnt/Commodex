"""Validation for operational observables, force-majeure separation, dispatch constraints, and consistency (Section 23)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .availability import AvailabilityObservation
from .curtailment import CurtailmentObservation
from .dispatch import ActualDispatchObservation, DispatchInstructionObservation
from .downtime import DowntimeObservation
from .interruption import InterruptionObservation
from .operational_constraints import OperationalConstraintObservation
from .outage import OperationalOutageObservation
from .types import ForceMajeureClaimStatus

__all__ = (
    "OperationsValidationIssue",
    "OperationsValidationResult",
    "validate_force_majeure_separation",
    "validate_availability_consistency",
    "validate_dispatch_against_constraints",
    "validate_curtailment_consistency",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationsValidationIssue:
    """Structured diagnostic emitted during operational observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationsValidationResult:
    """Immutable validation report for operational observables."""

    is_valid: bool
    issues: tuple[OperationsValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_force_majeure_separation(
    obs: OperationalOutageObservation | DowntimeObservation | InterruptionObservation,
    *,
    require_contractual_determination_for_fm: bool = True,
) -> OperationsValidationResult:
    """Verify operational outages/interruptions are not conflated with legally established force majeure."""
    if not isinstance(obs, (OperationalOutageObservation, DowntimeObservation, InterruptionObservation)):
        raise TypeError("obs must be an OperationalOutageObservation, DowntimeObservation, or InterruptionObservation")
    issues: list[OperationsValidationIssue] = []

    if obs.force_majeure_status is ForceMajeureClaimStatus.CLAIMED_BY_OPERATOR:
        issues.append(
            OperationsValidationIssue(
                code="FORCE_MAJEURE_UNVERIFIED_CLAIM",
                message=(
                    "Operator claimed force majeure, but legal force majeure has not been contractually determined; "
                    "do not treat as established force majeure without contractual adjudication"
                ),
                severity="warning",
                field_path="force_majeure_status",
            )
        )
    elif obs.force_majeure_status is ForceMajeureClaimStatus.CONTRACTUALLY_DETERMINED:
        if require_contractual_determination_for_fm and obs.contractual_determination_reference is None:
            issues.append(
                OperationsValidationIssue(
                    code="MISSING_CONTRACTUAL_FM_DETERMINATION",
                    message="CONTRACTUALLY_DETERMINED force majeure requires contractual_determination_reference",
                    severity="error",
                    field_path="contractual_determination_reference",
                )
            )

    return OperationsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_availability_consistency(
    obs: AvailabilityObservation,
    *,
    tolerance: Decimal = Decimal("1e-6"),
) -> OperationsValidationResult:
    """Validate internal consistency of availability_factor vs available/reference capacity or hours."""
    if not isinstance(obs, AvailabilityObservation):
        raise TypeError("obs must be an AvailabilityObservation")
    issues: list[OperationsValidationIssue] = []

    if obs.available_capacity is not None and obs.reference_capacity is not None:
        if obs.available_capacity > obs.reference_capacity:
            issues.append(
                OperationsValidationIssue(
                    code="AVAILABLE_EXCEEDS_REFERENCE_CAPACITY",
                    message=f"available_capacity ({obs.available_capacity}) exceeds reference_capacity ({obs.reference_capacity})",
                    field_path="available_capacity",
                )
            )
        else:
            expected = obs.available_capacity / obs.reference_capacity
            if abs(obs.availability_factor - expected) > tolerance:
                issues.append(
                    OperationsValidationIssue(
                        code="AVAILABILITY_FACTOR_CAPACITY_MISMATCH",
                        message=(
                            f"availability_factor ({obs.availability_factor}) differs from "
                            f"available/reference ratio ({expected})"
                        ),
                        field_path="availability_factor",
                    )
                )

    if obs.available_hours is not None and obs.period_hours is not None:
        if obs.available_hours > obs.period_hours:
            issues.append(
                OperationsValidationIssue(
                    code="AVAILABLE_EXCEEDS_PERIOD_HOURS",
                    message=f"available_hours ({obs.available_hours}) exceeds period_hours ({obs.period_hours})",
                    field_path="available_hours",
                )
            )

    return OperationsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_dispatch_against_constraints(
    dispatch: DispatchInstructionObservation | ActualDispatchObservation,
    constraints: Sequence[OperationalConstraintObservation],
) -> OperationsValidationResult:
    """Verify a dispatch instruction or metered dispatch respects binding operational constraints."""
    if not isinstance(dispatch, (DispatchInstructionObservation, ActualDispatchObservation)):
        raise TypeError("dispatch must be DispatchInstructionObservation or ActualDispatchObservation")
    issues: list[OperationsValidationIssue] = []
    val = dispatch.instructed_value if isinstance(dispatch, DispatchInstructionObservation) else dispatch.actual_value

    for constraint in constraints:
        if not isinstance(constraint, OperationalConstraintObservation):
            raise TypeError("constraints must contain OperationalConstraintObservation instances")
        if constraint.facility_id != dispatch.facility_id:
            continue
        if constraint.unit.strip().lower() == dispatch.unit.strip().lower():
            aligned = val
        else:
            q = convert_units(Quantity(val, dispatch.unit), constraint.unit)
            aligned = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))
        if not constraint.is_satisfied(aligned):
            issues.append(
                OperationsValidationIssue(
                    code="OPERATIONAL_CONSTRAINT_BREACH",
                    message=(
                        f"Dispatch value {aligned} {constraint.unit} breaches constraint "
                        f"{constraint.constraint_id!r} ({constraint.constraint_kind.value}: "
                        f"[{constraint.lower_bound}, {constraint.upper_bound}])"
                    ),
                    severity="error" if constraint.is_binding else "warning",
                    field_path="constraints",
                )
            )

    return OperationsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_curtailment_consistency(
    obs: CurtailmentObservation,
    *,
    tolerance: Decimal = _ZERO,
) -> OperationsValidationResult:
    """Validate ``curtailed_quantity == potential_quantity - actual_quantity`` when both are present."""
    if not isinstance(obs, CurtailmentObservation):
        raise TypeError("obs must be a CurtailmentObservation")
    issues: list[OperationsValidationIssue] = []

    if obs.potential_quantity is not None and obs.actual_quantity is not None:
        expected = obs.potential_quantity - obs.actual_quantity
        if abs(obs.curtailed_quantity - expected) > tolerance:
            issues.append(
                OperationsValidationIssue(
                    code="CURTAILMENT_BALANCE_MISMATCH",
                    message=(
                        f"curtailed_quantity ({obs.curtailed_quantity}) differs from "
                        f"potential - actual ({expected})"
                    ),
                    field_path="curtailed_quantity",
                )
            )

    return OperationsValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
