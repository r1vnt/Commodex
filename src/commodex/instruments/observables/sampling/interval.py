"""Interval-overlap sampling with explicit partial-interval handling (Section 29.1 & 29.2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from ....core.calendar.durations import elapsed_hours
from ..types import ObservationWindow
from .types import (
    EmptyWindowPolicy,
    IntervalBoundaryMode,
    PartialIntervalPolicy,
    SampledObservation,
    SampleInput,
    SamplingLineage,
    SamplingMethodKind,
)

__all__ = (
    "IntervalOverlapEntry",
    "sample_interval_overlap",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class IntervalOverlapEntry:
    """Single source observation overlapping a target sampling window with exact overlap fraction."""

    observation_id: str
    overlap_window: ObservationWindow
    overlap_fraction: Decimal
    is_partial: bool
    raw_value: Decimal
    effective_value: Decimal
    unit: str


def sample_interval_overlap(
    samples: Sequence[SampleInput],
    *,
    sample_id: str,
    target_window: ObservationWindow,
    partial_policy: PartialIntervalPolicy = PartialIntervalPolicy.INCLUDE_PRO_RATA,
    aggregate_additive: bool = True,
    empty_policy: EmptyWindowPolicy = EmptyWindowPolicy.RETURN_EMPTY,
) -> tuple[SampledObservation, tuple[IntervalOverlapEntry, ...]]:
    """Sample interval-valued observations overlapping ``target_window`` under explicit partial-interval rules.

    When ``aggregate_additive=True``, sums prorated/included additive quantities; when ``False``,
    computes overlap-duration-weighted average for rate/price interval observations.
    """
    if not isinstance(target_window, ObservationWindow):
        raise TypeError("target_window must be an ObservationWindow")

    entries: list[IntervalOverlapEntry] = []
    any_partial = False
    unit: str | None = None

    for s in samples:
        if not isinstance(s, SampleInput):
            raise TypeError("All inputs must be SampleInput instances")
        if s.interval is None:
            raise ValueError(f"Interval overlap sampling requires s.interval on {s.observation_id!r}")
        ov_start = max(target_window.start, s.interval.start)
        ov_end = min(target_window.end, s.interval.end)
        if ov_end <= ov_start:
            continue

        if unit is None:
            unit = s.unit
        elif s.unit != unit:
            raise ValueError(f"Unit mismatch in interval overlap sampling: {unit!r} vs {s.unit!r}")

        src_dur = elapsed_hours(s.interval.start, s.interval.end, as_decimal=True)
        ov_dur = elapsed_hours(ov_start, ov_end, as_decimal=True)
        frac = ov_dur / src_dur
        is_partial = frac < _ONE

        if is_partial:
            if partial_policy is PartialIntervalPolicy.RAISE:
                raise ValueError(
                    f"Observation {s.observation_id!r} partially overlaps target window (fraction={frac}) under policy=RAISE"
                )
            if partial_policy is PartialIntervalPolicy.EXCLUDE:
                continue
            any_partial = True

        if aggregate_additive:
            if not s.is_additive:
                raise ValueError(f"Cannot sum non-additive interval observation {s.observation_id!r}")
            eff = s.value * frac if (is_partial and partial_policy is PartialIntervalPolicy.INCLUDE_PRO_RATA) else s.value
        else:
            eff = s.value

        entries.append(
            IntervalOverlapEntry(
                observation_id=s.observation_id,
                overlap_window=ObservationWindow(start=ov_start, end=ov_end),
                overlap_fraction=frac,
                is_partial=is_partial,
                raw_value=s.value,
                effective_value=eff,
                unit=s.unit,
            )
        )

    lineage = SamplingLineage(
        sampling_method=SamplingMethodKind.INTERVAL_OVERLAP,
        boundary_mode=IntervalBoundaryMode.LEFT_CLOSED_RIGHT_OPEN,
        source_observation_ids=tuple(e.observation_id for e in entries),
        sample_count=len(entries),
        min_sample_count=1,
        window=target_window,
        is_partial_window=any_partial,
    )

    if not entries:
        if empty_policy is EmptyWindowPolicy.RAISE:
            raise ValueError("No interval observations overlapped target_window")
        return (
            SampledObservation(
                sample_id=sample_id,
                value=None,
                unit=None,
                window=target_window,
                is_empty=True,
                lineage=lineage,
            ),
            (),
        )

    if aggregate_additive:
        out_val = sum((e.effective_value for e in entries), _ZERO)
    else:
        total_ov_hours = sum(
            (elapsed_hours(e.overlap_window.start, e.overlap_window.end, as_decimal=True) for e in entries),
            _ZERO,
        )
        weighted = sum(
            (
                e.effective_value * elapsed_hours(e.overlap_window.start, e.overlap_window.end, as_decimal=True)
                for e in entries
            ),
            _ZERO,
        )
        out_val = weighted / total_ov_hours

    return (
        SampledObservation(
            sample_id=sample_id,
            value=out_val,
            unit=unit,
            timestamp=target_window.end,
            window=target_window,
            is_empty=False,
            lineage=lineage,
        ),
        tuple(entries),
    )
