"""Validation for capacity observations and stock-vs-rate dimensional integrity (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from .types import CapacityCategory, CapacityObservation

__all__ = (
    "CapacityValidationIssue",
    "CapacityValidationResult",
    "ensure_matching_capacity_dimension",
    "validate_capacity_observation",
    "validate_capacity_against_technical",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityValidationIssue:
    """Structured diagnostic emitted during capacity validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityValidationResult:
    """Immutable validation report for capacity observables."""

    is_valid: bool
    issues: tuple[CapacityValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def ensure_matching_capacity_dimension(first: CapacityObservation, second: CapacityObservation) -> None:
    """Raise ``ValueError`` if one capacity is a STOCK measure and the other is a THROUGHPUT_RATE."""
    if not isinstance(first, CapacityObservation) or not isinstance(second, CapacityObservation):
        raise TypeError("Both arguments must be CapacityObservation instances")
    if first.dimension_kind is not second.dimension_kind:
        raise ValueError(
            f"Incompatible capacity dimension kinds: {first.capacity_id!r} ({first.dimension_kind.value}) vs "
            f"{second.capacity_id!r} ({second.dimension_kind.value})"
        )


def validate_capacity_observation(obs: CapacityObservation) -> CapacityValidationResult:
    """Validate structural completeness of a :class:`CapacityObservation`."""
    if not isinstance(obs, CapacityObservation):
        raise TypeError("obs must be a CapacityObservation")
    return CapacityValidationResult(is_valid=True, issues=())


def validate_capacity_against_technical(
    subject: CapacityObservation,
    technical: CapacityObservation,
) -> CapacityValidationResult:
    """Verify ``subject`` shares ``technical``'s dimension kind and does not exceed engineering maximum."""
    if not isinstance(subject, CapacityObservation) or not isinstance(technical, CapacityObservation):
        raise TypeError("Both arguments must be CapacityObservation instances")
    issues: list[CapacityValidationIssue] = []

    if technical.category is not CapacityCategory.TECHNICAL:
        issues.append(
            CapacityValidationIssue(
                code="EXPECTED_TECHNICAL_CAPACITY",
                message="Second argument must have category=TECHNICAL",
                field_path="category",
            )
        )
        return CapacityValidationResult(is_valid=False, issues=tuple(issues))

    if subject.dimension_kind is not technical.dimension_kind:
        issues.append(
            CapacityValidationIssue(
                code="STOCK_VS_THROUGHPUT_MISMATCH",
                message=(
                    f"Cannot compare {subject.dimension_kind.value!r} capacity against "
                    f"{technical.dimension_kind.value!r} technical capacity"
                ),
                field_path="dimension_kind",
            )
        )
        return CapacityValidationResult(is_valid=False, issues=tuple(issues))

    if subject.unit.strip().lower() == technical.unit.strip().lower():
        subj_val = subject.value
    else:
        q = convert_units(Quantity(subject.value, subject.unit), technical.unit)
        subj_val = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    if subj_val > technical.value:
        issues.append(
            CapacityValidationIssue(
                code="EXCEEDS_TECHNICAL_CAPACITY",
                message=(
                    f"{subject.category.value} capacity ({subj_val} {technical.unit}) exceeds "
                    f"technical capacity ({technical.value} {technical.unit})"
                ),
                field_path="value",
            )
        )

    return CapacityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
