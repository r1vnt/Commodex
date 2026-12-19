"""Additive sum sampling across a sampling window (Section 29.1).

Refuses to sum samples flagged ``is_additive=False`` (e.g. prices or instantaneous rates).
"""

from __future__ import annotations

from collections.abc import Sequence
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
)

__all__ = (
    "sample_sum",
)

_ZERO = Decimal("0")


def sample_sum(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    window: ObservationWindow,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
    min_sample_count: int = 1,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
    is_partial_window: bool = False,
) -> SampledObservation:
    """Aggregate additive quantities inside ``window`` via exact Decimal summation."""
    eligible = select_window_samples(
        samples,
        window=window,
        boundary_mode=boundary_mode,
        duplicate_policy=duplicate_policy,
    )
    for s in eligible:
        if not s.is_additive:
            raise ValueError(
                f"Cannot apply SUM sampling to non-additive observation {s.observation_id!r} (unit={s.unit!r})"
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
                sampling_method=SamplingMethodKind.SUM,
                boundary_mode=boundary_mode,
                source_observation_ids=tuple(s.observation_id for s in eligible),
                sample_count=len(eligible),
                min_sample_count=min_sample_count,
                duplicate_policy=duplicate_policy,
                window=window,
                is_partial_window=is_partial_window,
            ),
        )

    total = sum((s.value for s in eligible), _ZERO)
    return SampledObservation(
        sample_id=sample_id,
        value=total,
        unit=eligible[0].unit,
        timestamp=window.end,
        window=window,
        is_empty=False,
        lineage=SamplingLineage(
            sampling_method=SamplingMethodKind.SUM,
            boundary_mode=boundary_mode,
            source_observation_ids=tuple(s.observation_id for s in eligible),
            sample_count=len(eligible),
            min_sample_count=min_sample_count,
            duplicate_policy=duplicate_policy,
            window=window,
            is_partial_window=is_partial_window,
        ),
    )
