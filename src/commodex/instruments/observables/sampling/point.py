"""Exact-point observation sampling (Section 29.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from .sampling_windows import apply_duplicate_policy
from .types import (
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    SampledObservation,
    SampleInput,
    SamplingLineage,
    SamplingMethodKind,
    _req_utc,
)

__all__ = (
    "sample_exact_point",
)


def sample_exact_point(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    target_timestamp: datetime,
    tolerance: timedelta | None = None,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.RAISE,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
    official_definition_reference: str | None = None,
) -> SampledObservation:
    """Select the observation matching ``target_timestamp`` (or closest within explicit ``tolerance``)."""
    target = _req_utc(target_timestamp, "target_timestamp")
    if tolerance is not None and tolerance < timedelta(0):
        raise ValueError("tolerance cannot be negative")

    if tolerance is None or tolerance == timedelta(0):
        matches = [s for s in samples if s.timestamp == target]
    else:
        matches = [s for s in samples if abs(s.timestamp - target) <= tolerance]

    resolved = apply_duplicate_policy(matches, duplicate_policy=duplicate_policy)
    if not resolved:
        if empty_policy is EmptyWindowPolicy.RAISE:
            raise ValueError(f"No observation matched exact point {target.isoformat()}")
        return SampledObservation(
            sample_id=sample_id,
            value=None,
            unit=None,
            timestamp=target,
            is_empty=True,
            lineage=SamplingLineage(
                sampling_method=SamplingMethodKind.EXACT_POINT,
                boundary_mode=IntervalBoundaryMode.CLOSED,
                source_observation_ids=(),
                sample_count=0,
                min_sample_count=1,
                duplicate_policy=duplicate_policy,
                official_definition_reference=official_definition_reference,
            ),
        )

    if len(resolved) > 1:
        if tolerance is None or tolerance == timedelta(0):
            raise ValueError(f"Multiple observations found at exact timestamp {target.isoformat()}")
        # Choose strictly closest within tolerance; raise if equidistant tie
        ranked = sorted(resolved, key=lambda s: abs(s.timestamp - target))
        if abs(ranked[0].timestamp - target) == abs(ranked[1].timestamp - target):
            raise ValueError(f"Ambiguous equidistant observations around {target.isoformat()}")
        chosen = ranked[0]
    else:
        chosen = resolved[0]

    return SampledObservation(
        sample_id=sample_id,
        value=chosen.value,
        unit=chosen.unit,
        timestamp=chosen.timestamp,
        is_empty=False,
        lineage=SamplingLineage(
            sampling_method=SamplingMethodKind.EXACT_POINT,
            boundary_mode=IntervalBoundaryMode.CLOSED,
            source_observation_ids=(chosen.observation_id,),
            sample_count=1,
            min_sample_count=1,
            duplicate_policy=duplicate_policy,
            official_definition_reference=official_definition_reference,
        ),
    )
