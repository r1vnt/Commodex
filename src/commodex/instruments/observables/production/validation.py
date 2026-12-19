"""Validation for production observations and actual-vs-capacity consistency (Section 19)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import ProductionBasisKind, ProductionObservation

__all__ = (
    "ProductionValidationIssue",
    "ProductionValidationResult",
    "validate_production_observation",
    "validate_actual_against_capacity",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionValidationIssue:
    """Structured diagnostic emitted during production observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionValidationResult:
    """Immutable validation report for production observables."""

    is_valid: bool
    issues: tuple[ProductionValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_production_observation(
    obs: ProductionObservation,
    *,
    require_actual: bool = False,
) -> ProductionValidationResult:
    """Validate provenance and required attributes on a :class:`ProductionObservation`."""
    if not isinstance(obs, ProductionObservation):
        raise TypeError("obs must be a ProductionObservation")
    issues: list[ProductionValidationIssue] = []

    if require_actual and not obs.is_actual:
        issues.append(
            ProductionValidationIssue(
                code="NON_ACTUAL_PRODUCTION",
                message=(
                    f"Observation {obs.production_id!r} has basis_kind={obs.basis_kind.value!r}; "
                    "actual observed production is required"
                ),
                field_path="basis_kind",
            )
        )

    if obs.basis_kind is ProductionBasisKind.FORECAST and obs.forecast_issued_at is None:
        issues.append(
            ProductionValidationIssue(
                code="FORECAST_MISSING_ISSUED_TIMESTAMP",
                message=f"Forecast observation {obs.production_id!r} requires forecast_issued_at",
                field_path="forecast_issued_at",
            )
        )

    return ProductionValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_actual_against_capacity(
    actual_or_available: ProductionObservation,
    theoretical_capacity: ProductionObservation,
    *,
    tolerance_fraction: Decimal = Decimal("0"),
) -> ProductionValidationResult:
    """Check whether actual or available production stays within maximum theoretical capacity."""
    if not isinstance(actual_or_available, ProductionObservation) or not isinstance(
        theoretical_capacity, ProductionObservation
    ):
        raise TypeError("Both arguments must be ProductionObservation instances")
    issues: list[ProductionValidationIssue] = []

    if not theoretical_capacity.is_theoretical_capacity:
        issues.append(
            ProductionValidationIssue(
                code="EXPECTED_THEORETICAL_CAPACITY",
                message="Second argument must have basis_kind=THEORETICAL_CAPACITY",
                field_path="basis_kind",
            )
        )
        return ProductionValidationResult(is_valid=False, issues=tuple(issues))

    if actual_or_available.measurement_kind is not theoretical_capacity.measurement_kind:
        issues.append(
            ProductionValidationIssue(
                code="INCOMPATIBLE_MEASUREMENT_KIND",
                message=(
                    f"Cannot compare {actual_or_available.measurement_kind.value!r} directly against "
                    f"{theoretical_capacity.measurement_kind.value!r}"
                ),
                field_path="measurement_kind",
            )
        )
        return ProductionValidationResult(is_valid=False, issues=tuple(issues))

    if actual_or_available.unit.strip().lower() == theoretical_capacity.unit.strip().lower():
        obs_val = actual_or_available.value
    else:
        q = convert_units(Quantity(actual_or_available.value, actual_or_available.unit), theoretical_capacity.unit)
        obs_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    limit = theoretical_capacity.value * (Decimal("1") + tolerance_fraction)
    if obs_val > limit:
        issues.append(
            ProductionValidationIssue(
                code="EXCEEDS_THEORETICAL_CAPACITY",
                message=(
                    f"{actual_or_available.basis_kind.value} ({obs_val} {theoretical_capacity.unit}) "
                    f"exceeds theoretical capacity ({theoretical_capacity.value} {theoretical_capacity.unit})"
                ),
                field_path="value",
            )
        )

    return ProductionValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
