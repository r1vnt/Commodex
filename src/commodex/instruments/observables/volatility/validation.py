"""Validation for volatility, correlation, and supplied term-structure observations (Section 14)."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import VolatilityModelConvention, VolatilityQuoteCoordinate, VolatilityQuoteScale
from .types import (
    CorrelationObservation,
    VolatilityObservation,
    VolatilityTermStructureObservation,
)

__all__ = (
    "VolatilityValidationIssue",
    "VolatilityValidationResult",
    "validate_volatility_observation",
    "validate_correlation_observation",
    "validate_volatility_term_structure",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityValidationIssue:
    """Structured diagnostic emitted during volatility or correlation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityValidationResult:
    """Immutable validation report for volatility observables."""

    is_valid: bool
    issues: tuple[VolatilityValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_volatility_observation(
    obs: VolatilityObservation,
    *,
    require_expiry: bool = False,
) -> VolatilityValidationResult:
    """Validate dimensional consistency of a :class:`VolatilityObservation`."""
    if not isinstance(obs, VolatilityObservation):
        raise TypeError("obs must be a VolatilityObservation")
    issues: list[VolatilityValidationIssue] = []

    if obs.model_convention is VolatilityModelConvention.NORMAL:
        if obs.quote_scale not in {VolatilityQuoteScale.PRICE_UNIT_VOLATILITY, VolatilityQuoteScale.BASIS_POINTS}:
            issues.append(
                VolatilityValidationIssue(
                    code="NORMAL_VOL_INCOMPATIBLE_SCALE",
                    message=(
                        f"Normal volatility should use PRICE_UNIT_VOLATILITY or BASIS_POINTS "
                        f"(got {obs.quote_scale.value!r})"
                    ),
                    field_path="quote_scale",
                )
            )
        if obs.currency is None or obs.price_unit is None:
            issues.append(
                VolatilityValidationIssue(
                    code="NORMAL_VOL_MISSING_PRICE_UNITS",
                    message="Normal volatility requires currency and price_unit attribution",
                    field_path="currency,price_unit",
                )
            )
    else:
        if obs.quote_scale is VolatilityQuoteScale.PRICE_UNIT_VOLATILITY:
            issues.append(
                VolatilityValidationIssue(
                    code="RELATIVE_VOL_WITH_PRICE_UNIT_SCALE",
                    message=(
                        f"{obs.model_convention.value!r} volatility cannot use PRICE_UNIT_VOLATILITY scale"
                    ),
                    field_path="quote_scale",
                )
            )

    if obs.quote_coordinate is VolatilityQuoteCoordinate.STRIKE and obs.coordinate_value is None:
        issues.append(
            VolatilityValidationIssue(
                code="STRIKE_COORDINATE_MISSING_VALUE",
                message="Strike-quoted volatility requires coordinate_value (strike)",
                field_path="coordinate_value",
            )
        )
    if obs.quote_coordinate is VolatilityQuoteCoordinate.DELTA and obs.coordinate_value is None:
        issues.append(
            VolatilityValidationIssue(
                code="DELTA_COORDINATE_MISSING_VALUE",
                message="Delta-quoted volatility requires coordinate_value (delta)",
                field_path="coordinate_value",
            )
        )
    if require_expiry and obs.expiry is None:
        issues.append(
            VolatilityValidationIssue(
                code="MISSING_EXPIRY",
                message=f"Volatility observation {obs.volatility_id!r} requires expiry",
                field_path="expiry",
            )
        )

    return VolatilityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_correlation_observation(obs: CorrelationObservation) -> VolatilityValidationResult:
    """Validate structural integrity of a :class:`CorrelationObservation`."""
    if not isinstance(obs, CorrelationObservation):
        raise TypeError("obs must be a CorrelationObservation")
    return VolatilityValidationResult(is_valid=True, issues=())


def validate_volatility_term_structure(ts: VolatilityTermStructureObservation) -> VolatilityValidationResult:
    """Validate uniqueness and ordering of externally supplied term-structure expiry points."""
    if not isinstance(ts, VolatilityTermStructureObservation):
        raise TypeError("ts must be a VolatilityTermStructureObservation")
    issues: list[VolatilityValidationIssue] = []

    expiries = [p.expiry for p in ts.points]
    if len(set(expiries)) != len(expiries):
        issues.append(
            VolatilityValidationIssue(
                code="DUPLICATE_TERM_STRUCTURE_EXPIRY",
                message="Volatility term structure contains duplicate expiry points",
                field_path="points",
            )
        )

    date_expiries = [e for e in expiries if not isinstance(e, str)]
    if len(date_expiries) == len(expiries) and date_expiries != sorted(date_expiries):
        issues.append(
            VolatilityValidationIssue(
                code="UNSORTED_TERM_STRUCTURE_EXPIRIES",
                message="Term structure expiry dates are not monotonically increasing",
                severity="warning",
                field_path="points",
            )
        )

    return VolatilityValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
