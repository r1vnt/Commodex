"""Validation for observable aggregation results, coverage thresholds, and finality (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .types import AggregationResult, _non_negative_decimal

__all__ = (
    "AggregationValidationIssue",
    "AggregationValidationResult",
    "validate_aggregation_result",
)

_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationValidationIssue:
    """Structured diagnostic emitted during aggregation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class AggregationValidationResult:
    """Immutable validation report for an :class:`AggregationResult`."""

    is_valid: bool
    issues: tuple[AggregationValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_aggregation_result(
    result: AggregationResult,
    *,
    require_final: bool = False,
    min_weight_coverage: Decimal | int | str | None = None,
    min_count_coverage: Decimal | int | str | None = None,
) -> AggregationValidationResult:
    """Validate finality and minimum count/weight coverage thresholds on an :class:`AggregationResult`."""
    if not isinstance(result, AggregationResult):
        raise TypeError("result must be an AggregationResult")
    issues: list[AggregationValidationIssue] = []

    if require_final and not result.is_final:
        issues.append(
            AggregationValidationIssue(
                code="AGGREGATE_NOT_FINAL",
                message=(
                    f"Aggregate status={result.status.value!r}, is_complete={result.coverage.is_complete} "
                    "cannot be treated as a final settlement aggregate"
                ),
                field_path="status",
            )
        )

    if min_weight_coverage is not None:
        min_w = _non_negative_decimal(min_weight_coverage, "min_weight_coverage")
        if min_w > _ONE:
            raise ValueError("min_weight_coverage must be in [0, 1]")
        if result.coverage.weight_coverage_ratio < min_w:
            issues.append(
                AggregationValidationIssue(
                    code="WEIGHT_COVERAGE_BELOW_THRESHOLD",
                    message=(
                        f"weight_coverage_ratio ({result.coverage.weight_coverage_ratio}) "
                        f"< min_weight_coverage ({min_w})"
                    ),
                    field_path="coverage.weight_coverage_ratio",
                )
            )

    if min_count_coverage is not None:
        min_c = _non_negative_decimal(min_count_coverage, "min_count_coverage")
        if min_c > _ONE:
            raise ValueError("min_count_coverage must be in [0, 1]")
        if result.coverage.count_coverage_ratio < min_c:
            issues.append(
                AggregationValidationIssue(
                    code="COUNT_COVERAGE_BELOW_THRESHOLD",
                    message=(
                        f"count_coverage_ratio ({result.coverage.count_coverage_ratio}) "
                        f"< min_count_coverage ({min_c})"
                    ),
                    field_path="coverage.count_coverage_ratio",
                )
            )

    return AggregationValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
