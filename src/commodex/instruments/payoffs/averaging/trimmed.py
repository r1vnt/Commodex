"""Trimmed mean averaging for explicitly defined outlier-exclusion contracts (Section 9.3).

Supported mathematical structure for contracts that expressly specify high/low trimming rules;
not assumed to be a universal commodity standard.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...observables.aggregation.arithmetic import aggregate_arithmetic_mean
from ...observables.aggregation.base import prepare_aggregation_inputs
from ...observables.aggregation.types import AggregationInput, MissingObservationHandling
from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import DimensionalValue, PrimitiveDomainError, _exact_decimal
from .base import AverageEvaluationResult, AveragingMethod, coerce_aggregation_inputs

__all__ = (
    "TrimmedRule",
    "compute_trimmed_average",
)


@dataclass(frozen=True, slots=True)
class TrimmedRule:
    """Explicit contractual outlier-exclusion rule specifying fraction or fixed low/high drop counts."""

    trim_fraction: Decimal | None = None
    drop_lowest: int = 0
    drop_highest: int = 0

    def __post_init__(self) -> None:
        if self.trim_fraction is not None:
            tf = _exact_decimal(self.trim_fraction, "trim_fraction")
            if tf < Decimal("0") or tf >= Decimal("0.5"):
                raise ValueError(f"trim_fraction must lie in [0, 0.5) (got {tf})")
            object.__setattr__(self, "trim_fraction", tf)
        if isinstance(self.drop_lowest, bool) or not isinstance(self.drop_lowest, int) or self.drop_lowest < 0:
            raise ValueError("drop_lowest must be an int >= 0")
        if isinstance(self.drop_highest, bool) or not isinstance(self.drop_highest, int) or self.drop_highest < 0:
            raise ValueError("drop_highest must be an int >= 0")


def compute_trimmed_average(
    observations: FixingSeries | Sequence[AggregationInput | DimensionalValue | Decimal | int | str],
    *,
    rule: TrimmedRule | None = None,
    trim_fraction: Decimal | None = None,
    unit: str = "1",
    currency: str | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    expected_count: int | None = None,
) -> AverageEvaluationResult:
    """Compute trimmed arithmetic mean after applying explicit contractual high/low outlier exclusion."""
    effective_rule = rule if rule is not None else TrimmedRule(trim_fraction=trim_fraction or Decimal("0"))
    inputs = coerce_aggregation_inputs(observations, unit=unit, currency=currency)
    prepared = prepare_aggregation_inputs(
        inputs,
        as_of=as_of,
        missing_policy=missing_policy,
        expected_count=expected_count,
    )
    paired = sorted(zip(prepared.aligned_values, prepared.included), key=lambda pair: pair[0])
    n = len(paired)
    if effective_rule.trim_fraction is not None:
        k_low = int(Decimal(n) * effective_rule.trim_fraction)
        k_high = k_low
    else:
        k_low = effective_rule.drop_lowest
        k_high = effective_rule.drop_highest

    if k_low + k_high >= n:
        raise PrimitiveDomainError(
            f"Trim rule removes all observations (n={n}, drop_lowest={k_low}, drop_highest={k_high})"
        )
    retained = [inp for _, inp in paired[k_low : (n - k_high if k_high > 0 else n)]]
    agg = aggregate_arithmetic_mean(retained, as_of=as_of, missing_policy=missing_policy)

    exp_n = expected_count if expected_count is not None else len(inputs)
    is_complete = n >= exp_n and exp_n > 0
    return AverageEvaluationResult(
        method=AveragingMethod.TRIMMED,
        is_complete=is_complete,
        value=agg.value if is_complete else None,
        unit=agg.unit,
        currency=agg.currency,
        observation_count=n,
        expected_count=exp_n,
        realised_weight=Decimal(len(retained)),
        outstanding_weight=Decimal(max(0, exp_n - n)),
        total_weight=Decimal(exp_n),
        finality_statuses=(agg.status.value,),
        all_final=agg.is_final,
        aggregation_result=agg,
    )
