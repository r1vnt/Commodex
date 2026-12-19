"""Grouped observable aggregation (by delivery period, commodity, location, or group_key) (Section 31)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime

from .arithmetic import aggregate_arithmetic_mean
from .sum import aggregate_sum
from .types import (
    AggregationInput,
    AggregationMethodKind,
    AggregationResult,
    MissingObservationHandling,
)
from .weighted import aggregate_weighted_mean

__all__ = (
    "aggregate_by_group",
)


def aggregate_by_group(
    observations: Sequence[AggregationInput],
    *,
    method: AggregationMethodKind | str = AggregationMethodKind.ARITHMETIC_MEAN,
    key_fn: Callable[[AggregationInput], str] | None = None,
    as_of: date | datetime | None = None,
    missing_policy: MissingObservationHandling = MissingObservationHandling.RAISE,
    target_unit: str | None = None,
    allow_unit_conversion: bool = True,
) -> dict[str, AggregationResult]:
    """Partition observations by ``key_fn`` (or ``obs.group_key``) and aggregate each group independently."""
    if not observations:
        raise ValueError("observations cannot be empty")
    meth = method if isinstance(method, AggregationMethodKind) else AggregationMethodKind(str(method))

    buckets: dict[str, list[AggregationInput]] = {}
    for obs in observations:
        gkey = key_fn(obs) if key_fn is not None else obs.group_key
        if not gkey:
            raise ValueError(f"Missing group_key on observation {obs.observation_id!r}")
        buckets.setdefault(gkey, []).append(obs)

    out: dict[str, AggregationResult] = {}
    for gkey in sorted(buckets):
        items = buckets[gkey]
        if meth is AggregationMethodKind.ARITHMETIC_MEAN:
            out[gkey] = aggregate_arithmetic_mean(
                items, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.WEIGHTED_MEAN:
            out[gkey] = aggregate_weighted_mean(
                items, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        elif meth is AggregationMethodKind.SUM:
            out[gkey] = aggregate_sum(
                items, as_of=as_of, missing_policy=missing_policy, target_unit=target_unit, allow_unit_conversion=allow_unit_conversion
            )
        else:
            raise ValueError(f"Unsupported grouped aggregation method: {meth.value!r}")
    return out
