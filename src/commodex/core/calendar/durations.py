"""Exact temporal measures over half-open date ranges and absolute time intervals.

Clock measures accumulate integer microseconds and return timedelta internally.
Numeric functions convert only at their public boundary (Decimal by default).
Eligibility is explicit: trading, settlement, delivery and pricing calendars
retain their distinct predicates. Assigned trade/delivery dates can differ from
civil dates, so querying a timestamp window through a calendar also requires
the relevant date labels. Financial annualisation conventions belong in
core.conventions.day_count, rather than this module.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any
from zoneinfo import ZoneInfo

from commodex.core.calendar.enums import DurationBasis, SessionState
from commodex.core.calendar.exceptions import (
    IncompatibleIntervalError,
    InvalidDurationError,
    SessionDataUnavailableError,
)
from commodex.core.calendar.intervals import difference, intersection
from commodex.core.calendar.timezones import get_timezone
from commodex.core.calendar.types import (
    DateRange,
    DeliveryPeriod,
    IntervalSet,
    LocalTimestamp,
    PricingPeriod,
    SessionInterval,
    TimeInterval,
    TradingSession,
    UTCTimestamp,
    WeekMask,
    YearMonth,
    YearQuarter,
    _resolve_business_day_predicate,
)

NumericDuration = Decimal | float
TimeDomain = TimeInterval | IntervalSet | DeliveryPeriod
DateDomain = DateRange | IntervalSet
_UNIT_US = {"seconds": 1_000_000, "minutes": 60_000_000, "hours": 3_600_000_000}


def _microseconds(delta: timedelta) -> int:
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def _numeric(value: int | Fraction, divisor: int, as_decimal: bool) -> NumericDuration:
    if type(as_decimal) is not bool:
        raise TypeError("as_decimal must be a bool.")
    fraction = Fraction(value, divisor)
    if as_decimal:
        return Decimal(fraction.numerator) / Decimal(fraction.denominator)
    return float(fraction)


def _instant(value: UTCTimestamp | datetime) -> UTCTimestamp:
    if isinstance(value, UTCTimestamp):
        return value
    if not isinstance(value, datetime):
        raise TypeError("Supply an aware datetime or UTCTimestamp.")
    return UTCTimestamp(value)


def _time_set(start: Any, end: Any = None) -> IntervalSet:
    if end is not None:
        return IntervalSet([TimeInterval(_instant(start), _instant(end))])
    if isinstance(start, DeliveryPeriod):
        start = start.to_utc_time_interval()
    if isinstance(start, TimeInterval):
        return IntervalSet([start])
    if not isinstance(start, IntervalSet):
        raise TypeError(
            "Supply a TimeInterval, timestamp IntervalSet, or two absolute instants."
        )
    if start.intervals and not isinstance(start.intervals[0], TimeInterval):
        raise IncompatibleIntervalError(
            "Elapsed time requires timestamp intervals, not date labels."
        )
    return start


def _date_set(start: Any, end: Any = None) -> IntervalSet:
    if end is not None:
        return IntervalSet([DateRange(start, end)])
    if isinstance(start, DeliveryPeriod):
        start = start.interval
    if isinstance(start, DateRange):
        return IntervalSet([start])
    if not isinstance(start, IntervalSet):
        raise TypeError("Supply a DateRange, date IntervalSet, or two Gregorian dates.")
    if start.intervals and not isinstance(start.intervals[0], DateRange):
        raise IncompatibleIntervalError(
            "Date counts require date labels, not timestamp intervals."
        )
    return start


def _time_total(intervals: IntervalSet) -> timedelta:
    return timedelta(microseconds=sum(_microseconds(iv.duration) for iv in intervals))


def elapsed_duration(start: Any, end: Any = None) -> timedelta:
    """Actual nonnegative elapsed time; overlapping input windows count once."""
    return _time_total(_time_set(start, end))


def elapsed_seconds(
    start: Any, end: Any = None, *, as_decimal: bool = True
) -> NumericDuration:
    return _numeric(
        _microseconds(elapsed_duration(start, end)), _UNIT_US["seconds"], as_decimal
    )


def elapsed_minutes(
    start: Any, end: Any = None, *, as_decimal: bool = True
) -> NumericDuration:
    return _numeric(
        _microseconds(elapsed_duration(start, end)), _UNIT_US["minutes"], as_decimal
    )


def elapsed_hours(
    start: Any, end: Any = None, *, as_decimal: bool = True
) -> NumericDuration:
    return _numeric(
        _microseconds(elapsed_duration(start, end)), _UNIT_US["hours"], as_decimal
    )


def wall_clock_duration(
    start: Any, end: Any = None, *, tz: str | ZoneInfo | None = None
) -> timedelta:
    """Signed difference of local readings; DST folds can produce negative values.

    Aware endpoint pairs infer a shared timezone; different zones need explicit
    tz. Interval endpoints are canonical UTC, so their default wall clock is UTC.
    Naive datetime pairs and LocalTimestamp pairs measure readings directly.
    """
    if end is None:
        zone = get_timezone(tz or "UTC")
        return sum(
            (wall_clock_duration(iv.start, iv.end, tz=zone) for iv in _time_set(start)),
            timedelta(),
        )
    if isinstance(start, LocalTimestamp) and isinstance(end, LocalTimestamp):
        if tz is not None or start.timezone != end.timezone:
            raise ValueError(
                "LocalTimestamp readings require one shared timezone and no tz override."
            )
        return end.naive - start.naive
    if (
        type(start) is datetime
        and type(end) is datetime
        and start.tzinfo is None
        and end.tzinfo is None
    ):
        if tz is not None:
            raise ValueError("Naive clock readings already declare wall time; omit tz.")
        return end - start
    a, b = _instant(start).value, _instant(end).value
    if tz is None:
        original_a = start.value if isinstance(start, UTCTimestamp) else start
        original_b = end.value if isinstance(end, UTCTimestamp) else end
        if original_a.tzinfo != original_b.tzinfo:
            raise ValueError(
                "Wall-clock readings in different timezones require explicit tz."
            )
        zone = original_a.tzinfo
    else:
        zone = get_timezone(tz)
    return b.astimezone(zone).replace(tzinfo=None) - a.astimezone(zone).replace(
        tzinfo=None
    )


def wall_clock_hours(
    start: Any,
    end: Any = None,
    *,
    tz: str | ZoneInfo | None = None,
    as_decimal: bool = True,
) -> NumericDuration:
    return _numeric(
        _microseconds(wall_clock_duration(start, end, tz=tz)),
        _UNIT_US["hours"],
        as_decimal,
    )


def calendar_day_count(start: Any, end: Any = None) -> int:
    """Count Gregorian date labels in [start, end); this is independent of DST."""
    return _date_set(start, end).calendar_days()


def _dates(intervals: IntervalSet):
    for interval in intervals:
        yield from interval.iter_dates()


def business_day_count(
    start: Any,
    end: Any = None,
    *,
    calendar: Any = None,
    weekmask: WeekMask | None = None,
    holidays: Iterable[date] = (),
) -> int:
    """Business dates; the explicit default is Monday–Friday without holidays."""
    predicate = _resolve_business_day_predicate(calendar, weekmask, holidays)
    return sum(bool(predicate(d)) for d in _dates(_date_set(start, end)))


def _method(calendar: Any, name: str):
    method = getattr(calendar, name, None)
    if not callable(method):
        raise TypeError(f"Calendar must provide {name}().")
    return method


def _eligible_days(start: Any, end: Any, calendar: Any, method: str) -> int:
    specific = getattr(calendar, method, None)
    predicate = (
        specific
        if callable(specific)
        else calendar
        if callable(calendar)
        else _method(calendar, method)
    )
    return sum(bool(predicate(d)) for d in _dates(_date_set(start, end)))


def trading_day_count(start: Any, end: Any = None, *, calendar: Any) -> int:
    return _eligible_days(start, end, calendar, "is_trading_day")


def settlement_day_count(start: Any, end: Any = None, *, calendar: Any) -> int:
    return _eligible_days(start, end, calendar, "is_settlement_day")


def delivery_day_count(start: Any, end: Any = None, *, calendar: Any) -> int:
    return _eligible_days(start, end, calendar, "is_delivery_day")


def pricing_day_count(start: Any, end: Any = None, *, calendar: Any = None) -> int:
    if isinstance(start, PricingPeriod):
        if end is not None or calendar is not None:
            raise ValueError(
                "A materialised PricingPeriod already supplies its fixing dates."
            )
        return len(start.fixing_dates)
    return _eligible_days(start, end, calendar, "is_pricing_day")


def _windows(values: Any) -> IntervalSet:
    if isinstance(values, (TimeInterval, IntervalSet)):
        return _time_set(values)
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise TypeError("Supply eligible TimeInterval windows or an iterable of them.")
    return _time_set(IntervalSet(values))


def trading_duration(
    start: Any,
    end: Any = None,
    *,
    calendar: Any = None,
    sessions: Iterable[TradingSession | SessionInterval | TimeInterval] | None = None,
    trade_dates: DateDomain | None = None,
    states: Iterable[SessionState | str] = (SessionState.TRADING,),
) -> timedelta:
    """Eligible session time, clipped to a timestamp window if supplied.

    DateRange inputs select assigned trade dates and include complete overnight
    sessions. Raw TimeInterval sessions are explicitly eligible windows. Session
    records are filtered by state (continuous trading by default), excluding breaks.
    """
    if (calendar is None) == (sessions is None):
        raise ValueError("Supply exactly one trading calendar or explicit sessions.")
    selected = {SessionState.from_wire(state) for state in states}
    date_input = (
        isinstance(start, DateRange)
        or (
            isinstance(start, IntervalSet)
            and start.intervals
            and isinstance(start.intervals[0], DateRange)
        )
        or type(start) is date
    )
    if date_input:
        if sessions is not None or trade_dates is not None:
            raise ValueError(
                "Assigned date inputs select sessions through their trading calendar."
            )
        labels, domain = _date_set(start, end), None
    else:
        domain = _time_set(start, end)
        labels = _date_set(trade_dates) if trade_dates is not None else None
    if calendar is not None:
        predicate, provider = (
            _method(calendar, "is_trading_day"),
            _method(calendar, "session_for_date"),
        )
        if labels is None:
            raise ValueError(
                "Supply trade_dates for a timestamp window; overnight trade labels cannot be inferred."
            )

        def calendar_sessions():
            for label in _dates(labels):
                if predicate(label):
                    record = provider(label)
                    if (
                        isinstance(record, TradingSession)
                        and record.trade_date.value != label
                    ):
                        raise InvalidDurationError(
                            "Session trade date conflicts with the requested assigned date."
                        )
                    yield record

        sessions = calendar_sessions()
    elif trade_dates is not None:
        raise ValueError("trade_dates applies only to calendar session queries.")
    windows = []
    for session in sessions:
        if session is None:
            raise SessionDataUnavailableError(
                "Eligible trading date has no session data."
            )
        segments = (
            session.intervals if isinstance(session, TradingSession) else (session,)
        )
        for segment in segments:
            if isinstance(segment, SessionInterval):
                if segment.state in selected:
                    windows.append(segment.to_time_interval())
            elif isinstance(segment, TimeInterval):
                windows.append(segment)
            else:
                raise TypeError(
                    "Sessions must contain TradingSession, SessionInterval or TimeInterval records."
                )
    eligible = IntervalSet(windows)
    return _time_total(
        intersection(eligible, domain) if domain is not None else eligible
    )


def delivery_duration(
    start: Any,
    end: Any = None,
    *,
    calendar: Any = None,
    intervals: Any = None,
    delivery_dates: DateDomain | None = None,
    profile: str | None = None,
    peak_intervals: Any = None,
) -> timedelta:
    """Actual eligible delivery time; base = peak + off-peak on the same windows.

    Explicit windows are normalised to prevent double counting. Peak definitions
    are supplied by the contract; no regional peak or holiday schedule is inferred.
    """
    if profile is None:
        profile = (
            start.profile if isinstance(start, DeliveryPeriod) else None
        ) or "base"
    if not isinstance(profile, str):
        raise TypeError("Delivery profile must be a string.")
    profile = profile.strip().lower().replace("-", "_")
    if profile not in {"base", "peak", "off_peak"}:
        raise ValueError("Delivery profile must be base, peak or off_peak.")
    if calendar is not None and intervals is not None:
        raise ValueError("Supply calendar or explicit delivery intervals, not both.")
    raw = start.interval if isinstance(start, DeliveryPeriod) else start
    date_input = (
        isinstance(raw, DateRange)
        or (
            isinstance(raw, IntervalSet)
            and raw.intervals
            and isinstance(raw.intervals[0], DateRange)
        )
        or type(raw) is date
    )
    if date_input and calendar is not None:
        if delivery_dates is not None:
            raise ValueError("Date inputs already supply delivery_dates.")
        labels, domain = _date_set(raw, end), None
    else:
        domain = _time_set(start, end)
        labels = _date_set(delivery_dates) if delivery_dates is not None else None
    if calendar is not None:
        predicate = _method(calendar, "is_delivery_day")
        provider = _method(calendar, "delivery_interval_for_date")
        if labels is None:
            raise ValueError("Supply delivery_dates for a calendar timestamp query.")
        eligible = _windows(provider(d) for d in _dates(labels) if predicate(d))
    elif delivery_dates is not None:
        raise ValueError("delivery_dates applies only to calendar queries.")
    else:
        eligible = _windows(intervals) if intervals is not None else domain
    if domain is not None:
        eligible = intersection(eligible, domain)
    if profile != "base":
        if peak_intervals is None:
            raise ValueError(
                "Peak/off-peak duration requires contract-defined peak_intervals."
            )
        peaks = _windows(peak_intervals)
        eligible = (
            intersection(eligible, peaks)
            if profile == "peak"
            else difference(eligible, peaks)
        )
    elif peak_intervals is not None:
        raise ValueError("peak_intervals requires a peak or off_peak profile.")
    return _time_total(eligible)


def _year(value: Any) -> int:
    if type(value) is date or isinstance(value, (YearMonth, YearQuarter)):
        return value.year
    raise TypeError(
        "Calendar-relative distances require Gregorian dates or contract period identifiers."
    )


def month_distance(start: date | YearMonth, end: date | YearMonth) -> int:
    """Signed calendar-month index distance, independent of day-of-month."""

    def index(value):
        year = _year(value)
        if isinstance(value, YearQuarter):
            raise TypeError("month_distance requires dates or YearMonth identifiers.")
        return year * 12 + value.month - 1

    return index(end) - index(start)


def quarter_distance(
    start: date | YearMonth | YearQuarter, end: date | YearMonth | YearQuarter
) -> int:
    """Signed Gregorian-quarter index distance, independent of day-of-quarter."""

    def index(value):
        return _year(value) * 4 + (
            value.quarter - 1
            if isinstance(value, YearQuarter)
            else (value.month - 1) // 3
        )

    return index(end) - index(start)


def year_distance(
    start: date | YearMonth | YearQuarter, end: date | YearMonth | YearQuarter
) -> int:
    """Signed Gregorian-year index distance; this is not a day-count fraction."""
    return _year(end) - _year(start)


def weighted_duration(
    intervals: Any,
    weights: Iterable[int | float | Decimal] | None = None,
    *,
    unit: str = "hours",
    as_decimal: bool = True,
) -> NumericDuration:
    """Weighted sum, without implicit normalisation; overlapping exposures add.

    Supply (TimeInterval, weight) pairs, a mapping, or separate equal-length
    iterables. Finite nonnegative decimal weights remain exact rational values
    until the public seconds/minutes/hours conversion.
    """
    if unit not in _UNIT_US:
        raise ValueError("Weighted duration unit must be seconds, minutes or hours.")
    if weights is not None:
        pairs = zip(intervals, weights, strict=True)
    else:
        pairs = intervals.items() if isinstance(intervals, Mapping) else intervals
    total = Fraction(0)
    for interval, weight in pairs:
        if isinstance(weight, bool) or not isinstance(weight, (int, float, Decimal)):
            raise TypeError("Duration weights must be numeric scalars.")
        number = Decimal(str(weight))
        if not number.is_finite() or number < 0:
            raise InvalidDurationError(
                "Duration weights must be finite and nonnegative."
            )
        total += _microseconds(elapsed_duration(interval)) * Fraction(number)
    return _numeric(total, _UNIT_US[unit], as_decimal)


def overlap_duration(first: TimeDomain, second: TimeDomain) -> timedelta:
    return _time_total(intersection(_time_set(first), _time_set(second)))


def remaining_duration(
    target: TimeDomain, as_of: UTCTimestamp | datetime, *, eligible: Any = None
) -> timedelta:
    """Eligible elapsed time at or after as_of; completed windows contribute zero."""
    now, windows = _instant(as_of), _time_set(target)
    if eligible is not None:
        windows = intersection(windows, _windows(eligible))
    future = IntervalSet(
        TimeInterval(max(iv.start, now), iv.end) for iv in windows if iv.end > now
    )
    return _time_total(future)


def contractual_period_count(
    target: DateDomain | TimeDomain,
    periods: Iterable[DateRange | TimeInterval],
    *,
    as_decimal: bool = True,
) -> NumericDuration:
    """Product-defined period units; partial periods use their own actual extent.

    Periods must be nonempty, non-overlapping and cover the entire target. A
    January month and February month each count as one contractual unit.
    """
    periods = tuple(periods)
    if not periods or any(
        not isinstance(p, (DateRange, TimeInterval)) or p.is_empty() for p in periods
    ):
        raise InvalidDurationError("Supply nonempty contractual periods.")
    dated = isinstance(periods[0], DateRange)
    domain = _date_set(target) if dated else _time_set(target)
    union = IntervalSet(periods)
    measure = (
        (lambda s: s.calendar_days())
        if dated
        else (lambda s: _microseconds(_time_total(s)))
    )
    if sum(measure(IntervalSet([p])) for p in periods) != measure(union):
        raise InvalidDurationError("Contractual periods must not overlap.")
    if not difference(domain, union).is_empty():
        raise InvalidDurationError("Contractual periods must cover the entire target.")
    total = sum(
        (
            Fraction(measure(intersection(domain, p)), measure(IntervalSet([p])))
            for p in periods
        ),
        Fraction(0),
    )
    return _numeric(total, 1, as_decimal)


def duration(
    start: Any,
    end: Any = None,
    *,
    basis: DurationBasis | str = DurationBasis.ELAPSED_TIME,
    as_decimal: bool = True,
    **options: Any,
) -> int | NumericDuration:
    """Measure a declared basis: hours for clocks, counts for date/period bases.

    Options are forwarded to the basis-specific function, which rejects
    unrelated parameters. This performs no financial year-fraction calculation.
    """
    basis = DurationBasis.from_wire(basis)
    counts = {
        DurationBasis.CALENDAR_DAYS: calendar_day_count,
        DurationBasis.BUSINESS_DAYS: business_day_count,
        DurationBasis.TRADING_DAYS: trading_day_count,
        DurationBasis.SETTLEMENT_DAYS: settlement_day_count,
        DurationBasis.DELIVERY_DAYS: delivery_day_count,
        DurationBasis.PRICING_DAYS: pricing_day_count,
        DurationBasis.CALENDAR_MONTHS: month_distance,
    }
    if basis in counts:
        if (
            basis == DurationBasis.CALENDAR_MONTHS
            and isinstance(start, DateRange)
            and end is None
        ):
            start, end = start.start, start.end
        return counts[basis](start, end, **options)
    if basis == DurationBasis.CONTRACTUAL_PERIODS:
        if end is not None:
            raise TypeError(
                "Contractual period counting takes an interval target and periods=."
            )
        return contractual_period_count(start, as_decimal=as_decimal, **options)
    if basis == DurationBasis.ELAPSED_TIME:
        return elapsed_hours(start, end, as_decimal=as_decimal, **options)
    if basis == DurationBasis.WALL_CLOCK_TIME:
        return wall_clock_hours(start, end, as_decimal=as_decimal, **options)
    if basis in {DurationBasis.TRADING_TIME, DurationBasis.TRADING_HOURS}:
        value = trading_duration(start, end, **options)
    else:
        if basis in {DurationBasis.PEAK_HOURS, DurationBasis.OFF_PEAK_HOURS}:
            profile = "peak" if basis == DurationBasis.PEAK_HOURS else "off_peak"
            if "profile" in options and options["profile"] != profile:
                raise ValueError(
                    "Delivery profile conflicts with the selected duration basis."
                )
            options = dict(options, profile=profile)
        value = delivery_duration(start, end, **options)
    return _numeric(_microseconds(value), _UNIT_US["hours"], as_decimal)


__all__ = (
    "DurationBasis",
    "NumericDuration",
    "business_day_count",
    "calendar_day_count",
    "contractual_period_count",
    "delivery_day_count",
    "delivery_duration",
    "duration",
    "elapsed_duration",
    "elapsed_hours",
    "elapsed_minutes",
    "elapsed_seconds",
    "month_distance",
    "overlap_duration",
    "pricing_day_count",
    "quarter_distance",
    "remaining_duration",
    "settlement_day_count",
    "trading_day_count",
    "trading_duration",
    "wall_clock_duration",
    "wall_clock_hours",
    "weighted_duration",
    "year_distance",
)
