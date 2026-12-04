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

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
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


def _element_kind_of(obj: Any) -> type[DateRange] | type[TimeInterval] | None:
    if isinstance(obj, DateRange):
        return DateRange
    if isinstance(obj, TimeInterval):
        return TimeInterval
    if isinstance(obj, IntervalSet):
        return type(obj.intervals[0]) if obj.intervals else None
    raise IncompatibleIntervalError(
        f"Expected DateRange, TimeInterval, or IntervalSet, got {type(obj).__name__}."
    )


def _ensure_compatible_kinds(*operands: IntervalLike) -> type[DateRange] | type[TimeInterval] | None:
    resolved: type[DateRange] | type[TimeInterval] | None = None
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
        raise InvalidOffsetError(f"{label} for DateRange must be an int or CalendarDayOffset, got {type(amount).__name__}.")
    if days < 0:
        raise InvalidDurationError(f"{label} cannot be negative ({days}); use shift_interval or the inverse operation.")
    return days


def _as_non_negative_timedelta(amount: timedelta, label: str) -> timedelta:
    if not isinstance(amount, timedelta):
        raise InvalidDurationError(f"{label} for TimeInterval must be a timedelta, got {type(amount).__name__}.")
    if amount < timedelta(0):
        raise InvalidDurationError(f"{label} cannot be negative ({amount}); use shift_interval or the inverse operation.")
    return amount


# ---------------------------------------------------------------------------
# 1. Core Boolean Set Algebra & Predicate Operations
# ---------------------------------------------------------------------------


def normalise_intervals(intervals: Iterable[DateRange | TimeInterval] | IntervalSet) -> IntervalSet:
    """Sort, drop empty intervals, and coalesce overlapping or adjacent intervals."""
    if isinstance(intervals, IntervalSet):
        return intervals
    if isinstance(intervals, (str, bytes)) or not isinstance(intervals, Iterable):
        raise IncompatibleIntervalError("normalise_intervals() requires an iterable of DateRange or TimeInterval.")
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
        return container_set.is_empty() is False and target_set.difference(container_set).is_empty()

    if isinstance(container, (DateRange, TimeInterval, IntervalSet)):
        try:
            return container.contains(target)
        except TypeError as exc:
            raise IncompatibleIntervalError(str(exc), cause=exc) from exc
    raise IncompatibleIntervalError(f"Unsupported container type {type(container).__name__}.")


def overlaps(left: IntervalLike, right: IntervalLike) -> bool:
    """Return ``True`` if ``left`` and ``right`` share a non-empty half-open intersection."""
    _ensure_compatible_kinds(left, right)
    return _as_interval_set(left).overlaps(_as_interval_set(right))


def is_adjacent(left: DateRange | TimeInterval | IntervalSet, right: DateRange | TimeInterval | IntervalSet) -> bool:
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


def union(first: IntervalLike, second: IntervalLike, *rest: IntervalLike) -> IntervalSet:
    """Compute the normalized set union across two or more intervals or ``IntervalSet``s."""
    operands = (first, second, *rest)
    _ensure_compatible_kinds(*operands)
    acc: list[DateRange | TimeInterval] = []
    for op in operands:
        acc.extend(_as_interval_set(op).intervals)
    return IntervalSet(acc)


def intersection(first: IntervalLike, second: IntervalLike, *rest: IntervalLike) -> IntervalSet:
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
                raw_cuts.extend(pt for iv in item.intervals for pt in (iv.start, iv.end))
            elif isinstance(item, (DateRange, TimeInterval)):
                raw_cuts.extend((item.start, item.end))
            else:
                raw_cuts.append(item)
    else:
        raise IncompatibleIntervalError("Unsupported cut_points argument for split_interval().")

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
        raise IncompatibleIntervalError("partition() requires a DateRange or TimeInterval domain.")

    if isinstance(domain, DateRange) and (
        (isinstance(step_or_cuts, int) and not isinstance(step_or_cuts, bool))
        or isinstance(step_or_cuts, CalendarDayOffset)
    ):
        step_days = step_or_cuts.days if isinstance(step_or_cuts, CalendarDayOffset) else step_or_cuts
        if step_days <= 0:
            raise InvalidDurationError(f"DateRange partition step must be > 0 days, got {step_days}.")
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
            raise InvalidDurationError(f"TimeInterval partition step must be > 0, got {step_or_cuts}.")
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
    return (delta.days * 86_400 + delta.seconds) * MICROSECONDS_PER_SECOND + delta.microseconds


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
        raise IncompatibleIntervalError("Business-day coverage requires DateRange intervals.")
    ref_set = _as_interval_set(reference)
    if ref_set.is_empty():
        raise InvalidDurationError("coverage_fraction() reference interval cannot be empty.")

    overlap_set = intersection(covered, ref_set)
    if kind is DateRange:
        if business_calendar is not None:
            ref_measure = sum(len(seg.business_days(business_calendar)) for seg in ref_set.intervals)  # type: ignore[union-attr]
            if ref_measure == 0:
                raise InvalidDurationError("Reference interval contains zero business days.")
            cov_measure = sum(len(seg.business_days(business_calendar)) for seg in overlap_set.intervals)  # type: ignore[union-attr]
        else:
            ref_measure = ref_set.calendar_days()
            cov_measure = overlap_set.calendar_days() if not overlap_set.is_empty() else 0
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
            raise InvalidOffsetError("Pass int days or CalendarDayOffset to shift a DateRange, not timedelta.")
        return target.shift(delta)
    if isinstance(target, TimeInterval):
        if not isinstance(delta, timedelta):
            raise InvalidDurationError("Pass a datetime.timedelta to shift a TimeInterval.")
        return target.shift(delta)
    if isinstance(target, IntervalSet):
        if target.is_empty():
            return target
        return IntervalSet(shift_interval(seg, delta) for seg in target.intervals)  # type: ignore[misc]
    raise IncompatibleIntervalError(f"Unsupported target {type(target).__name__} for shift_interval().")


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
        return DateRange(target.start - timedelta(days=b_days), target.end + timedelta(days=a_days))

    if isinstance(target, TimeInterval):
        b_td = _as_non_negative_timedelta(before, "before")  # type: ignore[arg-type]
        a_td = _as_non_negative_timedelta(rhs, "after")  # type: ignore[arg-type]
        if target.is_empty():
            return target
        return TimeInterval(target.start - b_td, target.end + a_td)

    if isinstance(target, IntervalSet):
        if target.is_empty():
            return target
        return IntervalSet(expand_interval(seg, before, rhs) for seg in target.intervals)  # type: ignore[misc]

    raise IncompatibleIntervalError(f"Unsupported target {type(target).__name__} for expand_interval().")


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

    raise IncompatibleIntervalError(f"Unsupported target {type(target).__name__} for contract_interval().")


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
    raise InvalidDateRangeError(f"Unsupported DateRange alignment frequency {freq!r}; expected day, week, month, quarter, or year.")


