"""Universal half-open temporal interval set-arithmetic, partitioning, resampling, and alignment.

All set-algebraic operations (``union``, ``intersection``, ``difference``,
``symmetric_difference``, ``complement``, ``merge_intervals``, ``normalise_intervals``,
and ``find_gaps``) operate over canonical half-open intervals ``[start, end)`` and return
normalised :class:`IntervalSet` instances so disjoint unions never fabricate artificial
bridging spans across gaps.

Date ranges use whole calendar days; timestamp ranges use aware UTC instants.
Clock shifts and fixed-duration grids measure elapsed time, while ``local_day``
grids follow civil day boundaries, including DST and skipped dates. Splitting
and resampling return tuples to preserve bucket boundaries; normalising those
pieces deliberately coalesces adjacent intervals again. Complements require an
explicit bounded domain.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import islice, pairwise
from typing import Any
from zoneinfo import ZoneInfo

from commodex.core.calendar.constants import (
    MICROSECONDS_PER_SECOND,
    ONE_MICROSECOND,
    UTC_TZ,
)
from commodex.core.calendar.enums import AmbiguousTimePolicy, NonexistentTimePolicy
from commodex.core.calendar.exceptions import (
    IncompatibleIntervalError,
    InvalidDateRangeError,
    InvalidDurationError,
    InvalidIntervalError,
    InvalidOffsetError,
)
from commodex.core.calendar.timezones import (
    from_utc,
    get_timezone,
    local_day_bounds,
    localise,
)
from commodex.core.calendar.types import (
    CalendarDayOffset,
    DateRange,
    IntervalSet,
    TimeInterval,
    UTCTimestamp,
    YearMonth,
    YearQuarter,
)

IntervalLike = DateRange | TimeInterval | IntervalSet


# ---------------------------------------------------------------------------
# Internal Homogeneity & Coercion Helpers
# ---------------------------------------------------------------------------


def _element_kind_of(obj: Any) -> type[DateRange | TimeInterval] | None:
    if isinstance(obj, DateRange):
        return DateRange
    if isinstance(obj, TimeInterval):
        return TimeInterval
    if isinstance(obj, IntervalSet):
        return type(obj.intervals[0]) if obj.intervals else None
    raise IncompatibleIntervalError(
        f"Expected DateRange, TimeInterval, or IntervalSet, got {type(obj).__name__}."
    )


def _ensure_compatible_kinds(
    *operands: IntervalLike,
) -> type[DateRange | TimeInterval] | None:
    resolved: type[DateRange | TimeInterval] | None = None
    for op in operands:
        kind = _element_kind_of(op)
        if kind is not None:
            if resolved is None:
                resolved = kind
            elif kind is not resolved:
                raise IncompatibleIntervalError(
                    f"Cannot combine incompatible interval kinds {resolved.__name__} and {kind.__name__}."
                )
    return resolved


def _as_interval_set(operand: IntervalLike) -> IntervalSet:
    if isinstance(operand, IntervalSet):
        return operand
    if isinstance(operand, (DateRange, TimeInterval)):
        return IntervalSet((operand,))
    raise IncompatibleIntervalError(
        f"Expected DateRange, TimeInterval, or IntervalSet, got {type(operand).__name__}."
    )


def _as_non_negative_days(amount: int | CalendarDayOffset, label: str) -> int:
    days = amount.days if isinstance(amount, CalendarDayOffset) else amount
    if isinstance(days, bool) or not isinstance(days, int):
        raise InvalidOffsetError(
            f"{label} for DateRange must be an int or CalendarDayOffset, got {type(amount).__name__}."
        )
    if days < 0:
        raise InvalidDurationError(
            f"{label} cannot be negative ({days}); use shift_interval or the inverse operation."
        )
    return days


def _as_non_negative_timedelta(amount: timedelta, label: str) -> timedelta:
    if not isinstance(amount, timedelta):
        raise InvalidDurationError(
            f"{label} for TimeInterval must be a timedelta, got {type(amount).__name__}."
        )
    if amount < timedelta(0):
        raise InvalidDurationError(
            f"{label} cannot be negative ({amount}); use shift_interval or the inverse operation."
        )
    return amount


# ---------------------------------------------------------------------------
# 1. Core Boolean Set Algebra & Predicate Operations
# ---------------------------------------------------------------------------


def normalise_intervals(
    intervals: Iterable[DateRange | TimeInterval] | IntervalSet,
) -> IntervalSet:
    """Sort, drop empty intervals, and coalesce overlapping or adjacent intervals."""
    if isinstance(intervals, IntervalSet):
        return intervals
    if isinstance(intervals, (str, bytes)) or not isinstance(intervals, Iterable):
        raise IncompatibleIntervalError(
            "normalise_intervals() requires an iterable of DateRange or TimeInterval."
        )
    return IntervalSet(intervals)


def merge_intervals(
    intervals: Iterable[DateRange | TimeInterval] | IntervalSet,
    *,
    bridge_gaps_up_to: int | CalendarDayOffset | timedelta | None = None,
) -> IntervalSet:
    """Coalesce overlapping/adjacent intervals, optionally bridging gaps up to ``bridge_gaps_up_to``."""
    norm = normalise_intervals(intervals)
    if bridge_gaps_up_to is None:
        return norm
    if norm.is_empty():
        if isinstance(bridge_gaps_up_to, timedelta):
            _as_non_negative_timedelta(bridge_gaps_up_to, "bridge_gaps_up_to")
        else:
            _as_non_negative_days(bridge_gaps_up_to, "bridge_gaps_up_to")
        return norm

    first = norm.intervals[0]
    if isinstance(first, DateRange):
        max_gap_days = _as_non_negative_days(bridge_gaps_up_to, "bridge_gaps_up_to")  # type: ignore[arg-type]
        merged_dr: list[DateRange] = [first]
        for curr in norm.intervals[1:]:
            assert isinstance(curr, DateRange)
            prev = merged_dr[-1]
            if (curr.start - prev.end).days <= max_gap_days:
                merged_dr[-1] = DateRange(prev.start, max(prev.end, curr.end))
            else:
                merged_dr.append(curr)
        return IntervalSet(merged_dr)

    max_gap_td = _as_non_negative_timedelta(bridge_gaps_up_to, "bridge_gaps_up_to")  # type: ignore[arg-type]
    merged_ti: list[TimeInterval] = [first]
    for curr in norm.intervals[1:]:
        assert isinstance(curr, TimeInterval)
        prev = merged_ti[-1]
        if (curr.start - prev.end) <= max_gap_td:
            merged_ti[-1] = TimeInterval(prev.start, max(prev.end, curr.end))
        else:
            merged_ti.append(curr)
    return IntervalSet(merged_ti)


def contains(container: IntervalLike, target: Any) -> bool:
    """Return ``True`` if ``container`` contains point, interval, or ``IntervalSet`` ``target``."""
    if isinstance(target, (DateRange, TimeInterval, IntervalSet)):
        _ensure_compatible_kinds(container, target)
        target_set = _as_interval_set(target)
        if target_set.is_empty():
            return True
        container_set = _as_interval_set(container)
        return (
            container_set.is_empty() is False
            and target_set.difference(container_set).is_empty()
        )

    if isinstance(container, (DateRange, TimeInterval, IntervalSet)):
        try:
            return container.contains(target)
        except TypeError as exc:
            raise IncompatibleIntervalError(str(exc), cause=exc) from exc
    raise IncompatibleIntervalError(
        f"Unsupported container type {type(container).__name__}."
    )


def overlaps(left: IntervalLike, right: IntervalLike) -> bool:
    """Return ``True`` if ``left`` and ``right`` share a non-empty half-open intersection."""
    _ensure_compatible_kinds(left, right)
    return _as_interval_set(left).overlaps(_as_interval_set(right))


def is_adjacent(
    left: DateRange | TimeInterval | IntervalSet,
    right: DateRange | TimeInterval | IntervalSet,
) -> bool:
    """Return ``True`` if ``left`` and ``right`` are disjoint and share at least one touching boundary."""
    _ensure_compatible_kinds(left, right)
    if isinstance(left, DateRange) and isinstance(right, DateRange):
        return left.is_adjacent(right)
    if isinstance(left, TimeInterval) and isinstance(right, TimeInterval):
        return left.is_adjacent(right)
    ls = _as_interval_set(left)
    rs = _as_interval_set(right)
    if ls.is_empty() or rs.is_empty() or ls.overlaps(rs):
        return False
    return any(a.is_adjacent(b) for a in ls.intervals for b in rs.intervals)  # type: ignore[arg-type]


def union(
    first: IntervalLike, second: IntervalLike, *rest: IntervalLike
) -> IntervalSet:
    """Compute the normalized set union across two or more intervals or ``IntervalSet``s."""
    operands = (first, second, *rest)
    _ensure_compatible_kinds(*operands)
    acc: list[DateRange | TimeInterval] = []
    for op in operands:
        acc.extend(_as_interval_set(op).intervals)
    return IntervalSet(acc)


def intersection(
    first: IntervalLike, second: IntervalLike, *rest: IntervalLike
) -> IntervalSet:
    """Compute the normalized set intersection across two or more intervals or ``IntervalSet``s."""
    operands = (first, second, *rest)
    _ensure_compatible_kinds(*operands)
    current = _as_interval_set(first)
    for op in (second, *rest):
        if current.is_empty():
            return current
        current = current.intersection(_as_interval_set(op))
    return current


def difference(left: IntervalLike, right: IntervalLike) -> IntervalSet:
    """Compute the normalized half-open set difference ``left \\ right``."""
    _ensure_compatible_kinds(left, right)
    return _as_interval_set(left).difference(_as_interval_set(right))


def symmetric_difference(left: IntervalLike, right: IntervalLike) -> IntervalSet:
    """Compute the normalized Boolean symmetric difference ``(left \\ right) U (right \\ left)``."""
    _ensure_compatible_kinds(left, right)
    ls = _as_interval_set(left)
    rs = _as_interval_set(right)
    return ls.symmetric_difference(rs)


def complement(target: IntervalLike, domain: IntervalLike) -> IntervalSet:
    """Compute the relative complement ``domain \\ target`` within bounded universe ``domain``."""
    _ensure_compatible_kinds(target, domain)
    return difference(domain, target)


def find_gaps(
    intervals: Iterable[DateRange | TimeInterval] | IntervalSet,
    *,
    domain: IntervalLike | None = None,
) -> IntervalSet:
    """Return uncovered gaps between ``intervals`` (within ``domain`` or within their outer span)."""
    norm = normalise_intervals(intervals)
    if domain is not None:
        return complement(norm, domain)
    hull = norm.span()
    if hull is None or len(norm) <= 1:
        return IntervalSet()
    return complement(norm, hull)


# ---------------------------------------------------------------------------
# 2. Splitting, Clipping, Partitioning, Coverage, Shifting, Expansion & Contraction
# ---------------------------------------------------------------------------


def split_interval(
    target: IntervalLike,
    cut_points: Any,
) -> tuple[DateRange, ...] | tuple[TimeInterval, ...]:
    """Split ``target`` at interior scalar cut points or interval boundaries without overlaps."""
    if isinstance(cut_points, (DateRange, TimeInterval)):
        raw_cuts: list[Any] = [cut_points.start, cut_points.end]
    elif isinstance(cut_points, IntervalSet):
        raw_cuts = [pt for iv in cut_points.intervals for pt in (iv.start, iv.end)]
    elif isinstance(cut_points, (date, datetime, UTCTimestamp)):
        raw_cuts = [cut_points]
    elif isinstance(cut_points, Iterable) and not isinstance(cut_points, (str, bytes)):
        raw_cuts = []
        for item in cut_points:
            if isinstance(item, IntervalSet):
                raw_cuts.extend(
                    pt for iv in item.intervals for pt in (iv.start, iv.end)
                )
            elif isinstance(item, (DateRange, TimeInterval)):
                raw_cuts.extend((item.start, item.end))
            else:
                raw_cuts.append(item)
    else:
        raise IncompatibleIntervalError(
            "Unsupported cut_points argument for split_interval()."
        )

    if isinstance(target, (DateRange, TimeInterval)):
        return target.split(raw_cuts)

    target_set = _as_interval_set(target)
    pieces: list[Any] = []
    for seg in target_set.intervals:
        pieces.extend(seg.split(raw_cuts))
    return tuple(pieces)


def clip_interval(
    target: IntervalLike,
    bounds: DateRange | TimeInterval | IntervalSet,
) -> DateRange | TimeInterval | IntervalSet:
    """Restrict ``target`` to lie inside ``bounds``."""
    _ensure_compatible_kinds(target, bounds)
    if isinstance(target, DateRange) and isinstance(bounds, DateRange):
        if target.overlaps(bounds):
            return target.intersection(bounds)
        anchor = bounds.start if target.end <= bounds.start else bounds.end
        return DateRange(anchor, anchor)
    if isinstance(target, TimeInterval) and isinstance(bounds, TimeInterval):
        if target.overlaps(bounds):
            return target.intersection(bounds)
        anchor_t = bounds.start if target.end <= bounds.start else bounds.end
        return TimeInterval(anchor_t, anchor_t)
    return intersection(target, bounds)


def partition(
    domain: DateRange | TimeInterval,
    step_or_cuts: int | CalendarDayOffset | timedelta | Iterable[Any],
    *,
    exact_multiple: bool = False,
) -> tuple[DateRange, ...] | tuple[TimeInterval, ...]:
    """Partition ``domain`` into exhaustive, pairwise-disjoint, adjacent half-open sub-intervals."""
    if not isinstance(domain, (DateRange, TimeInterval)):
        raise IncompatibleIntervalError(
            "partition() requires a DateRange or TimeInterval domain."
        )

    if isinstance(domain, DateRange) and (
        (isinstance(step_or_cuts, int) and not isinstance(step_or_cuts, bool))
        or isinstance(step_or_cuts, CalendarDayOffset)
    ):
        step_days = (
            step_or_cuts.days
            if isinstance(step_or_cuts, CalendarDayOffset)
            else step_or_cuts
        )
        if step_days <= 0:
            raise InvalidDurationError(
                f"DateRange partition step must be > 0 days, got {step_days}."
            )
        total_days = domain.calendar_days()
        if exact_multiple and (total_days % step_days != 0):
            raise InvalidDurationError(
                f"DateRange of {total_days} days is not an exact multiple of step={step_days} days."
            )
        out_dr: list[DateRange] = []
        cur = domain.start
        delta = timedelta(days=min(step_days, total_days))
        while cur < domain.end:
            nxt = cur + min(delta, domain.end - cur)
            out_dr.append(DateRange(cur, nxt))
            cur = nxt
        return tuple(out_dr)

    if isinstance(domain, TimeInterval) and isinstance(step_or_cuts, timedelta):
        if step_or_cuts <= timedelta(0):
            raise InvalidDurationError(
                f"TimeInterval partition step must be > 0, got {step_or_cuts}."
            )
        total_us = _timedelta_microseconds(domain.duration)
        step_us = _timedelta_microseconds(step_or_cuts)
        if exact_multiple and (total_us % step_us != 0):
            raise InvalidDurationError(
                f"TimeInterval of {domain.duration} is not an exact multiple of step={step_or_cuts}."
            )
        out_ti: list[TimeInterval] = []
        cur_t = domain.start
        while cur_t < domain.end:
            nxt_t = cur_t + min(step_or_cuts, domain.end - cur_t)
            out_ti.append(TimeInterval(cur_t, nxt_t))
            cur_t = nxt_t
        return tuple(out_ti)

    return split_interval(domain, step_or_cuts)


def _timedelta_microseconds(delta: timedelta) -> int:
    """Integer arithmetic retains datetime's microsecond precision over its full range."""
    return (
        delta.days * 86_400 + delta.seconds
    ) * MICROSECONDS_PER_SECOND + delta.microseconds


