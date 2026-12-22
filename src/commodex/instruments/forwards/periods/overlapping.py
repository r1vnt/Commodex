"""Measure coverage independently from contractual quantities."""

from ....core.calendar.periods.arithmetic import compatible
from ....core.calendar.types import IntervalSet
from ..exceptions import ForwardValidationError


def strip_coverage(parent, periods):
    """Return uncovered and multiply committed eligible intervals."""
    periods = tuple(periods)
    compatible(parent, *periods)
    seen = IntervalSet()
    overlap = IntervalSet()
    previous = parent.start
    for period in periods:
        eligible = period.eligible_intervals
        if (period.start < previous or period.end > parent.end
                or not eligible.difference(parent.eligible_intervals).is_empty()):
            raise ForwardValidationError("Unordered or out-of-parent child period")
        previous = period.start
        overlap = overlap.union(seen.intersection(eligible))
        seen = seen.union(eligible)
    return parent.eligible_intervals.difference(seen), overlap