def _step_date_grid(d: date, freq: str) -> date:
    if freq == "day":
        return d + timedelta(days=1)
    if freq == "week":
        return d + timedelta(days=7)
    if freq == "month":
        return YearMonth(d.year, d.month).shift_months(1).start_date
    if freq == "quarter":
        return YearQuarter(d.year, (d.month - 1) // 3 + 1).shift_quarters(1).months[0].start_date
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
    boundary = localise(datetime.combine(d, day_start), zone,
                        ambiguous=AmbiguousTimePolicy.EARLIER,
                        nonexistent=NonexistentTimePolicy.SHIFT_FORWARD)
    actual_date = from_utc(boundary, zone).naive.date()
    if actual_date != d and local_day_bounds(d, zone, reject_skipped_day=False).is_empty():
        boundary = localise(datetime.combine(actual_date, day_start), zone,
                            ambiguous=AmbiguousTimePolicy.EARLIER,
                            nonexistent=NonexistentTimePolicy.SHIFT_FORWARD)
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
        cand_date = loc.date() if loc.time() >= day_start else (loc.date() - timedelta(days=1))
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
        raise InvalidIntervalError(f"Unsupported align direction {direction!r}; expected enclose, interior, floor, or ceil.")
    if isinstance(week_start, bool) or not isinstance(week_start, int) or not 0 <= week_start <= 6:
        raise InvalidOffsetError("week_start must be an integer in 0..6 (Monday..Sunday).")
    if type(day_start) is not time or day_start.tzinfo is not None:
        raise InvalidOffsetError("day_start must be a timezone-naive datetime.time.")
    if isinstance(freq, str):
        freq = freq.strip().lower()

    if isinstance(target, DateRange):
        if not isinstance(freq, str):
            raise InvalidDateRangeError("DateRange alignment freq must be 'day', 'week', 'month', 'quarter', or 'year'.")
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

    raise IncompatibleIntervalError(f"align_intervals() expects DateRange or TimeInterval, got {type(target).__name__}.")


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
        raise InvalidIntervalError(f"resample_intervals() mode must be 'intersect', 'cover', or 'contained', got {mode!r}.")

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
            encl = align_intervals(hull, f_key, direction="enclose", week_start=week_start)
            assert isinstance(encl, DateRange)
            cur_d = encl.start
            while cur_d < encl.end:
                nxt_d = _step_date_grid(cur_d, f_key)
                buckets.append(DateRange(cur_d, nxt_d))
                cur_d = nxt_d
        else:
            raise InvalidDateRangeError(f"Unsupported DateRange resample freq {freq!r}.")
    else:
        assert isinstance(hull, TimeInterval)
        if isinstance(freq, str) and freq.strip().lower() == "local_day":
            zone = get_timezone(tz)
            encl_t = align_intervals(hull, "local_day", direction="enclose", tz=zone, day_start=day_start)
            assert isinstance(encl_t, TimeInterval)
            cur_local_d = from_utc(encl_t.start, zone).naive.date()
            end_local_d = from_utc(encl_t.end - ONE_MICROSECOND, zone).naive.date() + timedelta(days=1)
            d_iter = cur_local_d
            while d_iter < end_local_d:
                b_iv = TimeInterval(_local_day_boundary(d_iter, zone, day_start),
                                    _local_day_boundary(d_iter + timedelta(days=1), zone, day_start))
                if not b_iv.is_empty() and b_iv.overlaps(encl_t):
                    buckets.append(b_iv)
                d_iter += timedelta(days=1)
        else:
            step_td = _NAMED_TIMEDELTA_FREQS.get(freq.strip().lower()) if isinstance(freq, str) else freq
            if not isinstance(step_td, timedelta) or step_td <= timedelta(0):
                raise InvalidDurationError(f"Unsupported TimeInterval resample freq {freq!r}.")
            encl_t = align_intervals(hull, step_td, direction="enclose", tz=tz, day_start=day_start)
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


__all__ = (
    "DateRange",
    "TimeInterval",
    "IntervalSet",
    "IntervalLike",
    "align_intervals",
    "clip_interval",
    "complement",
    "contains",
    "contract_interval",
    "coverage_fraction",
    "difference",
    "expand_interval",
    "find_gaps",
    "intersection",
    "is_adjacent",
    "merge_intervals",
    "normalise_intervals",
    "overlaps",
    "partition",
    "resample_intervals",
    "shift_interval",
    "split_interval",
    "symmetric_difference",
    "union",
)