def _elapsed_microseconds(iv_set: IntervalSet) -> int:
    total = 0
    for seg in iv_set.intervals:
        assert isinstance(seg, TimeInterval)
        delta = seg.duration
        total += _timedelta_microseconds(delta)
    return total


def coverage_fraction(
    covered: IntervalLike,
    reference: IntervalLike,
    *,
    business_calendar: Any = None,
) -> Decimal:
    """Compute the exact fraction of ``reference`` covered by ``covered`` in ``[0, 1]``."""
    kind = _ensure_compatible_kinds(covered, reference)
    if business_calendar is not None and kind is not DateRange:
        raise IncompatibleIntervalError(
            "Business-day coverage requires DateRange intervals."
        )
    ref_set = _as_interval_set(reference)
    if ref_set.is_empty():
        raise InvalidDurationError(
            "coverage_fraction() reference interval cannot be empty."
        )

    overlap_set = intersection(covered, ref_set)
    if kind is DateRange:
        if business_calendar is not None:
            ref_measure = sum(
                len(seg.business_days(business_calendar)) for seg in ref_set.intervals
            )  # type: ignore[union-attr]
            if ref_measure == 0:
                raise InvalidDurationError(
                    "Reference interval contains zero business days."
                )
            cov_measure = sum(
                len(seg.business_days(business_calendar))
                for seg in overlap_set.intervals
            )  # type: ignore[union-attr]
        else:
            ref_measure = ref_set.calendar_days()
            cov_measure = (
                overlap_set.calendar_days() if not overlap_set.is_empty() else 0
            )
        return Decimal(cov_measure) / Decimal(ref_measure)

    ref_us = _elapsed_microseconds(ref_set)
    cov_us = _elapsed_microseconds(overlap_set)
    return Decimal(cov_us) / Decimal(ref_us)


