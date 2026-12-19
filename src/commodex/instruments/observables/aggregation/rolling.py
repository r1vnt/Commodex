"""Observable-aware rolling window aggregator (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from .arithmetic import aggregate_arithmetic_mean
from .extrema import aggregate_maximum, aggregate_minimum
from .median import aggregate_median
from .sum import aggregate_sum
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)

__all__ = (
    "aggregate_rolling",
)


def aggregate_rolling(
    observations: Sequence[AggregationInput],
    *,
    window_size: int,
    method: AggregationMethodKind | str = AggregationMethodKind.ARITHMETIC_MEAN,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
) -> tuple[AggregationResult, ...]:
    """Compute rolling-window :class:`AggregationResult` sequence of width ``window_size``."""
    if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size <= 0:
        raise ValueError("window_size must be a positive integer")
    seq = tuple(observations)
    if len(seq) < window_size:
        raise ValueError(f"Need at least window_size={window_size} observations (got {len(seq)})")

    meth = method if isinstance(method, AggregationMethodKind) else AggregationMethodKind(str(method))
    out: list[AggregationResult] = []
    for end in range(window_size, len(seq) + 1):
        chunk = seq[end - window_size : end]
        if meth is AggregationMethodKind.ARITHMETIC_MEAN:
            res = aggregate_arithmetic_mean(
                chunk, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.SUM:
            res = aggregate_sum(
                chunk, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.MINIMUM:
            res = aggregate_minimum(
                chunk, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.MAXIMUM:
            res = aggregate_maximum(
                chunk, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.MEDIAN:
            res = aggregate_median(
                chunk, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        else:
            raise ValueError(f"Rolling aggregation does not support method={meth.value!r}")
        out.append(res)
    return tuple(out)
