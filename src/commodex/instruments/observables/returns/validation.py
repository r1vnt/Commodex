"""Validation for commodity return observations and return series (Section 15)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .types import ReturnObservation, ReturnType

__all__ = (
    "ReturnValidationIssue",
    "ReturnValidationResult",
    "validate_return_observation",
    "validate_return_series",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReturnValidationIssue:
    """Structured diagnostic emitted during return observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class ReturnValidationResult:
    """Immutable validation report for return observations and series."""

    is_valid: bool
    issues: tuple[ReturnValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_return_observation(
    obs: ReturnObservation,
    *,
    allow_missing: bool = False,
    allow_negative_denominator: bool = False,
) -> ReturnValidationResult:
    """Validate structural integrity and negative-price soundness of a :class:`ReturnObservation`."""
    if not isinstance(obs, ReturnObservation):
        raise TypeError("obs must be a ReturnObservation")
    issues: list[ReturnValidationIssue] = []

    if obs.is_missing and not allow_missing:
        issues.append(
            ReturnValidationIssue(
                code="MISSING_RETURN_OBSERVATION",
                message=f"Return observation for {obs.observable_id!r} ({obs.start_date}->{obs.end_date}) is missing",
                field_path="value",
            )
        )

    if obs.return_type in {ReturnType.SIMPLE, ReturnType.PERCENTAGE_CHANGE}:
        if obs.start_price is not None and obs.explicit_shift is None:
            if obs.start_price == _ZERO:
                issues.append(
                    ReturnValidationIssue(
                        code="ZERO_DENOMINATOR_PRICE",
                        message="Ratio return has zero starting price denominator",
                        field_path="start_price",
                    )
                )
            elif obs.start_price < _ZERO and not allow_negative_denominator:
                issues.append(
                    ReturnValidationIssue(
                        code="NEGATIVE_DENOMINATOR_PRICE",
                        message=(
                            f"Ratio return has negative starting price ({obs.start_price}) without explicit_shift"
                        ),
                        field_path="start_price",
                    )
                )

    if obs.return_type is ReturnType.LOGARITHMIC and not obs.is_missing:
        shift = obs.explicit_shift if obs.explicit_shift is not None else _ZERO
        if obs.start_price is not None and (obs.start_price + shift) <= _ZERO:
            issues.append(
                ReturnValidationIssue(
                    code="NON_POSITIVE_LOG_START_PRICE",
                    message="Logarithmic return requires strictly positive (shifted) start_price",
                    field_path="start_price",
                )
            )
        if obs.end_price is not None and (obs.end_price + shift) <= _ZERO:
            issues.append(
                ReturnValidationIssue(
                    code="NON_POSITIVE_LOG_END_PRICE",
                    message="Logarithmic return requires strictly positive (shifted) end_price",
                    field_path="end_price",
                )
            )

    if obs.return_type is ReturnType.NORMALISED and obs.scale_reference is None:
        issues.append(
            ReturnValidationIssue(
                code="NORMALISED_RETURN_MISSING_SCALE",
                message="Normalised return must retain its explicit scale_reference",
                field_path="scale_reference",
            )
        )

    return ReturnValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_return_series(
    observations: Sequence[ReturnObservation],
    *,
    allow_missing: bool = False,
    require_contiguous_dates: bool = False,
) -> ReturnValidationResult:
    """Validate homogeneity, ordering, and optional date contiguity across a return series."""
    items = tuple(observations)
    issues: list[ReturnValidationIssue] = []

    for idx, obs in enumerate(items):
        res = validate_return_observation(obs, allow_missing=allow_missing)
        for iss in res.issues:
            issues.append(
                ReturnValidationIssue(
                    code=iss.code,
                    message=f"[{idx}] {iss.message}",
                    severity=iss.severity,
                    field_path=f"[{idx}].{iss.field_path}" if iss.field_path else f"[{idx}]",
                )
            )

    rtypes = {o.return_type for o in items}
    if len(rtypes) > 1:
        issues.append(
            ReturnValidationIssue(
                code="MIXED_RETURN_TYPES",
                message=f"Return series mixes incompatible types: {sorted(r.value for r in rtypes)}",
                field_path="return_type",
            )
        )

    if require_contiguous_dates and len(items) >= 2:
        for idx in range(len(items) - 1):
            if items[idx].end_date != items[idx + 1].start_date:
                issues.append(
                    ReturnValidationIssue(
                        code="DISCONTIGUOUS_RETURN_DATES",
                        message=(
                            f"Gap or overlap between [{idx}].end_date={items[idx].end_date} "
                            f"and [{idx + 1}].start_date={items[idx + 1].start_date}"
                        ),
                        field_path=f"[{idx + 1}].start_date",
                    )
                )

    return ReturnValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