def shift_interval(
    target: IntervalLike,
    delta: int | CalendarDayOffset | timedelta,
) -> DateRange | TimeInterval | IntervalSet:
    """Shift ``target`` uniformly by ``delta`` days (for ``DateRange``) or ``timedelta`` (for ``TimeInterval``)."""
    if isinstance(target, DateRange):
        if isinstance(delta, timedelta):
            raise InvalidOffsetError(
                "Pass int days or CalendarDayOffset to shift a DateRange, not timedelta."
            )
        return target.shift(delta)
    if isinstance(target, TimeInterval):
        if not isinstance(delta, timedelta):
            raise InvalidDurationError(
                "Pass a datetime.timedelta to shift a TimeInterval."
            )
        return target.shift(delta)
    if isinstance(target, IntervalSet):
        if target.is_empty():
            return target
        return IntervalSet(shift_interval(seg, delta) for seg in target.intervals)  # type: ignore[misc]
    raise IncompatibleIntervalError(
        f"Unsupported target {type(target).__name__} for shift_interval()."
    )


def expand_interval(
    target: IntervalLike,
    before: int | CalendarDayOffset | timedelta,
    after: int | CalendarDayOffset | timedelta | None = None,
) -> DateRange | TimeInterval | IntervalSet:
    """Expand interval boundaries outward ``[start - before, end + after)``."""
    rhs = before if after is None else after
    if isinstance(target, DateRange):
        b_days = _as_non_negative_days(before, "before")  # type: ignore[arg-type]
        a_days = _as_non_negative_days(rhs, "after")  # type: ignore[arg-type]
        if target.is_empty():
            return target
        return DateRange(
            target.start - timedelta(days=b_days), target.end + timedelta(days=a_days)
        )

    if isinstance(target, TimeInterval):
        b_td = _as_non_negative_timedelta(before, "before")  # type: ignore[arg-type]
        a_td = _as_non_negative_timedelta(rhs, "after")  # type: ignore[arg-type]
        if target.is_empty():
            return target
        return TimeInterval(target.start - b_td, target.end + a_td)

    if isinstance(target, IntervalSet):
        if target.is_empty():
            return target
        return IntervalSet(
            expand_interval(seg, before, rhs) for seg in target.intervals
        )  # type: ignore[misc]

    raise IncompatibleIntervalError(
        f"Unsupported target {type(target).__name__} for expand_interval()."
    )


