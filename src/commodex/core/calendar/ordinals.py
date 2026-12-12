"""Contractual weekday/eligible-date ordinals with explicit missing-date policies.

Ordinals are one-based; negative n counts from period end. Standalone defaults
to rejection. skip returns None; clamp selects the last occurrence in the
requested counting direction. When an ordinal is absent, roll_forward counts
abs(n) from period start and continues AFTER the period; roll_backward counts
abs(n) from period end and continues BEFORE it. For example, the fifth Monday
of February 2027 rolls forward to 1 March or backward to 25 January.

Relative before/after operations are strictly displaced unless include_anchor
is explicitly enabled. Predicates must be deterministic and return actual bools.
Their failures and missing calendar data propagate; they are never 'no match'.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from . import business_days as bd
from .constants import WEEKDAY_TOKEN_TO_PYTHON
from .exceptions import DateOverflowError, InvalidOffsetError
from .types import DateRange, UTCTimestamp

INVALID_ORDINAL_POLICIES = frozenset(
    ("raise", "skip", "clamp", "roll_forward", "roll_backward")
)


class InvalidOrdinalError(InvalidOffsetError):
    """A requested ordinal has no qualifying occurrence in the selected period."""


class OrdinalSearchError(InvalidOrdinalError):
    """A bounded predicate search cannot establish the requested occurrence."""


def _n(value, *, positive=False):
    if type(value) is not int or value == 0 or positive and value < 0:
        raise InvalidOrdinalError(
            "Ordinals require nonzero integers; reverse helpers require positive n."
        )
    return value


def _weekday(value):
    if type(value) is str:
        value = WEEKDAY_TOKEN_TO_PYTHON.get(value.strip().lower(), value)
    if type(value) is not int or not 0 <= value <= 6:
        raise ValueError(
            "weekday must be Monday=0..Sunday=6 or a recognised weekday name."
        )
    return value


def _policy(value):
    if value not in INVALID_ORDINAL_POLICIES:
        raise ValueError("Invalid ordinal policy.")
    return value


def _date_from_ordinal(value):
    if not date.min.toordinal() <= value <= date.max.toordinal():
        raise DateOverflowError("Ordinal roll exceeds the Gregorian date domain.")
    return date.fromordinal(value)


@dataclass(frozen=True, slots=True)
class OrdinalStep:
    day: date
    eligible: bool | None
    decision: str
    calendar_id: str | None = None
    calendar_version: str | None = None

    def __post_init__(self):
        bd._date(self.day)
        if self.eligible is not None and type(self.eligible) is not bool:
            raise TypeError("Ordinal step eligibility must be bool or unavailable.")
        if type(self.decision) is not str or not self.decision:
            raise ValueError("Ordinal steps require a decision description.")
        if any(
            value is not None and type(value) is not str
            for value in (self.calendar_id, self.calendar_version)
        ):
            raise TypeError(
                "Ordinal calendar identity/version metadata requires strings."
            )


@dataclass(frozen=True, slots=True)
class OrdinalResult:
    value: date | None
    period_start: date
    period_end_inclusive: date
    n: int
    weekday: int | None
    invalid_policy: str
    method: str
    steps: tuple[OrdinalStep, ...]
    as_of: UTCTimestamp | None = None
    is_projected: bool = False
    warnings: tuple[str, ...] = ()
    trace_truncated: bool = False
    max_search_days: int | None = None

    def __post_init__(self):
        if self.value is not None:
            bd._date(self.value)
        if bd._date(self.period_start) > bd._date(self.period_end_inclusive):
            raise ValueError("Ordinal result period is reversed.")
        _n(self.n)
        if self.weekday is not None:
            _weekday(self.weekday)
        _policy(self.invalid_policy)
        if type(self.method) is not str or not self.method:
            raise ValueError("Ordinal results require a calculation method.")
        steps, warnings = tuple(self.steps), tuple(self.warnings)
        if any(not isinstance(step, OrdinalStep) for step in steps) or any(
            type(item) is not str for item in warnings
        ):
            raise TypeError("Ordinal result steps/warnings are malformed.")
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("Ordinal result as_of requires UTCTimestamp.")
        if (
            type(self.is_projected) is not bool
            or type(self.trace_truncated) is not bool
        ):
            raise TypeError("Ordinal result status flags require bools.")
        if self.max_search_days is not None and (
            type(self.max_search_days) is not int
            or not 1 <= self.max_search_days <= 365250
        ):
            raise ValueError("Ordinal result search bound must be positive.")
        object.__setattr__(self, "steps", steps)
        object.__setattr__(self, "warnings", warnings)

    def __bool__(self):
        raise TypeError(
            "Read OrdinalResult.value explicitly to retain policy/status metadata."
        )


def nth_weekday(period, weekday, n=1, *, invalid="raise", return_trace=False):
    """Constant-time weekday ordinal within a DateRange/month/quarter/year."""
    n, weekday, invalid = _n(n), _weekday(weekday), _policy(invalid)
    if type(return_trace) is not bool:
        raise TypeError("return_trace must be a bool.")
    first, last = bd._period_bounds(period)
    a = first.toordinal() + (weekday - first.weekday()) % 7
    b = last.toordinal() - (last.weekday() - weekday) % 7
    count = 0 if a > b else (b - a) // 7 + 1
    if abs(n) <= count:
        ordinal = a + (n - 1) * 7 if n > 0 else b + (n + 1) * 7
        value, reason = _date_from_ordinal(ordinal), "requested_occurrence"
    elif invalid == "raise":
        raise InvalidOrdinalError(
            f"Period contains {count} matching weekdays, fewer than ordinal {abs(n)}."
        )
    elif invalid == "skip":
        value, reason = None, "missing_occurrence_skipped"
    elif invalid == "clamp":
        if count == 0:
            raise InvalidOrdinalError(
                "Cannot clamp a period with no qualifying weekday."
            )
        value, reason = (
            _date_from_ordinal(b if n > 0 else a),
            "clamped_to_last_available_in_counting_direction",
        )
    else:
        ordinal = (
            a + (abs(n) - 1) * 7 if invalid == "roll_forward" else b - (abs(n) - 1) * 7
        )
        value, reason = _date_from_ordinal(ordinal), invalid
    if not return_trace:
        return value
    return OrdinalResult(
        value,
        first,
        last,
        n,
        weekday,
        invalid,
        "weekday_arithmetic",
        (OrdinalStep(value or (first if n > 0 else last), value is not None, reason),),
    )


def first_weekday_of_month(year, month=None, weekday=0, **policy):
    return nth_weekday(bd._month(year, month), weekday, 1, **policy)


def last_weekday_of_month(year, month=None, weekday=0, **policy):
    return nth_weekday(bd._month(year, month), weekday, -1, **policy)


def nth_weekday_of_month(year, month=None, weekday=0, n=1, **policy):
    return nth_weekday(bd._month(year, month), weekday, n, **policy)


def nth_last_weekday_of_month(year, month=None, weekday=0, n=1, **policy):
    return nth_weekday(bd._month(year, month), weekday, -_n(n, positive=True), **policy)


def first_weekday_of_quarter(year, quarter=None, weekday=0, **policy):
    return nth_weekday(bd._quarter(year, quarter), weekday, 1, **policy)


def last_weekday_of_quarter(year, quarter=None, weekday=0, **policy):
    return nth_weekday(bd._quarter(year, quarter), weekday, -1, **policy)


def nth_weekday_of_quarter(year, quarter=None, weekday=0, n=1, **policy):
    return nth_weekday(bd._quarter(year, quarter), weekday, n, **policy)


def first_weekday_of_year(year, weekday=0, **policy):
    return nth_weekday(bd._year(year), weekday, 1, **policy)


def last_weekday_of_year(year, weekday=0, **policy):
    return nth_weekday(bd._year(year), weekday, -1, **policy)


def nth_weekday_of_year(year, weekday=0, n=1, **policy):
    return nth_weekday(bd._year(year), weekday, n, **policy)


def weekday_occurrence_in_month(value, weekday=None):
    value = bd._date(value)
    if weekday is not None and value.weekday() != _weekday(weekday):
        raise InvalidOrdinalError("Date does not match the specified weekday.")
    return (value.day - 1) // 7 + 1


def weekday_occurrence_in_year(value, weekday=None):
    value = bd._date(value)
    if weekday is not None and value.weekday() != _weekday(weekday):
        raise InvalidOrdinalError("Date does not match the specified weekday.")
    first = first_weekday_of_year(value.year, value.weekday())
    return (value - first).days // 7 + 1


def count_weekday_occurrences(
    start, end=None, weekday=0, *, include_start=True, include_end=None
):
    """Count in [start,end) for date pairs/DateRange, or a complete named period.

    An explicit include_end overrides the default: date ranges are exclusive;
    YearMonth, YearQuarter and integer-year periods include their final date.
    """
    weekday = _weekday(weekday)
    if isinstance(start, DateRange):
        if end is not None:
            raise TypeError("DateRange already supplies both endpoints.")
        first, last, default_end = start.start, start.end, False
    elif type(start) is date:
        first, last, default_end = bd._date(start), bd._date(end), False
    else:
        if end is not None:
            raise TypeError("Named periods already supply their endpoint.")
        first, last = bd._period_bounds(start)
        default_end = True
    include_end = default_end if include_end is None else include_end
    if type(include_start) is not bool or type(include_end) is not bool or first > last:
        raise ValueError("Date bounds and endpoint inclusion flags are invalid.")
    a, b = first.toordinal() + (not include_start), last.toordinal() - (not include_end)
    candidate = a + (weekday - (a - 1) % 7) % 7  # Gregorian ordinal 1 was Monday.
    return 0 if candidate > b else (b - candidate) // 7 + 1


def weekday_after(anchor, weekday, n=1, *, include_anchor=False):
    anchor, weekday, n = bd._date(anchor), _weekday(weekday), _n(n, positive=True)
    if type(include_anchor) is not bool:
        raise TypeError("include_anchor must be a bool.")
    offset = (weekday - anchor.weekday()) % 7
    offset = 7 if offset == 0 and not include_anchor else offset
    return _date_from_ordinal(anchor.toordinal() + offset + (n - 1) * 7)


def weekday_before(anchor, weekday, n=1, *, include_anchor=False):
    anchor, weekday, n = bd._date(anchor), _weekday(weekday), _n(n, positive=True)
    if type(include_anchor) is not bool:
        raise TypeError("include_anchor must be a bool.")
    offset = (anchor.weekday() - weekday) % 7
    offset = 7 if offset == 0 and not include_anchor else offset
    return _date_from_ordinal(anchor.toordinal() - offset - (n - 1) * 7)


def nth_business_day_before(anchor, n, calendar=None, **options):
    return bd.subtract_business_days(anchor, _n(n, positive=True), calendar, **options)


def nth_business_day_after(anchor, n, calendar=None, **options):
    return bd.add_business_days(anchor, _n(n, positive=True), calendar, **options)


def nth_trading_day_before(anchor, n, calendar, **options):
    from .trading_days import subtract_trading_days

    return subtract_trading_days(anchor, _n(n, positive=True), calendar, **options)


def nth_trading_day_after(anchor, n, calendar, **options):
    from .trading_days import add_trading_days

    return add_trading_days(anchor, _n(n, positive=True), calendar, **options)


def nth_eligible_day(
    period,
    n,
    predicate=None,
    *,
    weekday=None,
    calendar=None,
    eligibility=None,
    invalid="raise",
    return_trace=False,
    max_search_days=366,
    **calendar_context,
):
    """Nth date satisfying the weekday, calendar and predicate intersection.

    Each scan (original period and optional spill) inspects at most
    max_search_days calendar dates. Exhaustion raises even under skip/clamp:
    a search limit is not evidence that the full period has no occurrence.
    With no calendar, eligibility defaults to all Gregorian dates. With a
    calendar it defaults to business eligibility; trading must be explicit.
    Calendar registry/as_of/version options use the adjustment context resolver.
    """
    from .adjustments import _Context

    n, invalid = _n(n), _policy(invalid)
    weekday = None if weekday is None else _weekday(weekday)
    if (
        predicate is not None
        and not callable(predicate)
        or type(return_trace) is not bool
    ):
        raise TypeError("Supply a callable predicate and boolean return_trace.")
    if type(max_search_days) is not int or not 1 <= max_search_days <= 365250:
        raise ValueError("max_search_days must lie in 1..365250.")
    first, last = bd._period_bounds(period)
    eligibility = (
        (
            "business"
            if calendar is not None or calendar_context.get("registry") is not None
            else "calendar"
        )
        if eligibility is None
        else eligibility
    )
    if eligibility not in ("calendar", "business", "trading"):
        raise ValueError("Eligibility must be calendar/business/trading.")
    if eligibility == "calendar" and (
        calendar is not None or calendar_context.get("registry") is not None
    ):
        raise ValueError(
            "Calendar eligibility does not consume a business/trading calendar."
        )
    edge = first if n > 0 else last
    context = _Context(
        edge,
        calendar=calendar,
        eligibility="business" if eligibility == "calendar" else eligibility,
        max_search_days=min(365250, 2 * max_search_days),
        **calendar_context,
    )
    found = []

    def qualifies(day):
        if weekday is not None and day.weekday() != weekday:
            context.note(day, False, "weekday_mismatch")
            return False
        if eligibility != "calendar" and not context.eligible(day):
            return False
        accepted = True if predicate is None else predicate(day)
        if type(accepted) is not bool:
            raise TypeError("Eligibility predicates must return actual bools.")
        context.note(
            day, accepted, "predicate_match" if accepted else "predicate_mismatch"
        )
        return accepted

    def scan(start, stop, direction, needed):
        for inspected, ordinal in enumerate(range(start, stop + direction, direction)):
            if inspected >= max_search_days:
                raise OrdinalSearchError(
                    "Ordinal search reached max_search_days before proving the result."
                )
            day = _date_from_ordinal(ordinal)
            if qualifies(day):
                found.append(day)
                needed -= 1
                if needed == 0:
                    return day
        return None

    direction = 1 if n > 0 else -1
    value = scan(
        edge.toordinal(), (last if n > 0 else first).toordinal(), direction, abs(n)
    )
    if value is None:
        if invalid == "raise":
            raise InvalidOrdinalError(
                f"Period has fewer than {abs(n)} qualifying dates."
            )
        if invalid == "clamp":
            if not found:
                raise InvalidOrdinalError(
                    "Cannot clamp a period with no qualifying date."
                )
            value = found[-1]
        elif invalid in ("roll_forward", "roll_backward"):
            remaining = abs(n) - len(found)
            direction = 1 if invalid == "roll_forward" else -1
            start = (last if direction > 0 else first).toordinal() + direction
            stop = start + direction * (max_search_days - 1)
            value = scan(start, stop, direction, remaining)
            if value is None:
                raise OrdinalSearchError(
                    "No qualifying rolled ordinal found within the search limit."
                )
        context.note(value or edge, None, "missing_ordinal_policy:" + invalid)
    policy = calendar_context.get("trading_policy")
    return_result = calendar_context.get("_return_result", False)
    metadata = (
        policy is not None
        and (policy.allow_projected or policy.missing_data != "raise")
        or context.projected
        or bool(context.warnings)
    )
    if not return_trace and not return_result and not metadata:
        return value
    steps = tuple(
        OrdinalStep(
            step.date,
            step.eligible,
            step.decision,
            step.calendar_id,
            step.calendar_version,
        )
        for step in context.steps
    )
    return OrdinalResult(
        value,
        first,
        last,
        n,
        weekday,
        invalid,
        "eligible_predicate",
        steps,
        context.as_of,
        context.projected,
        tuple(sorted(context.warnings)),
        context.truncated,
        max_search_days,
    )


def nth_business_day(period, n, calendar=None, *, return_result=False, **options):
    if type(return_result) is not bool:
        raise TypeError("return_result must be a bool.")
    return nth_eligible_day(
        period,
        n,
        calendar=calendar,
        eligibility="business",
        return_trace=options.pop("return_trace", False) or return_result,
        **options,
    )


def nth_trading_day(period, n, calendar=None, *, return_result=False, **options):
    if type(return_result) is not bool:
        raise TypeError("return_result must be a bool.")
    return nth_eligible_day(
        period,
        n,
        calendar=calendar,
        eligibility="trading",
        return_trace=options.pop("return_trace", False) or return_result,
        **options,
    )


def conditional_weekday_ordinal(
    period,
    weekday,
    n=1,
    *,
    calendar=None,
    if_closed="raise",
    adjustment="preceding",
    invalid="raise",
    return_trace=False,
    return_result=False,
    **options,
):
    """Compute the weekday ordinal FIRST, then apply an explicit holiday policy.

    This differs from counting the nth non-holiday weekday. if_closed is
    raise/skip/adjust; adjustment selects the ordinary adjustment algorithm.
    """
    from .adjustments import _Context, adjust_business_date

    if if_closed not in ("raise", "skip", "adjust"):
        raise ValueError("if_closed must be raise/skip/adjust.")
    if (
        type(return_trace) is not bool
        or type(return_result) is not bool
        or "eligibility" in options
    ):
        raise ValueError(
            "Conditional holiday ordinals use business eligibility and boolean trace flags."
        )
    want_trace = return_trace or return_result
    original = nth_weekday(period, weekday, n, invalid=invalid, return_trace=True)
    value = original.value
    if value is None:
        return original if want_trace else None
    context = _Context(value, calendar=calendar, **options)
    trace = None
    if not context.eligible(value):
        if if_closed == "raise":
            raise InvalidOrdinalError(
                "The requested weekday occurrence is a non-business date."
            )
        if if_closed == "skip":
            context.note(value, False, "non_business_occurrence_skipped")
            value = None
        else:
            context.note(value, False, "closed_date_adjustment:" + str(adjustment))
            trace = adjust_business_date(
                value, adjustment, calendar=calendar, return_trace=True, **options
            )
            value = trace.value
    is_projected = context.projected or (trace is not None and trace.is_projected)
    warnings = tuple(
        sorted(
            set(context.warnings) | (set() if trace is None else set(trace.warnings))
        )
    )
    if not want_trace and not is_projected and not warnings:
        return value
    tested = tuple(
        OrdinalStep(
            step.date,
            step.eligible,
            step.decision,
            step.calendar_id,
            step.calendar_version,
        )
        for step in (*context.steps, *(() if trace is None else trace.steps))
    )
    return OrdinalResult(
        value,
        original.period_start,
        original.period_end_inclusive,
        n,
        original.weekday,
        invalid,
        "conditional_weekday",
        (*original.steps, *tested),
        context.as_of,
        is_projected,
        warnings,
        context.truncated or trace is not None and trace.trace_truncated,
        context.limit,
    )


__all__ = [
    "INVALID_ORDINAL_POLICIES",
    "InvalidOrdinalError",
    "OrdinalResult",
    "OrdinalSearchError",
    "OrdinalStep",
    "conditional_weekday_ordinal",
    "count_weekday_occurrences",
    "first_weekday_of_month",
    "first_weekday_of_quarter",
    "first_weekday_of_year",
    "last_weekday_of_month",
    "last_weekday_of_quarter",
    "last_weekday_of_year",
    "nth_business_day",
    "nth_business_day_after",
    "nth_business_day_before",
    "nth_eligible_day",
    "nth_last_weekday_of_month",
    "nth_trading_day",
    "nth_trading_day_after",
    "nth_trading_day_before",
    "nth_weekday",
    "nth_weekday_of_month",
    "nth_weekday_of_quarter",
    "nth_weekday_of_year",
    "weekday_after",
    "weekday_before",
    "weekday_occurrence_in_month",
    "weekday_occurrence_in_year",
]
