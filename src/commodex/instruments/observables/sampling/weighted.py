"""Weighted aggregation sampling across a sampling window (Section 29.1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from ..types import ObservationWindow
from .sampling_windows import select_window_samples
from .types import (
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    SampledObservation,
    SampleInput,
    SamplingLineage,
    SamplingMethodKind,
    _non_negative_decimal,
)

__all__ = (
    "sample_weighted",
)

_ZERO = Decimal("0")


def sample_weighted(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    window: ObservationWindow,
    explicit_weights: Mapping[str, Decimal | int | str] | None = None,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
    min_sample_count: int = 1,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
    is_partial_window: bool = False,
    official_definition_reference: str | None = None,
) -> SampledObservation:
    """Compute weighted average ``sum(v_i * w_i) / sum(w_i)`` using per-sample or explicit weights."""
    eligible = select_window_samples(
        samples,
        window=window,
        boundary_mode=boundary_mode,
        duplicate_policy=duplicate_policy,
    )
    if len(eligible) < max(1, min_sample_count):
        if empty_policy is EmptyWindowPolicy.RAISE:
            raise ValueError(f"Insufficient samples in window ({len(eligible)} < {max(1, min_sample_count)})")
        return SampledObservation(
            sample_id=sample_id,
            value=None,
            unit=eligible[0].unit if eligible else None,
            window=window,
            is_empty=True,
            lineage=SamplingLineage(
                sampling_method=SamplingMethodKind.WEIGHTED,
                boundary_mode=boundary_mode,
                source_observation_ids=tuple(s.observation_id for s in eligible),
                sample_count=len(eligible),
                min_sample_count=min_sample_count,
                duplicate_policy=duplicate_policy,
                window=window,
                is_partial_window=is_partial_window,
                official_definition_reference=official_definition_reference,
            ),
        )

    weighted_sum = _ZERO
    weight_total = _ZERO
    for s in eligible:
        if explicit_weights is not None and s.observation_id in explicit_weights:
            w = _non_negative_decimal(explicit_weights[s.observation_id], f"weight[{s.observation_id}]")
        elif s.weight is not None:
            w = s.weight
        else:
            raise ValueError(f"Missing weight for observation {s.observation_id!r}")
        weighted_sum += s.value * w
        weight_total += w

    if weight_total <= _ZERO:
        raise ValueError("Total weight must be strictly positive for weighted sampling")

    return SampledObservation(
        sample_id=sample_id,
        value=weighted_sum / weight_total,
        unit=eligible[0].unit,
        timestamp=window.end,
        window=window,
        is_empty=False,
        lineage=SamplingLineage(
            sampling_method=SamplingMethodKind.WEIGHTED,
            boundary_mode=boundary_mode,
            source_observation_ids=tuple(s.observation_id for s in eligible),
            sample_count=len(eligible),
            min_sample_count=min_sample_count,
            duplicate_policy=duplicate_policy,
            window=window,
            is_partial_window=is_partial_window,
            official_definition_reference=official_definition_reference,
        ),
        metadata={"weight_total": str(weight_total)},
    )
