"""Temporal set algebra is separate from additive contractual obligation composition."""

import itertools
from dataclasses import dataclass, replace
from datetime import timedelta

from ..lifecycle.types import content_hash, instant
from ..types import IntervalSet, TimeInterval
from .enums import PeriodType
from .exceptions import *
from .types import PricingPeriod


def compatible(*periods):
    if any(not isinstance(p, PricingPeriod) for p in periods):
        raise TypeError("Expected resolved PricingPeriod records.")
    if periods and any(
        (p.purpose, p.commodity_id, p.product_id, p.benchmark_id)
        != (
            periods[0].purpose,
            periods[0].commodity_id,
            periods[0].product_id,
            periods[0].benchmark_id,
        )
        for p in periods[1:]
    ):
        raise IncompatiblePeriodError(
            "Temporal operations require compatible purposes and economic identities."
        )
    if periods and any(p.as_of != periods[0].as_of for p in periods[1:]):
        raise HistoricalPeriodCoverageError(
            "Combine periods resolved at the same information cutoff."
        )


def derive_period(parent, start, end, eligible, *, operation="clip", period_type=None):
    start, end = instant(start), instant(end)
    identity = content_hash((parent.period_id, operation, start, end, eligible))
    return replace(
        parent,
        period_id=f"{parent.profile_id}:{operation}:{identity[:24]}",
        tenor=TimeInterval(start, end),
        start=start,
        end=end,
        eligible_intervals=eligible,
        period_type=period_type or parent.period_type,
        is_partial=parent.is_partial
        or start != parent.start
        or end != parent.end
        or eligible != parent.eligible_intervals,
        trace=parent.trace + ((operation, parent.tenor, start, end),),
    )


def intersect_periods(first, second, *, nominal=False):
    compatible(first, second)
    start = max(first.start, second.start)
    end = max(start, min(first.end, second.end))
    # Empty nominal intersections retain an empty point, rather than inventing a period.
    selected = (
        IntervalSet((TimeInterval(start, end),))
        if nominal
        else first.eligible_intervals.intersection(second.eligible_intervals)
    )
    return derive_period(
        first,
        start,
        end,
        selected,
        operation="nominal_intersection" if nominal else "intersection",
    )


def union_periods(*periods):
    if not periods:
        raise InvalidPricingPeriodError("A union needs at least one period.")
    compatible(*periods)
    selected = IntervalSet(i for p in periods for i in p.eligible_intervals)
    result = derive_period(
        periods[0],
        min(p.start for p in periods),
        max(p.end for p in periods),
        selected,
        operation="union",
        period_type=PeriodType.COMPOSITE,
    )
    return replace(
        result,
        is_projected=any(p.is_projected for p in periods),
        provenance=tuple(source for p in periods for source in p.provenance),
        calendar_versions=tuple(
            sorted({v for p in periods for v in p.calendar_versions})
        ),
    )


def subtract_periods(first, second):
    compatible(first, second)
    return derive_period(
        first,
        first.start,
        first.end,
        first.eligible_intervals.difference(second.eligible_intervals),
        operation="difference",
    )


def symmetric_difference_periods(first, second):
    compatible(first, second)
    return derive_period(
        first,
        min(first.start, second.start),
        max(first.end, second.end),
        first.eligible_intervals.symmetric_difference(second.eligible_intervals),
        operation="symmetric_difference",
        period_type=PeriodType.COMPOSITE,
    )


def clip_period(period, start, end):
    start = max(period.start, instant(start))
    end = min(period.end, instant(end))
    end = max(start, end)
    return derive_period(
        period,
        start,
        end,
        period.eligible_intervals.intersection(TimeInterval(start, end)),
    )


def truncate_period(period, end):
    return clip_period(period, period.start, end)


def get_period_duration(period):
    return period.eligible_intervals.total_duration()


def get_period_overlap(first, second):
    return get_period_duration(intersect_periods(first, second))


def period_contains(first, second):
    compatible(first, second)
    return second.eligible_intervals.difference(first.eligible_intervals).is_empty()


def period_overlaps(first, second):
    return not intersect_periods(first, second).eligible_intervals.is_empty()


def period_is_contiguous(period):
    return len(period.eligible_intervals) <= 1


def period_is_disjoint(first, second):
    return not period_overlaps(first, second)


def compare_periods(first, second):
    compatible(first, second)
    return {
        "nominal_equal": (first.start, first.end) == (second.start, second.end),
        "eligible_equal": first.eligible_intervals == second.eligible_intervals,
        "overlap": get_period_overlap(first, second),
        "first_only": subtract_periods(first, second).eligible_intervals,
        "second_only": subtract_periods(second, first).eligible_intervals,
    }


def complement_period(period):
    return derive_period(
        period,
        period.start,
        period.end,
        IntervalSet((TimeInterval(period.start, period.end),)).difference(
            period.eligible_intervals
        ),
        operation="complement",
    )


def get_period_gaps(period):
    return complement_period(period).eligible_intervals


def shift_period(period, delta, *, preserve_profile=False):
    if not isinstance(delta, timedelta):
        raise TypeError(
            "Elapsed shifts require timedelta; calendar shifts resolve a new tenor."
        )
    if preserve_profile:
        raise IncompatiblePeriodError(
            "Profile-preserving calendar shifts must resolve the shifted tenor afresh."
        )
    return derive_period(
        period,
        period.start + delta,
        period.end + delta,
        IntervalSet(
            TimeInterval(i.start + delta, i.end + delta)
            for i in period.eligible_intervals
        ),
        operation="elapsed_shift",
    )


def extend_period(period, other):
    return union_periods(period, other)


def split_period(period, boundaries):
    cuts = sorted({period.start, period.end, *(instant(p) for p in boundaries)})
    if cuts[0] < period.start or cuts[-1] > period.end:
        raise InvalidPartitionError("Split boundaries lie outside the nominal period.")
    return tuple(
        derive_period(
            period,
            a,
            b,
            period.eligible_intervals.intersection(TimeInterval(a, b)),
            operation="split",
        )
        for a, b in itertools.pairwise(cuts)
    )


def split_period_as_of(period, reference):
    point = min(period.end, max(period.start, instant(reference)))
    return clip_period(period, period.start, point), clip_period(
        period, point, period.end
    )


def get_elapsed_period(period, reference):
    return split_period_as_of(period, reference)[0]


def get_remaining_period(period, reference):
    return split_period_as_of(period, reference)[1]


normalise_periods = union_periods
merge_periods = union_periods


@dataclass(frozen=True, slots=True)
class PeriodComposition:
    obligations: tuple[PricingPeriod, ...]
    temporal_union: PricingPeriod

    def __post_init__(self):
        object.__setattr__(self, "obligations", tuple(self.obligations))


def compose_period(periods):
    """Preserve multiplicity: two overlapping obligations remain two obligations."""
    periods = tuple(periods)
    return PeriodComposition(periods, union_periods(*periods))


compose_strip = compose_period
