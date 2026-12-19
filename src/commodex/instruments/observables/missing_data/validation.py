"""Validation enforcing Section 39.2 strict contractual and anti-look-ahead invariants."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .types import (
    MissingDataContext,
    ResolvedDataPoint,
    ValueResolutionCategory,
)

__all__ = (
    "MissingDataValidationIssue",
    "MissingDataValidationReport",
    "validate_missing_data_resolution",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MissingDataValidationIssue:
    """Single validation issue found in a resolved missing-data sequence."""

    code: str
    message: str
    severity: str = "error"
    slot_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MissingDataValidationReport:
    """Structured validation outcome for resolved missing-data output."""

    is_valid: bool
    issues: tuple[MissingDataValidationIssue, ...]

    @property
    def errors(self) -> tuple[MissingDataValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[MissingDataValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def validate_missing_data_resolution(
    points: Sequence[ResolvedDataPoint],
    *,
    context: MissingDataContext | str = MissingDataContext.CONTRACTUAL_FIXING,
    allow_lookahead: bool = False,
    allow_analytical_imputation: bool = False,
    allow_unresolved: bool = False,
) -> MissingDataValidationReport:
    """Validate that resolved data points obey Section 39.2 contractual, provenance, and look-ahead rules."""
    ctx = context if isinstance(context, MissingDataContext) else MissingDataContext(str(context))
    issues: list[MissingDataValidationIssue] = []

    for p in points:
        if not isinstance(p, ResolvedDataPoint):
            raise TypeError("All points must be ResolvedDataPoint instances")

        if p.resolution_category is ValueResolutionCategory.OBSERVED_ORIGINAL and p.is_imputed:
            issues.append(
                MissingDataValidationIssue(
                    code="IMPUTED_MARKED_OBSERVED_ORIGINAL",
                    message="Imputed value cannot carry ValueResolutionCategory.OBSERVED_ORIGINAL",
                    slot_id=p.slot_id,
                )
            )

        if p.resolution_category is not ValueResolutionCategory.UNRESOLVED_MISSING and p.value is None:
            issues.append(
                MissingDataValidationIssue(
                    code="RESOLVED_CATEGORY_WITHOUT_VALUE",
                    message=f"Point categorised as {p.resolution_category.value} has value=None",
                    slot_id=p.slot_id,
                )
            )

        if p.introduces_lookahead_bias and not allow_lookahead:
            issues.append(
                MissingDataValidationIssue(
                    code="PROHIBITED_LOOKAHEAD_BIAS",
                    message=f"Point introduces look-ahead bias, prohibited in {ctx.value} context",
                    slot_id=p.slot_id,
                )
            )

        if (
            ctx in (MissingDataContext.CONTRACTUAL_FIXING, MissingDataContext.PHYSICAL_SETTLEMENT)
            and p.resolution_category
            in (
                ValueResolutionCategory.ANALYTICAL_IMPUTATION,
                ValueResolutionCategory.MODEL_PROJECTION,
                ValueResolutionCategory.SYNTHETIC_SCENARIO,
            )
            and not allow_analytical_imputation
        ):
            issues.append(
                MissingDataValidationIssue(
                    code="NON_CONTRACTUAL_FILL_IN_SETTLEMENT",
                    message=(
                        f"{p.resolution_category.value} is not an acceptable contractual replacement "
                        f"in {ctx.value} context"
                    ),
                    slot_id=p.slot_id,
                )
            )

        if p.is_unresolved and not allow_unresolved:
            issues.append(
                MissingDataValidationIssue(
                    code="UNRESOLVED_MISSING_OBSERVATION",
                    message=f"Slot {p.slot_id!r} remains unresolved",
                    slot_id=p.slot_id,
                )
            )

    return MissingDataValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
