"""Multi-bucket resampling across explicit sampling windows (Section 29.1 & 29.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..types import ObservationWindow
from .bucket_assignment import assign_samples_to_buckets
from .first import sample_first
from .last import sample_last
from .maximum import sample_maximum
from .mean import sample_mean
from .minimum import sample_minimum
from .sum import sample_sum
from .types import (
    BucketLabelSide,
    DuplicateTimestampPolicy,
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    SampledObservation,
    SampleInput,
    SamplingMethodKind,
)
from .weighted import sample_weighted

__all__ = (
    "ResampledSeriesResult",
    "resample_samples",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResampledSeriesResult:
    """Output of resampling a sample stream across target windows with empty-bucket visibility."""

    method: SamplingMethodKind
    observations: tuple[SampledObservation, ...]
    unassigned_count: int
    empty_bucket_count: int


def resample_samples(
    samples: Sequence[SampleInput],
    *,
    buckets: Sequence[ObservationWindow],
    method: SamplingMethodKind | str,
    id_prefix: str = "SAMPLE",
    boundary_mode: IntervalBoundaryMode = IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
    label_side: BucketLabelSide = BucketLabelSide.LEFT,
    duplicate_policy: DuplicateTimestampPolicy = DuplicateTimestampPolicy.KEEP_ALL,
    min_sample_count: int = 1,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
) -> ResampledSeriesResult:
    """Resample ``samples`` across ``buckets`` using ``method``, preserving lineage and empty buckets."""
    meth = method if isinstance(method, SamplingMethodKind) else SamplingMethodKind(str(method))
    assigned = assign_samples_to_buckets(
        samples,
        buckets,
        boundary_mode=boundary_mode,
        label_side=label_side,
    )

    out: list[SampledObservation] = []
    for bucket in assigned.buckets:
        sid = f"{id_prefix}-{bucket.bucket_index}"
        if meth is SamplingMethodKind.FIRST:
            obs = sample_first(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.LAST:
            obs = sample_last(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.MINIMUM:
            obs = sample_minimum(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.MAXIMUM:
            obs = sample_maximum(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.MEAN:
            obs = sample_mean(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.SUM:
            obs = sample_sum(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        elif meth is SamplingMethodKind.WEIGHTED:
            obs = sample_weighted(
                bucket.samples,
                sample_id=sid,
                window=bucket.window,
                boundary_mode=boundary_mode,
                duplicate_policy=duplicate_policy,
                min_sample_count=min_sample_count,
                empty_policy=empty_policy,
            )
        else:
            raise ValueError(f"Method {meth.value!r} is not supported by resample_samples; use its dedicated sampler")
        out.append(obs)

    return ResampledSeriesResult(
        method=meth,
        observations=tuple(out),
        unassigned_count=len(assigned.unassigned_samples),
        empty_bucket_count=sum(1 for o in out if o.is_empty),
    )
