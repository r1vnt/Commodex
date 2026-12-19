"""Last-observation-in-window sampling (Section 29.1 & 29.2).

A closing value constructed via ``sample_last`` from intraday samples is marked
``is_official_exchange_price=False`` unless an explicit ``official_definition_reference``
confirms it satisfies the official exchange closing-price definition.
"""

from __future__ import annotations

from collections.abc import Sequence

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
    "sample_last",
)


def sample_last(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    window: ObservationWindow,
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_LAST,
    min_sample_count: int = 1,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
    is_partial_window: bool = False,
    official_definition_reference: str | None = None,
) -> SampledObservation:
    """Select the chronologically last eligible observation inside ``window``."""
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
                sampling_method=SamplingMethodKind.LAST,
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

    chosen = eligible[-1]
    return SampledObservation(
        sample_id=sample_id,
        value=chosen.value,
        unit=chosen.unit,
        timestamp=chosen.timestamp,
        window=window,
        is_empty=False,
        lineage=SamplingLineage(
            sampling_method=SamplingMethodKind.LAST,
            boundary_mode=boundary_mode,
            source_observation_ids=(chosen.observation_id,),
            sample_count=len(eligible),
            min_sample_count=min_sample_count,
            duplicate_policy=duplicate_policy,
            window=window,
            is_partial_window=is_partial_window,
            official_definition_reference=official_definition_reference,
        ),
    )
