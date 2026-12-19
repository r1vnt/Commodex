"""Validation for interest rates, discount factors, and forward rate observations (Section 12)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.day_count.registry import DEFAULT_REGISTRY
from .types import (
    DiscountFactorObservation,
    ForwardRateObservation,
    RateDefinition,
    RateObservation,
)

__all__ = (
    "RateValidationIssue",
    "RateValidationResult",
    "validate_rate_observation",
    "validate_discount_factor",
    "validate_forward_rate",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class RateValidationIssue:
    """Structured diagnostic emitted during rate observable validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class RateValidationResult:
    """Immutable validation report for rate, discount-factor, and forward-rate observations."""

    is_valid: bool
    issues: tuple[RateValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def _check_currency(ccy: str, issues: list[RateValidationIssue]) -> None:
    if len(ccy) != 3 or not ccy.isalpha():
        issues.append(
            RateValidationIssue(
                code="INVALID_CURRENCY_CODE",
                message=f"Reference currency {ccy!r} must be a 3-letter ISO-style code",
                field_path="currency",
            )
        )


def _check_day_count(dc_id: str, require_registered: bool, issues: list[RateValidationIssue]) -> None:
    try:
        DEFAULT_REGISTRY.get(dc_id)
    except Exception:
        issues.append(
            RateValidationIssue(
                code="UNREGISTERED_DAY_COUNT_CONVENTION",
                message=f"Day-count convention {dc_id!r} is not registered in Core day_count registry",
                severity="error" if require_registered else "warning",
                field_path="day_count_convention",
            )
        )


def validate_rate_observation(
    observation: RateObservation,
    *,
    definition: RateDefinition | None = None,
    require_registered_day_count: bool = False,
    allow_negative_rates: bool = True,
) -> RateValidationResult:
    """Validate a :class:`RateObservation`, optionally cross-checking against its :class:`RateDefinition`."""
    if not isinstance(observation, RateObservation):
        raise TypeError("observation must be a RateObservation")
    issues: list[RateValidationIssue] = []

    _check_currency(observation.currency, issues)
    _check_day_count(observation.day_count_convention, require_registered_day_count, issues)

    if not allow_negative_rates and observation.as_decimal_rate < _ZERO:
        issues.append(
            RateValidationIssue(
                code="NEGATIVE_RATE_NOT_ALLOWED",
                message=f"Rate observation {observation.rate_id!r} has negative value {observation.as_decimal_rate}",
                field_path="value",
            )
        )

    if definition is not None:
        if not isinstance(definition, RateDefinition):
            raise TypeError("definition must be a RateDefinition or None")
        if observation.rate_id != definition.rate_id:
            issues.append(
                RateValidationIssue(
                    code="RATE_ID_MISMATCH",
                    message=f"Observation rate_id ({observation.rate_id!r}) != definition ({definition.rate_id!r})",
                    field_path="rate_id",
                )
            )
        if observation.currency != definition.currency:
            issues.append(
                RateValidationIssue(
                    code="CURRENCY_MISMATCH",
                    message=f"Observation currency ({observation.currency!r}) != definition ({definition.currency!r})",
                    field_path="currency",
                )
            )
        if observation.tenor != definition.tenor:
            issues.append(
                RateValidationIssue(
                    code="TENOR_MISMATCH",
                    message=f"Observation tenor ({observation.tenor!r}) != definition ({definition.tenor!r})",
                    field_path="tenor",
                )
            )
        if observation.day_count_convention != definition.day_count_convention:
            issues.append(
                RateValidationIssue(
                    code="DAY_COUNT_MISMATCH",
                    message=(
                        f"Observation day_count ({observation.day_count_convention!r}) != "
                        f"definition ({definition.day_count_convention!r})"
                    ),
                    field_path="day_count_convention",
                )
            )
        if observation.compounding is not definition.compounding:
            issues.append(
                RateValidationIssue(
                    code="COMPOUNDING_MISMATCH",
                    message=(
                        f"Observation compounding ({observation.compounding.value!r}) != "
                        f"definition ({definition.compounding.value!r})"
                    ),
                    field_path="compounding",
                )
            )
        if not definition.is_effective_on(observation.reference_date):
            issues.append(
                RateValidationIssue(
                    code="OBSERVATION_OUTSIDE_EFFECTIVE_PERIOD",
                    message=f"Reference date {observation.reference_date} is outside definition effective period",
                    field_path="reference_date",
                )
            )

    return RateValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_discount_factor(
    df: DiscountFactorObservation,
    *,
    require_registered_day_count: bool = False,
    allow_above_unity: bool = True,
) -> RateValidationResult:
    """Validate an externally supplied :class:`DiscountFactorObservation`."""
    if not isinstance(df, DiscountFactorObservation):
        raise TypeError("df must be a DiscountFactorObservation")
    issues: list[RateValidationIssue] = []

    _check_currency(df.currency, issues)
    _check_day_count(df.day_count_convention, require_registered_day_count, issues)

    if df.value <= _ZERO:
        issues.append(
            RateValidationIssue(
                code="NON_POSITIVE_DISCOUNT_FACTOR",
                message=f"Discount factor must be strictly positive (got {df.value})",
                field_path="value",
            )
        )
    if df.valuation_date == df.maturity_date and df.value != _ONE:
        issues.append(
            RateValidationIssue(
                code="ZERO_TENOR_DF_NOT_UNITY",
                message=f"Discount factor at valuation_date == maturity_date must be 1 (got {df.value})",
                field_path="value",
            )
        )
    if not allow_above_unity and df.value > _ONE:
        issues.append(
            RateValidationIssue(
                code="DISCOUNT_FACTOR_EXCEEDS_UNITY",
                message=f"Discount factor {df.value} exceeds 1 (implies negative zero rate)",
                field_path="value",
            )
        )

    return RateValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_forward_rate(
    fwd: ForwardRateObservation,
    *,
    require_registered_day_count: bool = False,
    allow_negative_rates: bool = True,
) -> RateValidationResult:
    """Validate an externally supplied :class:`ForwardRateObservation`."""
    if not isinstance(fwd, ForwardRateObservation):
        raise TypeError("fwd must be a ForwardRateObservation")
    issues: list[RateValidationIssue] = []

    _check_currency(fwd.currency, issues)
    _check_day_count(fwd.day_count_convention, require_registered_day_count, issues)

    if fwd.accrual_start < fwd.valuation_date:
        issues.append(
            RateValidationIssue(
                code="FORWARD_ACCRUAL_PRECEDES_VALUATION",
                message=f"accrual_start ({fwd.accrual_start}) precedes valuation_date ({fwd.valuation_date})",
                severity="warning",
                field_path="accrual_start",
            )
        )
    if not allow_negative_rates and fwd.as_decimal_rate < _ZERO:
        issues.append(
            RateValidationIssue(
                code="NEGATIVE_FORWARD_RATE_NOT_ALLOWED",
                message=f"Forward rate {fwd.forward_rate_id!r} has negative value {fwd.as_decimal_rate}",
                field_path="value",
            )
        )

    return RateValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
