"""Validation and observed-vs-derived reconciliation for commodity spread observables (Section 11)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from .derived import compute_leg_timing_mismatch
from .types import (
    SpreadObservation,
    SpreadOriginKind,
    TimingSynchronisationPolicy,
)

__all__ = (
    "SpreadValidationIssue",
    "SpreadValidationResult",
    "validate_leg_synchronisation",
    "validate_spread_observation",
    "compare_observed_and_derived_spread",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadValidationIssue:
    """Structured diagnostic emitted during spread observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadValidationResult:
    """Immutable validation report for spread observables."""

    is_valid: bool
    issues: tuple[SpreadValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_leg_synchronisation(
    spread: SpreadObservation,
    *,
    policy: TimingSynchronisationPolicy,
) -> SpreadValidationResult:
    """Validate leg reference dates and timing mismatch on a :class:`SpreadObservation`."""
    if not isinstance(spread, SpreadObservation):
        raise TypeError("spread must be a SpreadObservation")
    if not isinstance(policy, TimingSynchronisationPolicy):
        raise TypeError("policy must be a TimingSynchronisationPolicy")

    issues: list[SpreadValidationIssue] = []
    if len(spread.legs) >= 2:
        if policy.require_same_reference_date:
            dates = {leg.reference_date for leg in spread.legs}
            if len(dates) > 1:
                issues.append(
                    SpreadValidationIssue(
                        code="MISMATCHED_LEG_REFERENCE_DATES",
                        message=f"Legs span multiple reference dates: {sorted(dates)}",
                        field_path="legs.reference_date",
                    )
                )
        missing_ts = [leg.leg_id for leg in spread.legs if leg.effective_timestamp is None]
        if policy.require_timestamps and missing_ts:
            issues.append(
                SpreadValidationIssue(
                    code="MISSING_LEG_TIMESTAMPS",
                    message=f"Legs missing required timestamps: {missing_ts}",
                    field_path="legs.observed_at",
                )
            )
        mismatch = compute_leg_timing_mismatch(spread.legs)
        if policy.max_timing_mismatch is not None:
            if mismatch is None and missing_ts:
                issues.append(
                    SpreadValidationIssue(
                        code="UNVERIFIABLE_TIMING_MISMATCH",
                        message="Cannot check max_timing_mismatch because leg timestamps are missing",
                        field_path="legs.observed_at",
                    )
                )
            elif mismatch is not None and mismatch > policy.max_timing_mismatch:
                issues.append(
                    SpreadValidationIssue(
                        code="EXCESSIVE_LEG_TIMING_MISMATCH",
                        message=f"Leg timing mismatch ({mismatch}) exceeds limit ({policy.max_timing_mismatch})",
                        field_path="provenance.timing_mismatch",
                    )
                )

    return SpreadValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_spread_observation(
    spread: SpreadObservation,
    *,
    require_directly_observed: bool = False,
    sync_policy: TimingSynchronisationPolicy | None = None,
    max_timing_mismatch: timedelta | None = None,
) -> SpreadValidationResult:
    """Validate provenance, legs, and synchronisation constraints on a :class:`SpreadObservation`."""
    if not isinstance(spread, SpreadObservation):
        raise TypeError("spread must be a SpreadObservation")
    issues: list[SpreadValidationIssue] = []

    if require_directly_observed and not spread.is_directly_observed:
        issues.append(
            SpreadValidationIssue(
                code="DERIVED_SPREAD_NOT_DIRECTLY_OBSERVED",
                message=(
                    f"Spread {spread.spread_id!r} has origin_kind={spread.origin_kind.value!r}; "
                    "a directly observed spread is required"
                ),
                field_path="origin_kind",
            )
        )

    if spread.origin_kind is SpreadOriginKind.DERIVED_FROM_LEGS and len(spread.legs) < 2:
        issues.append(
            SpreadValidationIssue(
                code="DERIVED_SPREAD_MISSING_LEGS",
                message=f"Derived spread {spread.spread_id!r} must record at least two leg observations",
                field_path="legs",
            )
        )

    pol = sync_policy
    if pol is None and max_timing_mismatch is not None:
        pol = TimingSynchronisationPolicy(max_timing_mismatch=max_timing_mismatch)
    if pol is not None:
        sync_res = validate_leg_synchronisation(spread, policy=pol)
        issues.extend(sync_res.issues)

    return SpreadValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def compare_observed_and_derived_spread(
    observed: SpreadObservation,
    derived: SpreadObservation,
) -> Decimal:
    """Return exact discrepancy ``observed.value - derived.value`` between a market spread and a leg-derived spread."""
    if not isinstance(observed, SpreadObservation) or not isinstance(derived, SpreadObservation):
        raise TypeError("observed and derived must be SpreadObservation instances")
    if not observed.is_directly_observed:
        raise ValueError("First argument must be a DIRECTLY_OBSERVED spread")
    if not derived.is_derived:
        raise ValueError("Second argument must be a DERIVED_FROM_LEGS spread")
    if observed.currency != derived.currency:
        raise ValueError(f"Currency mismatch ({observed.currency} vs {derived.currency})")
    if observed.quotation_unit.lower() != derived.quotation_unit.lower():
        raise ValueError(f"Quotation unit mismatch ({observed.quotation_unit} vs {derived.quotation_unit})")
    return observed.value - derived.value