def contract_interval(
    target: IntervalLike,
    before: int | CalendarDayOffset | timedelta,
    after: int | CalendarDayOffset | timedelta | None = None,
    *,
    empty_if_inverted: bool = True,
) -> DateRange | TimeInterval | IntervalSet:
    """Contract interval boundaries inward ``[start + before, end - after)``."""
    rhs = before if after is None else after
    if isinstance(target, DateRange):
        b_days = _as_non_negative_days(before, "before")  # type: ignore[arg-type]
        a_days = _as_non_negative_days(rhs, "after")  # type: ignore[arg-type]
        if target.is_empty():
            return target
        if b_days + a_days > target.calendar_days():
            if not empty_if_inverted:
                raise InvalidDateRangeError(
                    f"Contraction exceeds DateRange [{target.start}, {target.end})."
                )
            return DateRange(target.start, target.start)
        new_start = target.start + timedelta(days=b_days)
        new_end = target.end - timedelta(days=a_days)
        return DateRange(new_start, new_end)

    if isinstance(target, TimeInterval):
        b_td = _as_non_negative_timedelta(before, "before")  # type: ignore[arg-type]
        a_td = _as_non_negative_timedelta(rhs, "after")  # type: ignore[arg-type]
        if target.is_empty():
            return target
        if b_td > target.duration or a_td > target.duration - b_td:
            if not empty_if_inverted:
                raise InvalidIntervalError(
                    f"Contraction inverted TimeInterval [{target.start.isoformat()}, {target.end.isoformat()})."
                )
            return TimeInterval(target.start, target.start)
        new_s = target.start + b_td
        new_e = target.end - a_td
        return TimeInterval(new_s, new_e)

    if isinstance(target, IntervalSet):
        if target.is_empty():
            return target
        pieces = [
            contract_interval(seg, before, rhs, empty_if_inverted=empty_if_inverted)
            for seg in target.intervals
        ]
        return IntervalSet(pieces)  # type: ignore[arg-type]

    raise IncompatibleIntervalError(
        f"Unsupported target {type(target).__name__} for contract_interval()."
    )


# ---------------------------------------------------------------------------
# 3. Calendar & Clock Boundary Alignment and Grid Resampling
# ---------------------------------------------------------------------------


