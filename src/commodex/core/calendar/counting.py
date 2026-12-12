"""Date counts with explicit endpoints; signed distances use fixed half-open measures.

All counts require ordered bounds. Four endpoint conventions are selected by
include_start/include_end (default [start,end)). Internally the upper ordinal
is exclusive, including date.max without constructing an unrepresentable date.
Equal endpoints count once only when BOTH are included.

Weekdays/weekends refer to the supplied recurring weekmask, independent of
holidays. Open/closed dates refer to scheduled business or trading eligibility,
not live market status. Holiday counts count distinct dates, never notices.
Signed result traces cover the sorted half-open domain; counted_start/end expose
that domain while start/end preserve the caller's original direction.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date
from itertools import islice

from . import business_days as bd
from .types import DateRange, UTCTimestamp, WeekMask


def _bounds(start, end, include_start, include_end):
    if type(include_start) is not bool or type(include_end) is not bool:
        raise TypeError("Boundary inclusion flags must be bools.")
    a, b = bd._span(start, end)
    lo, hi = a.toordinal() + (not include_start), b.toordinal() + include_end
    return a, b, lo, max(lo, hi)


@dataclass(frozen=True, slots=True)
class CountResult:
    value: int
    start: date
    end: date
    include_start: bool
    include_end: bool
    measure: str
    is_signed: bool = False
    as_of: UTCTimestamp | None = None
    calendar_versions: tuple[tuple[str | None, str | None], ...] = ()
    registry_hash: str | None = None
    is_projected: bool = False
    warnings: tuple[str, ...] = ()
    inspected_dates: int = 0
    trace_truncated: bool = False
    steps: tuple = ()

    def __post_init__(self):
        bd._date(self.start)
        bd._date(self.end)
        if type(self.value) is not int or not self.is_signed and self.value < 0:
            raise ValueError(
                "Counts are nonnegative integers; signed distances may be negative."
            )
        if any(
            type(value) is not bool
            for value in (
                self.include_start,
                self.include_end,
                self.is_signed,
                self.is_projected,
                self.trace_truncated,
            )
        ):
            raise TypeError("Count boundary/status flags must be bools.")
        if (
            not self.is_signed
            and self.start > self.end
            or self.is_signed
            and (not self.include_start or self.include_end)
        ):
            raise ValueError(
                "Count order or half-open signed-distance boundaries are invalid."
            )
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("CountResult as_of requires UTCTimestamp.")
        if (
            type(self.measure) is not str
            or not self.measure
            or type(self.inspected_dates) is not int
            or self.inspected_dates < 0
        ):
            raise ValueError("Invalid count method/inspection metadata.")
        pins, warnings = (
            tuple(tuple(pin) for pin in self.calendar_versions),
            tuple(self.warnings),
        )
        if any(
            len(pin) != 2
            or any(value is not None and type(value) is not str for value in pin)
            for pin in pins
        ):
            raise TypeError(
                "Calendar version pins must be identity/version string pairs."
            )
        if any(type(warning) is not str for warning in warnings):
            raise TypeError("Count warnings must contain strings.")
        object.__setattr__(self, "calendar_versions", pins)
        object.__setattr__(self, "warnings", warnings)
        object.__setattr__(self, "steps", tuple(self.steps))

    def __bool__(self):
        raise TypeError(
            "Read CountResult.value explicitly to retain calendar/status metadata."
        )

    @property
    def counted_start(self):
        return min(self.start, self.end) if self.is_signed else self.start

    @property
    def counted_end(self):
        return max(self.start, self.end) if self.is_signed else self.end


def _plain(value, bounds, measure, return_result):
    if type(return_result) is not bool:
        raise TypeError("return_result must be a bool.")
    a, b, _, _ = bounds
    return CountResult(value, a, b, True, False, measure) if return_result else value


def count_calendar_days(
    start, end=None, *, include_start=True, include_end=False, return_result=False
):
    a, b, lo, hi = _bounds(start, end, include_start, include_end)
    result = _plain(hi - lo, (a, b, lo, hi), "calendar_days", return_result)
    return (
        replace(result, include_start=include_start, include_end=include_end)
        if isinstance(result, CountResult)
        else result
    )


def count_weekdays(
    start,
    end=None,
    *,
    weekmask=WeekMask.MON_FRI,
    include_start=True,
    include_end=False,
    return_result=False,
):
    from .weekmasks import _coverage, parse_weekmask

    a, b, lo, hi = _bounds(start, end, include_start, include_end)
    mask = parse_weekmask(weekmask)
    if lo < hi:
        _coverage(weekmask, date.fromordinal(lo))
        _coverage(weekmask, date.fromordinal(hi - 1))
    weeks, tail = divmod(hi - lo, 7)
    value = weeks * sum(mask.days) + sum(
        mask.days[((lo - 1) % 7 + offset) % 7] for offset in range(tail)
    )
    result = _plain(value, (a, b, lo, hi), "weekdays", return_result)
    return (
        replace(result, include_start=include_start, include_end=include_end)
        if isinstance(result, CountResult)
        else result
    )


def count_weekends(start, end=None, **options):
    result = count_weekdays(start, end, **options)
    total = count_calendar_days(
        start,
        end,
        include_start=options.get("include_start", True),
        include_end=options.get("include_end", False),
    )
    return (
        replace(result, value=total - result.value, measure="weekends")
        if isinstance(result, CountResult)
        else total - result
    )


def _scan(
    start,
    end,
    evaluator,
    *,
    measure,
    calendar=None,
    eligibility="calendar",
    include_start=True,
    include_end=False,
    return_result=False,
    max_days=365250,
    **calendar_context,
):
    from .adjustments import _Context

    a, b, lo, hi = _bounds(start, end, include_start, include_end)
    if (
        type(return_result) is not bool
        or type(max_days) is not int
        or not 1 <= max_days <= 365250
    ):
        raise ValueError(
            "return_result must be bool and max_days must lie in 1..365250."
        )
    if hi - lo > max_days:
        raise ValueError(
            "Count domain exceeds max_days; split the query into bounded chunks."
        )
    if eligibility not in ("calendar", "business", "trading"):
        raise ValueError("Scheduled eligibility must be calendar/business/trading.")
    if "max_search_days" in calendar_context:
        raise ValueError(
            "Counting uses max_days; max_search_days is an adjustment/offset policy."
        )
    allowed = {
        "registry",
        "calendar_id",
        "version",
        "as_of",
        "recorded_as_of",
        "desk",
        "trading_policy",
        "unknown_publication",
        "allow_projected",
    }
    if calendar_context.keys() - allowed:
        raise TypeError("Unsupported calendar counting context fields.")
    policy = calendar_context.get("trading_policy")
    if policy is not None:
        from .trading_days import TradingDayPolicy

        if not isinstance(policy, TradingDayPolicy):
            raise TypeError("Expected TradingDayPolicy.")
        if eligibility != "trading":
            raise ValueError("Trading policy requires trading eligibility.")
    research = (
        policy is not None
        and (policy.allow_projected or policy.missing_data != "raise")
        or bool(calendar_context.get("allow_projected", False))
    )
    if lo == hi:
        context = _Context(
            a,
            calendar=calendar,
            eligibility="business" if eligibility == "calendar" else eligibility,
            max_search_days=1,
            **calendar_context,
        )
        return (
            CountResult(
                0,
                a,
                b,
                include_start,
                include_end,
                measure,
                as_of=context.as_of,
                registry_hash=context.source_hash(),
                is_projected=context.projected,
                warnings=tuple(sorted(context.warnings)),
            )
            if return_result or research or context.projected or context.warnings
            else 0
        )
    context = _Context(
        a,
        calendar=calendar,
        eligibility="business" if eligibility == "calendar" else eligibility,
        max_search_days=max(1, hi - lo),
        **calendar_context,
    )
    versions, cache, value = set(), OrderedDict(), 0
    for ordinal in range(lo, hi):
        day = date.fromordinal(ordinal)
        view = context.view(day)
        versions.add(
            (getattr(view, "calendar_id", None), getattr(view, "version", None))
        )
        if eligibility != "calendar":
            from .holidays import HolidayCalendar

            source = getattr(view, "definition", view)
            if eligibility == "business" and isinstance(source, HolidayCalendar):
                records = _records(day, view, context, cache)
                opened = any(record.is_working_day for record in records) or (
                    source.weekmask.is_working_weekday(day.weekday())
                    and not any(not record.is_half_day for record in records)
                )
                context.note(
                    day,
                    opened,
                    "business_eligible" if opened else "business_closed",
                    view,
                )
            else:
                opened = context.eligible(day)
            if not opened:
                continue
        matched = evaluator(day, view, context, cache)
        if type(matched) is not bool:
            raise TypeError("Counting predicates must return actual bools.")
        value += matched
        context.note(day, matched, "counted" if matched else "excluded", view)
    explicit_historical = (
        context._historical is not None or context.as_of is not None or context.research
    )
    if (
        not return_result
        and not research
        and not (explicit_historical and (context.projected or context.warnings))
    ):
        return value
    pins = tuple(
        sorted(
            versions,
            key=lambda pin: tuple("" if value is None else value for value in pin),
        )
    )
    return CountResult(
        value,
        a,
        b,
        include_start,
        include_end,
        measure,
        as_of=context.as_of,
        calendar_versions=pins,
        registry_hash=context.source_hash(),
        is_projected=context.projected,
        warnings=tuple(sorted(context.warnings)),
        inspected_dates=hi - lo,
        trace_truncated=context.truncated,
        steps=tuple(context.steps),
    )


def count_business_days(start, end=None, calendar=None, **options):
    return _scan(
        start,
        end,
        lambda *args: True,
        measure="business_days",
        calendar=calendar,
        eligibility="business",
        **options,
    )


def count_trading_days(start, end=None, *, calendar=None, policy=None, **options):
    if calendar is None and options.get("registry") is None:
        raise TypeError(
            "Trading-day counting requires an explicit product calendar or registry."
        )
    return _scan(
        start,
        end,
        lambda *args: True,
        measure="trading_days",
        calendar=calendar,
        eligibility="trading",
        trading_policy=policy,
        **options,
    )


def count_open_days(
    start, end=None, calendar=None, *, eligibility="business", policy=None, **options
):
    if eligibility not in ("business", "trading"):
        raise ValueError("Open/closed dates require business or trading eligibility.")
    if (
        eligibility == "trading"
        and calendar is None
        and options.get("registry") is None
    ):
        raise TypeError(
            "Trading eligibility requires an explicit product calendar or registry."
        )
    return _scan(
        start,
        end,
        lambda *args: True,
        measure="open_days",
        calendar=calendar,
        eligibility=eligibility,
        trading_policy=policy,
        **options,
    )


def count_closed_days(start, end=None, calendar=None, **options):
    opened = count_open_days(start, end, calendar, **options)
    total = count_calendar_days(
        start,
        end,
        include_start=options.get("include_start", True),
        include_end=options.get("include_end", False),
    )
    return (
        replace(opened, value=total - opened.value, measure="closed_days")
        if isinstance(opened, CountResult)
        else total - opened
    )


def count_days_matching(
    start,
    end=None,
    predicate=None,
    *,
    calendar=None,
    eligibility=None,
    policy=None,
    **options,
):
    if not callable(predicate):
        raise TypeError(
            "count_days_matching requires an explicit deterministic predicate."
        )
    eligibility = (
        (
            "business"
            if calendar is not None or options.get("registry") is not None
            else "calendar"
        )
        if eligibility is None
        else eligibility
    )
    return _scan(
        start,
        end,
        lambda day, *args: predicate(day),
        measure="predicate_days",
        calendar=calendar,
        eligibility=eligibility,
        trading_policy=policy,
        **options,
    )


def _records(day, view, context, cache):
    from .holidays import HolidayCalendar, get_holidays

    source = getattr(view, "definition", view)
    native = (
        source
        if isinstance(source, HolidayCalendar)
        else getattr(getattr(source, "business_calendar", source), "holidays", None)
    )
    year_provider = getattr(source, "holidays_for_year", None)
    if not isinstance(native, HolidayCalendar) and not callable(year_provider):
        return ()
    proof = getattr(view, "definition_hash", None)
    if type(proof) is not str:
        proof = getattr(view, "snapshot_hash", None)
    identity = (
        proof
        if type(proof) is str
        else id(native if isinstance(native, HolidayCalendar) else source)
    )
    key = (identity, day.year)
    mapping = cache.pop(key, None)
    if mapping is None:
        mapping = {}
        values = (
            get_holidays(native, day.year, as_of=context.as_of)
            if isinstance(native, HolidayCalendar)
            else year_provider(day.year, as_of=context.as_of).values()
        )
        for record in values:
            mapping.setdefault(record.date, []).append(record)
    cache[key] = mapping
    if len(cache) > 128:
        cache.popitem(last=False)
    records = tuple(mapping.get(day, ()))
    from .enums import CalendarStatus

    if any(
        record.status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
        for record in records
    ):
        context.projected = True
        context.warnings.add("A queried holiday record is projected or provisional.")
    return records


def _reopened(day, view, context):
    source = getattr(view, "definition", view)
    business = getattr(source, "business_calendar", source)
    base = getattr(business, "base", business)
    if day in getattr(base, "working_days", ()):
        return True
    explain = getattr(source, "explain", None)
    if callable(explain):
        from .weekmasks import WeekMaskCalendar

        if isinstance(source, WeekMaskCalendar):
            decision = source.explain(day)
            return decision.eligible and bool(decision.applied_overrides)
    overrides = getattr(view, "effective_overrides", getattr(source, "overrides", ()))
    for override in overrides:
        assigned = getattr(
            override, "effective_date", getattr(override, "trade_date", None)
        )
        published = getattr(override, "published_at", None)
        if published is None:
            published = getattr(
                getattr(override, "provenance", None), "published_at", None
            )
        if (
            assigned == day
            and (
                context.as_of is None
                or published is not None
                and published <= context.as_of
            )
            and (
                str(getattr(override, "override_type", "")) == "reopening"
                or getattr(override, "reopen", False)
            )
        ):
            return True
    return False


def count_holidays(start, end=None, *, calendar=None, include_partial=True, **options):
    """Count unique holiday dates. Partial holidays count when records expose them.

    A closed weekday/weekend is not inferred to be a holiday. Calendars without
    record metadata supply their own is_holiday classification. Explicit working
    declarations take precedence only where the supplied calendar applies them.
    """
    if type(include_partial) is not bool:
        raise TypeError("include_partial must be a bool.")
    if calendar is None and options.get("registry") is None:
        raise TypeError(
            "Holiday counting requires an explicit holiday calendar or registry."
        )

    def holiday(day, view, context, cache):
        records = _records(day, view, context, cache)
        if any(record.is_working_day for record in records):
            return False
        method = getattr(view, "is_holiday", None)
        if callable(method):
            full = method(day)
            if type(full) is not bool:
                raise TypeError("is_holiday must return an actual bool.")
            if full:
                return True
            return (
                include_partial
                and not _reopened(day, view, context)
                and any(record.is_half_day for record in records)
            )
        from .holidays import HolidayCalendar

        if isinstance(getattr(view, "definition", view), HolidayCalendar):
            return any(not record.is_half_day or include_partial for record in records)
        raise TypeError(
            "Calendar must provide holiday records or is_holiday; closure alone is insufficient."
        )

    return _scan(
        start, end, holiday, measure="holiday_dates", calendar=calendar, **options
    )


def count_exceptional_working_days(
    start, end=None, *, calendar=None, eligibility="business", policy=None, **options
):
    """Count eligible dates carrying explicit working/reopening declarations.

    Continuous seven-day eligibility alone does not create an exceptional day.
    Declarations on already-open dates still count as published declarations.
    """

    def exceptional(day, view, context, cache):
        return _reopened(day, view, context) or any(
            record.is_working_day for record in _records(day, view, context, cache)
        )

    if calendar is None and options.get("registry") is None:
        raise TypeError(
            "Exceptional working-day counts require an explicit calendar or registry."
        )
    return _scan(
        start,
        end,
        exceptional,
        measure="exceptional_working_days",
        calendar=calendar,
        eligibility=eligibility,
        trading_policy=policy,
        **options,
    )


def _distance(counter, start, end, options, measure):
    a, b = bd._date(start), bd._date(end)
    if {"include_start", "include_end"} & options.keys():
        raise ValueError(
            "Signed distances have fixed half-open boundaries; inclusive counts use count_* functions."
        )
    result = counter(min(a, b), max(a, b), **options)
    sign = (a < b) - (a > b)
    if isinstance(result, CountResult):
        return replace(
            result,
            value=sign * result.value,
            start=a,
            end=b,
            measure=measure,
            is_signed=True,
        )
    return sign * result


def calendar_day_distance(start, end, *, return_result=False):
    return _distance(
        count_calendar_days,
        start,
        end,
        {"return_result": return_result},
        "calendar_day_distance",
    )


def business_day_distance(start, end, calendar=None, **options):
    return _distance(
        count_business_days,
        start,
        end,
        {"calendar": calendar, **options},
        "business_day_distance",
    )


def trading_day_distance(start, end, *, calendar=None, policy=None, **options):
    return _distance(
        count_trading_days,
        start,
        end,
        {"calendar": calendar, "policy": policy, **options},
        "trading_day_distance",
    )


def _bucket(ordinal, unit, week_start):
    if unit == "days":
        return ordinal - 1
    if unit == "weeks":
        return (ordinal - 1 - week_start) // 7
    day = date.fromordinal(ordinal)
    months = (day.year - 1) * 12 + day.month - 1
    return months // {"months": 1, "quarters": 3, "half_years": 6, "years": 12}[unit]


def _bucket_bounds(index, unit, week_start):
    if unit == "days":
        return index + 1, index + 2
    if unit == "weeks":
        return index * 7 + week_start + 1, (index + 1) * 7 + week_start + 1
    width = {"months": 1, "quarters": 3, "half_years": 6, "years": 12}[unit]

    def edge(month):
        if month == 9999 * 12:
            return date.max.toordinal() + 1
        year, number = divmod(month, 12)
        return date(year + 1, number + 1, 1).toordinal()

    return edge(index * width), edge((index + 1) * width)


def count_periods(
    start,
    end=None,
    period="months",
    *,
    mode="intersecting",
    week_start=0,
    include_start=True,
    include_end=False,
    return_result=False,
):
    """Count touched or wholly contained calendar buckets/explicit DateRanges.

    Calendar units are days/weeks/months/quarters/half_years/years; weeks use
    the supplied Monday=0 week_start. This is not a fractional financial accrual.
    Explicit ranges must be distinct and nonempty; overlapping ranges remain
    distinct supplied periods and are not silently merged.
    """
    a, b, lo, hi = _bounds(start, end, include_start, include_end)
    if (
        mode not in ("intersecting", "contained")
        or type(week_start) is not int
        or not 0 <= week_start <= 6
    ):
        raise ValueError("Invalid period counting mode/week_start.")
    value = 0
    if type(period) is str:
        if period not in ("days", "weeks", "months", "quarters", "half_years", "years"):
            raise ValueError("Unsupported calendar period unit.")
        if lo < hi:
            first, last = (
                _bucket(lo, period, week_start),
                _bucket(hi - 1, period, week_start),
            )
            value = last - first + 1
            if mode == "contained":
                value = max(
                    0,
                    value
                    - (lo > _bucket_bounds(first, period, week_start)[0])
                    - (hi < _bucket_bounds(last, period, week_start)[1]),
                )
    else:
        records = tuple(islice(iter(period), 100001))
        if len(records) > 100000 or any(
            not isinstance(record, DateRange) or record.is_empty() for record in records
        ):
            raise ValueError(
                "Explicit period counts require at most 100000 nonempty DateRanges."
            )
        if len(set(records)) != len(records):
            raise ValueError("Duplicate explicit period definitions.")
        for record in records:
            first, last = record.start.toordinal(), record.end.toordinal()
            value += (
                lo <= first and last <= hi
                if mode == "contained"
                else max(lo, first) < min(hi, last)
            )
    result = _plain(
        value,
        (a, b, lo, hi),
        "periods:" + (period if type(period) is str else "explicit") + ":" + mode,
        return_result,
    )
    return (
        replace(result, include_start=include_start, include_end=include_end)
        if isinstance(result, CountResult)
        else result
    )


__all__ = [
    "CountResult",
    "business_day_distance",
    "calendar_day_distance",
    "count_business_days",
    "count_calendar_days",
    "count_closed_days",
    "count_days_matching",
    "count_exceptional_working_days",
    "count_holidays",
    "count_open_days",
    "count_periods",
    "count_trading_days",
    "count_weekdays",
    "count_weekends",
    "trading_day_distance",
]