def _floor_date(d: date, freq: str, *, week_start: int = 0) -> date:
    if freq == "day":
        return d
    if freq == "week":
        delta = (d.weekday() - week_start) % 7
        return d - timedelta(days=delta)
    if freq == "month":
        return date(d.year, d.month, 1)
    if freq == "quarter":
        q_month = ((d.month - 1) // 3) * 3 + 1
        return date(d.year, q_month, 1)
    if freq == "year":
        return date(d.year, 1, 1)
    raise InvalidDateRangeError(
        f"Unsupported DateRange alignment frequency {freq!r}; expected day, week, month, quarter, or year."
    )


def _step_date_grid(d: date, freq: str) -> date:
    if freq == "day":
        return d + timedelta(days=1)
    if freq == "week":
        return d + timedelta(days=7)
    if freq == "month":
        return YearMonth(d.year, d.month).shift_months(1).start_date
    if freq == "quarter":
        return (
            YearQuarter(d.year, (d.month - 1) // 3 + 1)
            .shift_quarters(1)
            .months[0]
            .start_date
        )
    if freq == "year":
        return date(d.year + 1, 1, 1)
    raise InvalidDateRangeError(f"Unsupported DateRange grid frequency {freq!r}.")


def _ceil_date(d: date, freq: str, *, week_start: int = 0) -> date:
    floored = _floor_date(d, freq, week_start=week_start)
    return d if floored == d else _step_date_grid(floored, freq)


_NAMED_TIMEDELTA_FREQS = {
    "minute": timedelta(minutes=1),
    "quarter_hour": timedelta(minutes=15),
    "half_hour": timedelta(minutes=30),
    "hour": timedelta(hours=1),
}


def _local_day_boundary(d: date, zone: ZoneInfo, day_start: time) -> UTCTimestamp:
    """Resolve a civil boundary; wholly skipped dates share the next real boundary."""
    boundary = localise(
        datetime.combine(d, day_start),
        zone,
        ambiguous=AmbiguousTimePolicy.EARLIER,
        nonexistent=NonexistentTimePolicy.SHIFT_FORWARD,
    )
    actual_date = from_utc(boundary, zone).naive.date()
    if (
        actual_date != d
        and local_day_bounds(d, zone, reject_skipped_day=False).is_empty()
    ):
        boundary = localise(
            datetime.combine(actual_date, day_start),
            zone,
            ambiguous=AmbiguousTimePolicy.EARLIER,
            nonexistent=NonexistentTimePolicy.SHIFT_FORWARD,
        )
    return boundary


def _floor_utc_timestamp(
    ts: UTCTimestamp,
    freq: str | timedelta,
    *,
    tz: str | ZoneInfo,
    day_start: time,
) -> UTCTimestamp:
    zone = get_timezone(tz)
    if isinstance(freq, str) and freq.lower() == "local_day":
        loc = from_utc(ts, zone).naive
        cand_date = (
            loc.date() if loc.time() >= day_start else (loc.date() - timedelta(days=1))
        )
        cand = _local_day_boundary(cand_date, zone, day_start)
        if cand > ts:
            cand = _local_day_boundary(cand_date - timedelta(days=1), zone, day_start)
        return cand

    step = _NAMED_TIMEDELTA_FREQS.get(freq.lower()) if isinstance(freq, str) else freq
    if not isinstance(step, timedelta) or step <= timedelta(0):
        raise InvalidDurationError(
            f"Unsupported TimeInterval frequency {freq!r}; expected positive timedelta or minute/quarter_hour/half_hour/hour/local_day."
        )
    epoch = datetime(1970, 1, 1, tzinfo=UTC_TZ)
    elapsed_us = _timedelta_microseconds(ts.value - epoch)
    step_us = _timedelta_microseconds(step)
    floored_us = (elapsed_us // step_us) * step_us
    return UTCTimestamp(epoch + timedelta(microseconds=floored_us))


def _ceil_utc_timestamp(
    ts: UTCTimestamp,
    freq: str | timedelta,
    *,
    tz: str | ZoneInfo,
    day_start: time,
) -> UTCTimestamp:
    floored = _floor_utc_timestamp(ts, freq, tz=tz, day_start=day_start)
    if floored == ts:
        return ts
    if isinstance(freq, str) and freq.lower() == "local_day":
        zone = get_timezone(tz)
        loc_d = from_utc(floored, zone).naive.date()
        return _local_day_boundary(loc_d + timedelta(days=1), zone, day_start)
    step = _NAMED_TIMEDELTA_FREQS[freq.lower()] if isinstance(freq, str) else freq
    return floored + step


def align_intervals(
    target: DateRange | TimeInterval,
    freq: str | timedelta,
    *,
    direction: str = "enclose",
    tz: str | ZoneInfo = "UTC",
    day_start: time = time(0, 0),
    week_start: int = 0,
) -> DateRange | TimeInterval:
    """Snap a ``DateRange`` or ``TimeInterval`` to canonical calendar or clock boundaries.

    ``direction`` supports ``'enclose'`` (floor start, ceil end), ``'interior'``
    (ceil start, floor end), ``'floor'``, and ``'ceil'``.
    """
    mode = direction.strip().lower()
    if mode not in {"enclose", "interior", "floor", "ceil"}:
        raise InvalidIntervalError(
            f"Unsupported align direction {direction!r}; expected enclose, interior, floor, or ceil."
        )
    if (
        isinstance(week_start, bool)
        or not isinstance(week_start, int)
        or not 0 <= week_start <= 6
    ):
        raise InvalidOffsetError(
            "week_start must be an integer in 0..6 (Monday..Sunday)."
        )
    if type(day_start) is not time or day_start.tzinfo is not None:
        raise InvalidOffsetError("day_start must be a timezone-naive datetime.time.")
    if isinstance(freq, str):
        freq = freq.strip().lower()

    if isinstance(target, DateRange):
        if not isinstance(freq, str):
            raise InvalidDateRangeError(
                "DateRange alignment freq must be 'day', 'week', 'month', 'quarter', or 'year'."
            )
        f_key = freq.strip().lower()
        if target.is_empty():
            _floor_date(target.start, f_key, week_start=week_start)
            return target
        if mode == "enclose":
            s_d = _floor_date(target.start, f_key, week_start=week_start)
            e_d = _ceil_date(target.end, f_key, week_start=week_start)
        elif mode == "interior":
            s_d = _ceil_date(target.start, f_key, week_start=week_start)
            e_d = _floor_date(target.end, f_key, week_start=week_start)
            if s_d > e_d:
                return DateRange(s_d, s_d)
        elif mode == "floor":
            s_d = _floor_date(target.start, f_key, week_start=week_start)
            e_d = _floor_date(target.end, f_key, week_start=week_start)
        else:
            s_d = _ceil_date(target.start, f_key, week_start=week_start)
            e_d = _ceil_date(target.end, f_key, week_start=week_start)
        return DateRange(s_d, e_d)

    if isinstance(target, TimeInterval):
        if target.is_empty():
            _floor_utc_timestamp(target.start, freq, tz=tz, day_start=day_start)
            return target
        if mode == "enclose":
            s_t = _floor_utc_timestamp(target.start, freq, tz=tz, day_start=day_start)
            e_t = _ceil_utc_timestamp(target.end, freq, tz=tz, day_start=day_start)
        elif mode == "interior":
            s_t = _ceil_utc_timestamp(target.start, freq, tz=tz, day_start=day_start)
            e_t = _floor_utc_timestamp(target.end, freq, tz=tz, day_start=day_start)
            if s_t > e_t:
                return TimeInterval(s_t, s_t)
        elif mode == "floor":
            s_t = _floor_utc_timestamp(target.start, freq, tz=tz, day_start=day_start)
            e_t = _floor_utc_timestamp(target.end, freq, tz=tz, day_start=day_start)
        else:
            s_t = _ceil_utc_timestamp(target.start, freq, tz=tz, day_start=day_start)
            e_t = _ceil_utc_timestamp(target.end, freq, tz=tz, day_start=day_start)
        return TimeInterval(s_t, e_t)

    raise IncompatibleIntervalError(
        f"align_intervals() expects DateRange or TimeInterval, got {type(target).__name__}."
    )


def resample_intervals(
    target: IntervalLike,
    freq: int | timedelta | str,
    *,
    mode: str = "intersect",
    tz: str | ZoneInfo = "UTC",
    day_start: time = time(0, 0),
    week_start: int = 0,
) -> tuple[DateRange, ...] | tuple[TimeInterval, ...]:
    """Resample ``target`` onto regular calendar or DST-aware clock buckets.

    * ``mode='intersect'``: active sub-intervals clipped to each grid bucket.
    * ``mode='cover'``: full grid buckets overlapped by ``target``.
    * ``mode='contained'``: full grid buckets completely contained inside ``target``.
    """
    res_mode = mode.strip().lower()
    if res_mode not in {"intersect", "cover", "contained"}:
        raise InvalidIntervalError(
            f"resample_intervals() mode must be 'intersect', 'cover', or 'contained', got {mode!r}."
        )

    norm = _as_interval_set(target)
    hull = norm.span()
    if hull is None:
        return ()

    buckets: list[Any] = []
    if isinstance(hull, DateRange):
        if isinstance(freq, int) and not isinstance(freq, bool):
            buckets = list(partition(hull, freq))
        elif isinstance(freq, str):
            f_key = freq.strip().lower()
            encl = align_intervals(
                hull, f_key, direction="enclose", week_start=week_start
            )
            assert isinstance(encl, DateRange)
            cur_d = encl.start
            while cur_d < encl.end:
                nxt_d = _step_date_grid(cur_d, f_key)
                buckets.append(DateRange(cur_d, nxt_d))
                cur_d = nxt_d
        else:
            raise InvalidDateRangeError(
                f"Unsupported DateRange resample freq {freq!r}."
            )
    else:
        assert isinstance(hull, TimeInterval)
        if isinstance(freq, str) and freq.strip().lower() == "local_day":
            zone = get_timezone(tz)
            encl_t = align_intervals(
                hull, "local_day", direction="enclose", tz=zone, day_start=day_start
            )
            assert isinstance(encl_t, TimeInterval)
            cur_local_d = from_utc(encl_t.start, zone).naive.date()
            end_local_d = from_utc(
                encl_t.end - ONE_MICROSECOND, zone
            ).naive.date() + timedelta(days=1)
            d_iter = cur_local_d
            while d_iter < end_local_d:
                b_iv = TimeInterval(
                    _local_day_boundary(d_iter, zone, day_start),
                    _local_day_boundary(d_iter + timedelta(days=1), zone, day_start),
                )
                if not b_iv.is_empty() and b_iv.overlaps(encl_t):
                    buckets.append(b_iv)
                d_iter += timedelta(days=1)
        else:
            step_td = (
                _NAMED_TIMEDELTA_FREQS.get(freq.strip().lower())
                if isinstance(freq, str)
                else freq
            )
            if not isinstance(step_td, timedelta) or step_td <= timedelta(0):
                raise InvalidDurationError(
                    f"Unsupported TimeInterval resample freq {freq!r}."
                )
            encl_t = align_intervals(
                hull, step_td, direction="enclose", tz=tz, day_start=day_start
            )
            assert isinstance(encl_t, TimeInterval)
            buckets = list(partition(encl_t, step_td))

    results: list[Any] = []
    for bucket in buckets:
        if res_mode == "intersect":
            clipped = intersection(norm, bucket)
            results.extend(clipped.intervals)
        elif res_mode == "cover":
            if overlaps(norm, bucket):
                results.append(bucket)
        else:
            if contains(norm, bucket):
                results.append(bucket)
    return tuple(results)


@dataclass(frozen=True, slots=True)
class DateSequenceResult:
    """Selected dates plus the counting engine's version, cutoff and status trace."""

    dates: tuple[date, ...]
    metadata: object

    def __post_init__(self):
        from .counting import CountResult

        values = _date_sequence(self.dates)
        if not isinstance(self.metadata, CountResult) or self.metadata.value != len(
            values
        ):
            raise ValueError(
                "Date selection metadata must describe the selected dates."
            )
        object.__setattr__(self, "dates", values)

    def __bool__(self):
        raise TypeError(
            "Read DateSequenceResult.dates explicitly to retain status metadata."
        )


def _date_sequence(values, *, max_items=365250):
    if type(max_items) is not int or not 1 <= max_items <= 365250:
        raise ValueError("max_items must lie in 1..365250.")
    result = tuple(islice(iter(values), max_items + 1))
    if len(result) > max_items:
        raise ValueError("Date sequence exceeds max_items.")
    if any(type(day) is not date for day in result):
        raise TypeError("Date sequences require dates without time components.")
    return result


def date_range(
    start, end=None, *, include_start=True, include_end=False, max_days=365250
):
    """Ordered dates, default [start,end); both-inclusive date.max is supported."""
    from .counting import _bounds

    _, _, lo, hi = _bounds(start, end, include_start, include_end)
    if type(max_days) is not int or not 1 <= max_days <= 365250 or hi - lo > max_days:
        raise ValueError("Date domain exceeds max_days (1..365250).")
    return tuple(date.fromordinal(ordinal) for ordinal in range(lo, hi))


def filter_date_range(
    start,
    end=None,
    *,
    filter="all",
    calendar=None,
    weekmask=None,
    weekdays=None,
    predicate=None,
    policy=None,
    return_result=False,
    **options,
):
    """Select dates using scalar calendar semantics and explicit endpoint policies.

    Research trading policies always return DateSequenceResult, preserving
    projected/missing-data assumptions. Status filters require status evidence;
    an ordinary weekday mask does not establish authoritative calendar coverage.
    Custom predicates are called once per date and must return actual bools.
    """
    from . import calendar_days as cd
    from . import counting as co
    from .enums import CalendarStatus
    from .types import WeekMask

    if type(return_result) is not bool:
        raise TypeError("return_result must be a bool.")
    names = {
        "all",
        "business",
        "trading",
        "weekdays",
        "weekends",
        "holidays",
        "specific_weekdays",
        "month_starts",
        "month_ends",
        "business_month_ends",
        "quarter_ends",
        "year_ends",
        "exceptional_open",
        "exceptional_closed",
        "custom",
        "confirmed",
        "projected",
    }
    if filter not in names:
        raise ValueError("Unknown date-range filter.")
    if (
        filter == "custom"
        and not callable(predicate)
        or predicate is not None
        and not callable(predicate)
    ):
        raise TypeError("A deterministic predicate is required.")
    if weekdays is not None:
        weekdays = tuple(islice(iter(weekdays), 8))
        if (
            any(type(day) is not int or not 0 <= day <= 6 for day in weekdays)
            or len(weekdays) > 7
        ):
            raise ValueError("Weekdays must be integers in 0..6.")
        weekdays = frozenset(weekdays)
    if filter == "specific_weekdays" and weekdays is None:
        raise ValueError("specific_weekdays requires weekdays.")
    if (
        filter
        in {
            "trading",
            "holidays",
            "confirmed",
            "projected",
            "exceptional_open",
            "exceptional_closed",
        }
        and calendar is None
        and options.get("registry") is None
    ):
        raise TypeError("This filter requires an explicit calendar or registry.")
    mask = WeekMask.MON_FRI if weekmask is None else weekmask
    if policy is not None and filter != "trading":
        raise ValueError("Trading policy applies only to the trading filter.")
    selected = []

    def evaluate(day, view, context, cache):
        source = getattr(view, "definition", view)
        if filter in {"all", "business", "trading"}:
            matched = True
        elif filter in {"weekdays", "weekends"}:
            from .weekmasks import is_working_weekday

            working = is_working_weekday(day, mask if weekmask is None else weekmask)
            matched = working if filter == "weekdays" else not working
        elif filter == "specific_weekdays":
            matched = day.weekday() in weekdays
        elif filter == "month_starts":
            matched = cd.is_month_start(day)
        elif filter == "month_ends":
            matched = cd.is_month_end(day)
        elif filter == "quarter_ends":
            matched = cd.is_quarter_end(day)
        elif filter == "year_ends":
            matched = cd.is_year_end(day)
        elif filter == "business_month_ends":
            from .adjustments import _Context

            # Resolve every candidate against the same registry snapshot/cutoff,
            # including dates later in this month beyond the selection window.
            local = _Context(
                day,
                calendar=context.calendar if context.registry is None else None,
                registry=context.registry,
                calendar_id=context.calendar_id,
                version=context.version,
                as_of=context.as_of,
                desk=context.desk,
                max_search_days=31,
            )
            matched = local.eligible(day)
            if matched:
                for ordinal in range(
                    day.toordinal() + 1, cd.end_of_month(day).toordinal() + 1
                ):
                    if local.eligible(date.fromordinal(ordinal)):
                        matched = False
                        break
            context.projected |= local.projected
            context.warnings.update(local.warnings)
        elif filter in {"holidays", "exceptional_open", "exceptional_closed"}:
            records = co._records(day, view, context, cache)
            reopening = co._reopened(day, view, context) or any(
                item.is_working_day for item in records
            )
            if filter == "holidays":
                method = getattr(view, "is_holiday", None)
                full = method(day) if callable(method) else False
                if type(full) is not bool:
                    raise TypeError("is_holiday must return an actual bool.")
                if not callable(method) and not records:
                    from .holidays import HolidayCalendar

                    if not isinstance(source, HolidayCalendar):
                        raise TypeError(
                            "Calendar must supply holiday records or is_holiday."
                        )
                matched = not reopening and (bool(records) or full)
            elif filter == "exceptional_open":
                matched = reopening and context.eligible(day)
            else:
                base = getattr(source, "business_calendar", source)
                declared = day in getattr(base, "closures", ())
                from .holidays import HolidayCalendar, is_exceptional_holiday

                if isinstance(source, HolidayCalendar):
                    declared |= is_exceptional_holiday(view, day, as_of=context.as_of)
                from .weekmasks import WeekMaskCalendar

                if isinstance(source, WeekMaskCalendar):
                    explanation = source.explain(day)
                    declared |= not explanation.eligible and bool(
                        explanation.applied_overrides
                    )
                for item in getattr(
                    view, "effective_overrides", getattr(source, "overrides", ())
                ):
                    assigned = getattr(
                        item, "effective_date", getattr(item, "trade_date", None)
                    )
                    publication = getattr(
                        item,
                        "published_at",
                        getattr(
                            getattr(item, "provenance", None), "published_at", None
                        ),
                    )
                    visible = (
                        context.as_of is None
                        or publication is not None
                        and publication <= context.as_of
                    )
                    if assigned == day and visible:
                        declared |= bool(getattr(item, "closed", False)) or str(
                            getattr(item, "override_type", "")
                        ) in {"closure", "emergency_closure"}
                matched = declared and not reopening and not context.eligible(day)
        elif filter in {"confirmed", "projected"}:
            from .exceptions import HolidayDataUnavailableError
            from .holidays import HolidayCalendar, holiday_coverage

            if isinstance(source, HolidayCalendar):
                if day == date.max:
                    raise HolidayDataUnavailableError(
                        "Status requires a representable exclusive date boundary."
                    )
                coverage = holiday_coverage(
                    source, day, day + timedelta(days=1), as_of=context.as_of
                )
                if not coverage.complete:
                    raise HolidayDataUnavailableError(
                        "Holiday status is unavailable for this date."
                    )
                status = (
                    CalendarStatus.CONFIRMED
                    if coverage.confirmed
                    else CalendarStatus.PROJECTED
                )
            else:
                from .sessions import SessionCalendar
                from .trading_days import TradingDayPolicy, qualify_trading_day

                if isinstance(source, SessionCalendar):
                    qualification = qualify_trading_day(
                        day,
                        view,
                        as_of=context.as_of,
                        policy=TradingDayPolicy(allow_projected=True),
                    )
                    status = (
                        CalendarStatus.PROJECTED
                        if qualification.is_projected
                        else CalendarStatus.CONFIRMED
                    )
                else:
                    status = getattr(
                        view,
                        "status",
                        getattr(getattr(source, "provenance", None), "status", None),
                    )
                if status is None:
                    raise ValueError(
                        "Calendar does not supply confirmation/projection evidence."
                    )
                status = CalendarStatus.from_wire(status)
            projected = status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
            context.projected |= projected
            matched = (
                status in (CalendarStatus.CONFIRMED, CalendarStatus.REVISED)
                if filter == "confirmed"
                else projected
            )
        else:
            matched = True
        if type(matched) is not bool:
            raise TypeError("Calendar filters must return actual bools.")
        if matched and predicate is not None:
            matched = predicate(day)
            if type(matched) is not bool:
                raise TypeError("Date predicates must return actual bools.")
        if matched:
            selected.append(day)
        return matched

    eligibility = filter if filter in ("business", "trading") else "calendar"
    metadata = co._scan(
        start,
        end,
        evaluate,
        measure="date_range:" + filter,
        calendar=calendar,
        eligibility=eligibility,
        trading_policy=policy,
        return_result=return_result or filter in {"confirmed", "projected"},
        **options,
    )
    return (
        DateSequenceResult(tuple(selected), metadata)
        if isinstance(metadata, co.CountResult)
        else tuple(selected)
    )


def business_date_range(start, end=None, calendar=None, **options):
    return filter_date_range(
        start, end, filter="business", calendar=calendar, **options
    )


def trading_date_range(start, end=None, calendar=None, **options):
    return filter_date_range(start, end, filter="trading", calendar=calendar, **options)


def weekday_date_range(start, end=None, **options):
    return filter_date_range(start, end, filter="weekdays", **options)


def weekend_date_range(start, end=None, **options):
    return filter_date_range(start, end, filter="weekends", **options)


def holiday_date_range(start, end=None, calendar=None, **options):
    return filter_date_range(
        start, end, filter="holidays", calendar=calendar, **options
    )


def _date_operand(value):
    if not isinstance(value, (DateRange, IntervalSet)) or _element_kind_of(
        value
    ) not in (None, DateRange):
        raise IncompatibleIntervalError(
            "Date-range algebra requires DateRange or date-only IntervalSet."
        )
    return value


def normalise_date_ranges(ranges):
    values = (
        ranges
        if isinstance(ranges, IntervalSet)
        else tuple(islice(iter(ranges), 365251))
    )
    if len(values) > 365250:
        raise ValueError("Too many date ranges.")
    for value in values:
        if not isinstance(value, DateRange):
            raise IncompatibleIntervalError("Expected date ranges only.")
    return normalise_intervals(values)


def merge_date_ranges(ranges):
    return normalise_date_ranges(ranges)


def intersect_date_ranges(first, second, *rest):
    return intersection(*map(_date_operand, (first, second, *rest)))


def union_date_ranges(first, second, *rest):
    return union(*map(_date_operand, (first, second, *rest)))


def subtract_date_ranges(left, right):
    return difference(_date_operand(left), _date_operand(right))


def clip_date_range(target, bounds):
    return clip_interval(_date_operand(target), _date_operand(bounds))


def shift_date_range(target, days):
    return shift_interval(_date_operand(target), days)


def date_range_complement(target, domain):
    return complement(_date_operand(target), _date_operand(domain))


def date_range_gaps(ranges, *, domain=None):
    return find_gaps(
        normalise_date_ranges(ranges),
        domain=None if domain is None else _date_operand(domain),
    )


def split_date_range(target, cuts):
    target = _date_operand(target)
    points = (cuts,) if type(cuts) is date else _date_sequence(cuts)
    return split_interval(target, points)


def partition_date_range(target, step, *, exact_multiple=False):
    if not isinstance(target, DateRange):
        raise TypeError("Partition requires a single DateRange.")
    return partition(target, step, exact_multiple=exact_multiple)


def _period_date_ranges(start, end, unit, week_start=0):
    from .counting import _bounds, _bucket, _bucket_bounds

    _a, _b, lo, hi = _bounds(start, end, True, False)
    if type(week_start) is not int or not 0 <= week_start <= 6:
        raise ValueError("week_start must lie in 0..6.")
    output = []
    while lo < hi:
        _, upper = _bucket_bounds(_bucket(lo, unit, week_start), unit, week_start)
        upper = min(upper, hi)
        output.append(DateRange(date.fromordinal(lo), date.fromordinal(upper)))
        lo = upper
    return tuple(output)


def weekly_date_ranges(start, end=None, *, week_start=0):
    return _period_date_ranges(start, end, "weeks", week_start)


def monthly_date_ranges(start, end=None):
    return _period_date_ranges(start, end, "months")


def quarterly_date_ranges(start, end=None):
    return _period_date_ranges(start, end, "quarters")


def annual_date_ranges(start, end=None):
    return _period_date_ranges(start, end, "years")


def compare_date_sequences(expected, actual):
    """Set differences plus duplicate labels; input sequences are never reordered in place."""
    a, b = _date_sequence(expected), _date_sequence(actual)
    left, right = set(a), set(b)
    return {
        "common": tuple(sorted(left & right)),
        "missing": tuple(sorted(left - right)),
        "added": tuple(sorted(right - left)),
        "removed": tuple(sorted(left - right)),
        "expected_duplicates": find_duplicate_dates(a),
        "actual_duplicates": find_duplicate_dates(b),
        "same_order": a == b,
    }


def find_common_dates(first, second):
    return compare_date_sequences(first, second)["common"]


def find_missing_dates(expected, actual):
    return compare_date_sequences(expected, actual)["missing"]


def find_added_dates(previous, current):
    return compare_date_sequences(previous, current)["added"]


def find_removed_dates(previous, current):
    return compare_date_sequences(previous, current)["removed"]


def find_duplicate_dates(dates):
    return tuple(
        sorted(
            day for day, count in Counter(_date_sequence(dates)).items() if count > 1
        )
    )


def find_date_discontinuities(dates, *, expected_step=1):
    """Adjacent input pairs differing from the expected positive calendar-day step.

    Input order is significant: duplicates and reversed observations are reported.
    """
    if type(expected_step) is not int or expected_step <= 0:
        raise ValueError("expected_step must be a positive integer.")
    values = _date_sequence(dates)
    return tuple((a, b) for a, b in pairwise(values) if (b - a).days != expected_step)


def _consecutive_runs(start, end, calendar, opened, options):
    # Runs contain actual consecutive civil dates, rather than silently spanning
    # a closed weekend between Friday and Monday.
    values = date_range(
        start,
        end,
        **{
            key: options[key]
            for key in ("include_start", "include_end", "max_days")
            if key in options
        },
    )
    # Delegate selection to business_date_range so registry/as-of semantics agree.
    eligible = business_date_range(start, end, calendar, **options)
    selected = set(
        eligible.dates if isinstance(eligible, DateSequenceResult) else eligible
    )
    chosen = tuple(day for day in values if (day in selected) == opened)
    runs = []
    for day in chosen:
        if runs and (day - runs[-1][-1]).days == 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    output = tuple(tuple(run) for run in runs)
    return (
        (
            output,
            replace(
                eligible.metadata,
                value=len(chosen),
                measure="consecutive_business_days"
                if opened
                else "consecutive_closed_days",
            ),
        )
        if isinstance(eligible, DateSequenceResult)
        else output
    )


def find_consecutive_business_days(start, end=None, calendar=None, **options):
    """Civil-date runs of eligible dates, clipped to the query boundaries.

    With return_result=True return (runs, CountResult), preserving the same
    calendar pins and cutoff as business_date_range.
    """
    return _consecutive_runs(start, end, calendar, True, options)


def find_consecutive_closed_days(start, end=None, calendar=None, **options):
    """Civil-date runs of business-ineligible dates, including weekends."""
    return _consecutive_runs(start, end, calendar, False, options)


def align_date_sequences(first, second, *, how="outer"):
    """Return (date, first_position, second_position); absent positions are None.

    Unique labels are required to avoid silently choosing between duplicates.
    Output uses chronological order, including left/right joins.
    """
    a, b = _date_sequence(first), _date_sequence(second)
    if len(set(a)) != len(a) or len(set(b)) != len(b):
        raise ValueError("Alignment requires unique date labels.")
    left, right = dict(zip(a, range(len(a)))), dict(zip(b, range(len(b))))
    keys = {
        "outer": set(a) | set(b),
        "inner": set(a) & set(b),
        "left": set(a),
        "right": set(b),
    }
    if how not in keys:
        raise ValueError("how must be outer/inner/left/right.")
    return tuple((day, left.get(day), right.get(day)) for day in sorted(keys[how]))


def reindex_date_sequence(dates, target_dates, values=None, *, fill_value=None):
    """Reindex values in target order; without values return source positions."""
    source, target = _date_sequence(dates), _date_sequence(target_dates)
    if len(set(source)) != len(source) or len(set(target)) != len(target):
        raise ValueError("Reindexing requires unique labels.")
    data = (
        tuple(range(len(source)))
        if values is None
        else tuple(islice(iter(values), len(source) + 1))
    )
    if len(data) != len(source):
        raise ValueError("Values must match source date count.")
    lookup = dict(zip(source, data))
    return tuple(lookup.get(day, fill_value) for day in target)


__all__ = (
    "DateRange",
    "DateSequenceResult",
    "IntervalLike",
    "IntervalSet",
    "TimeInterval",
    "align_date_sequences",
    "align_intervals",
    "annual_date_ranges",
    "business_date_range",
    "clip_date_range",
    "clip_interval",
    "compare_date_sequences",
    "complement",
    "contains",
    "contract_interval",
    "coverage_fraction",
    "date_range",
    "date_range_complement",
    "date_range_gaps",
    "difference",
    "expand_interval",
    "filter_date_range",
    "find_added_dates",
    "find_common_dates",
    "find_consecutive_business_days",
    "find_consecutive_closed_days",
    "find_date_discontinuities",
    "find_duplicate_dates",
    "find_gaps",
    "find_missing_dates",
    "find_removed_dates",
    "holiday_date_range",
    "intersect_date_ranges",
    "intersection",
    "is_adjacent",
    "merge_date_ranges",
    "merge_intervals",
    "monthly_date_ranges",
    "normalise_date_ranges",
    "normalise_intervals",
    "overlaps",
    "partition",
    "partition_date_range",
    "quarterly_date_ranges",
    "reindex_date_sequence",
    "resample_intervals",
    "shift_date_range",
    "shift_interval",
    "split_date_range",
    "split_interval",
    "subtract_date_ranges",
    "symmetric_difference",
    "trading_date_range",
    "union",
    "union_date_ranges",
    "weekday_date_range",
    "weekend_date_range",
    "weekly_date_ranges",
)
