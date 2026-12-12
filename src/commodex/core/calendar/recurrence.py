"""Bounded Gregorian recurrence and boundary schedules, without financial conventions.

Boundary schedules include both start and end. Event helpers (nth-weekday,
business/trading daily and irregular dates) return only actual events in the
closed query window. Monthly grids always refer to the original anchor.
ScheduleDate.is_stub describes the period ENDING at that date; index zero has
no preceding period. Adjustments never feed back into recurrence generation.
Both directions return chronological dates; backward generation chooses an
end-relative anchor rather than reversing a forward-generated date sequence.
This is a contractual date engine, not an implementation of the RFC 5545 grammar.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from itertools import islice, pairwise
from types import MappingProxyType
from typing import ClassVar

from . import business_days as bd
from . import calendar_days as cd
from . import date_rules as dr
from .exceptions import DateOverflowError, InvalidOffsetError, NoBusinessDayError
from .types import DateRange, UTCTimestamp, YearMonth


def _bounded(values, maximum):
    result = tuple(islice(iter(values), maximum + 1))
    if len(result) > maximum:
        raise ValueError("Recurrence input exceeds its resource limit.")
    return result


def _positive(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


class Recurrence:
    """Marker for immutable, locally defined recurrence specifications."""


@dataclass(frozen=True, slots=True)
class FixedIntervalRecurrence(Recurrence):
    interval: int = 1
    unit: str = "days"

    def __post_init__(self):
        _positive(self.interval, "interval")
        if self.unit not in (
            "days",
            "weeks",
            "months",
            "business_days",
            "trading_days",
        ):
            raise ValueError("Unsupported recurrence interval unit.")


@dataclass(frozen=True, slots=True)
class WeeklyRecurrence(FixedIntervalRecurrence):
    unit: str = field(default="weeks", init=False)


@dataclass(frozen=True, slots=True)
class MonthlyRecurrence(Recurrence):
    interval: int = 1
    invalid_date: str = "clamp"
    end_of_month: str = "clamp"
    month_multiplier: ClassVar[int] = 1
    allows_date_roll: ClassVar[bool] = True

    def __post_init__(self):
        _positive(self.interval, "interval")
        allowed = (
            ("raise", "skip", "clamp", "roll_forward")
            if self.allows_date_roll
            else ("raise", "skip", "clamp")
        )
        if self.invalid_date not in allowed or self.end_of_month not in (
            "clamp",
            "preserve",
            "reject",
        ):
            raise ValueError("Invalid recurring-date/month-end policy.")
        if self.invalid_date == "roll_forward" and self.end_of_month == "reject":
            raise ValueError(
                "Roll-forward and reject are conflicting missing-date policies."
            )


@dataclass(frozen=True, slots=True)
class QuarterlyRecurrence(MonthlyRecurrence):
    month_multiplier: ClassVar[int] = 3


@dataclass(frozen=True, slots=True)
class AnnualRecurrence(MonthlyRecurrence):
    invalid_date: str = "raise"
    month_multiplier: ClassVar[int] = 12


@dataclass(frozen=True, slots=True)
class NthWeekdayRecurrence(MonthlyRecurrence):
    weekday: int = 0
    n: int = 1
    invalid_date: str = "skip"
    allows_date_roll: ClassVar[bool] = False

    def __post_init__(self):
        MonthlyRecurrence.__post_init__(self)
        dr.NthWeekdayRule(self.weekday, self.n)


@dataclass(frozen=True, slots=True)
class LastWeekdayRecurrence(NthWeekdayRecurrence):
    n: int = field(default=-1, init=False)


@dataclass(frozen=True, slots=True)
class NthBusinessDayRecurrence(MonthlyRecurrence):
    n: int = 1
    invalid_date: str = "raise"
    allows_date_roll: ClassVar[bool] = False

    def __post_init__(self):
        MonthlyRecurrence.__post_init__(self)
        if type(self.n) is not int or self.n == 0:
            raise ValueError("Business/trading ordinals are nonzero signed integers.")


@dataclass(frozen=True, slots=True)
class LastBusinessDayRecurrence(NthBusinessDayRecurrence):
    n: int = field(default=-1, init=False)


@dataclass(frozen=True, slots=True)
class NthTradingDayRecurrence(NthBusinessDayRecurrence):
    pass


@dataclass(frozen=True, slots=True)
class LastTradingDayRecurrence(NthTradingDayRecurrence):
    n: int = field(default=-1, init=False)


@dataclass(frozen=True, slots=True)
class EndOfMonthRecurrence(MonthlyRecurrence):
    pass


@dataclass(frozen=True, slots=True)
class CustomDateRecurrence(Recurrence):
    dates: tuple[date, ...] = ()
    rule: dr.Rule | None = None
    base: Recurrence = field(default_factory=MonthlyRecurrence)
    max_displacement_days: int = 0

    def __post_init__(self):
        values = _bounded(self.dates, 100000)
        if (
            len(values) > 100000
            or any(type(day) is not date for day in values)
            or values != tuple(sorted(set(values)))
        ):
            raise ValueError(
                "Irregular dates must be sorted, unique exact dates (at most 100000)."
            )
        if self.rule is not None and (values or not isinstance(self.rule, dr.Rule)):
            raise TypeError("Supply explicit irregular dates or one declarative Rule.")
        if not isinstance(self.base, Recurrence):
            raise TypeError("Rule-driven recurrence requires a recurrence base.")
        if (
            type(self.max_displacement_days) is not int
            or not 0 <= self.max_displacement_days <= 365250
        ):
            raise ValueError("Rule displacement bound must lie in 0..365250 days.")
        object.__setattr__(self, "dates", values)


@dataclass(frozen=True, slots=True)
class CompositeRecurrence(Recurrence):
    rules: tuple[Recurrence, ...]
    operation: str = "union"

    def __post_init__(self):
        object.__setattr__(self, "rules", _bounded(self.rules, 128))
        if (
            not self.rules
            or len(self.rules) > 128
            or any(not isinstance(rule, Recurrence) for rule in self.rules)
        ):
            raise ValueError(
                "Composite recurrence requires 1..128 recurrence operands."
            )
        if self.operation not in (
            "union",
            "intersection",
            "difference",
            "symmetric_difference",
        ):
            raise ValueError("Unsupported recurrence set operation.")
        if (
            self.operation in ("difference", "symmetric_difference")
            and len(self.rules) != 2
        ):
            raise ValueError("Difference operations require exactly two operands.")


@dataclass(frozen=True, slots=True)
class ConditionalRecurrence(Recurrence):
    rule: Recurrence
    condition: dr.RuleCondition
    otherwise: Recurrence | None = None

    def __post_init__(self):
        if not isinstance(self.rule, Recurrence) or not isinstance(
            self.condition, dr.RuleCondition
        ):
            raise TypeError(
                "Conditional recurrence requires a recurrence and declarative RuleCondition."
            )
        if self.otherwise is not None and not isinstance(self.otherwise, Recurrence):
            raise TypeError("otherwise must be a recurrence.")


@dataclass(frozen=True, slots=True)
class ScheduleDate:
    unadjusted_date: date
    adjusted_date: date
    period_index: int
    is_regular: bool
    is_stub: bool
    calendar_id: str
    calendar_version: str

    def __post_init__(self):
        bd._date(self.unadjusted_date)
        bd._date(self.adjusted_date)
        if type(self.period_index) is not int or self.period_index < 0:
            raise ValueError("period_index must be a nonnegative integer.")
        if any(type(flag) is not bool for flag in (self.is_regular, self.is_stub)):
            raise TypeError("Schedule regular/stub flags must be bools.")
        if self.is_regular and self.is_stub or self.period_index == 0 and self.is_stub:
            raise ValueError(
                "Regular/stub flags disagree with schedule period semantics."
            )
        if type(self.calendar_id) is not str or type(self.calendar_version) is not str:
            raise TypeError(
                "Calendar identity fields are strings; empty means unavailable."
            )


@dataclass(frozen=True, slots=True)
class GeneratedSchedule:
    dates: tuple[ScheduleDate, ...]
    recurrence: Recurrence
    direction: str
    stub: str | None
    as_of: UTCTimestamp | None
    is_projected: bool
    warnings: tuple[str, ...]
    adjustment_traces: tuple = ()

    def __post_init__(self):
        records = _bounded(self.dates, 1000000)
        if any(
            not isinstance(item, ScheduleDate) or item.period_index != index
            for index, item in enumerate(records)
        ):
            raise ValueError("Schedule records require consecutive period indexes.")
        if any(
            a.unadjusted_date >= b.unadjusted_date or a.adjusted_date > b.adjusted_date
            for a, b in pairwise(records)
        ):
            raise ValueError("Schedule dates must preserve chronological order.")
        if not isinstance(self.recurrence, Recurrence) or self.direction not in (
            "forward",
            "backward",
        ):
            raise ValueError("Invalid generated schedule recurrence/direction.")
        if (
            self.as_of is not None
            and not isinstance(self.as_of, UTCTimestamp)
            or type(self.is_projected) is not bool
        ):
            raise TypeError(
                "Schedule as_of requires UTCTimestamp and projection status requires bool."
            )
        traces = tuple(self.adjustment_traces)
        if traces and len(traces) != len(records):
            raise ValueError("Adjustment traces must match schedule dates.")
        warnings = tuple(self.warnings)
        if any(type(warning) is not str for warning in warnings):
            raise TypeError("Schedule warnings must be strings.")
        object.__setattr__(self, "dates", records)
        object.__setattr__(self, "warnings", warnings)
        object.__setattr__(self, "adjustment_traces", traces)

    @property
    def unadjusted_dates(self):
        return tuple(item.unadjusted_date for item in self.dates)

    @property
    def adjusted_dates(self):
        return tuple(item.adjusted_date for item in self.dates)

    @property
    def periods(self):
        return tuple(
            DateRange(a, b)
            for a, b in zip(self.adjusted_dates, self.adjusted_dates[1:])
        )


class _Environment:
    def __init__(
        self, calendar, rule_context, as_of, trading_policy, max_dates, max_iterations
    ):
        _positive(max_dates, "max_dates")
        _positive(max_iterations, "max_iterations")
        if max_dates > 1000000 or max_iterations > 5000000:
            raise ValueError("Schedule resource limits exceed supported bounds.")
        cutoff = (
            as_of
            if as_of is None or isinstance(as_of, UTCTimestamp)
            else UTCTimestamp(as_of)
        )
        if rule_context is not None and not isinstance(rule_context, dr.RuleContext):
            raise TypeError("Expected RuleContext.")
        context = (
            dr.RuleContext(calendar=calendar, as_of=cutoff)
            if rule_context is None
            else rule_context
        )
        if (
            calendar is not None
            and context.calendar is not None
            and calendar is not context.calendar
        ):
            raise ValueError("Calendar and rule context disagree.")
        if cutoff is not None and context.as_of is not None and cutoff != context.as_of:
            raise ValueError("Schedule and rule-context publication cutoffs disagree.")
        self.as_of = cutoff or context.as_of
        self.calendar = calendar if calendar is not None else context.calendar
        pinned = getattr(self.calendar, "as_of", None)
        pinned = (
            pinned
            if pinned is None or isinstance(pinned, UTCTimestamp)
            else UTCTimestamp(pinned)
        )
        if pinned is not None and self.as_of is not None and pinned != self.as_of:
            raise ValueError(
                "Calendar snapshot and recurrence publication cutoffs disagree."
            )
        self.as_of = pinned if self.as_of is None else self.as_of
        if self.as_of is not None:
            from .types import CalendarDefinition

            if isinstance(self.calendar, CalendarDefinition):
                self.calendar = self.calendar.snapshot(self.as_of)
            elif callable(getattr(self.calendar, "_at", None)):
                self.calendar = self.calendar._at(self.as_of)
        self.context = replace(context, calendar=self.calendar, as_of=self.as_of)
        if context.extensions is not None:
            extensions = dr.RuleRegistry()
            extensions._handlers = MappingProxyType(dict(context.extensions._handlers))
            self.context = replace(self.context, extensions=extensions)
        from .trading_days import TradingDayPolicy

        if trading_policy is not None and not isinstance(
            trading_policy, TradingDayPolicy
        ):
            raise TypeError("Expected TradingDayPolicy.")
        self.trading_policy = trading_policy
        self.max_dates, self.max_iterations, self.iterations = (
            max_dates,
            max_iterations,
            0,
        )
        self.active, self.projected, self.warnings = set(), False, set()

    def tick(self):
        self.iterations += 1
        if self.iterations > self.max_iterations:
            raise ValueError("Recurrence iteration limit exceeded.")

    def accept_trading(self, result):
        self.projected = self.projected or result.is_projected
        self.warnings.update(result.warnings)
        return result.value

    def require_calendar(self):
        if self.calendar is None:
            raise TypeError(
                "Business/trading recurrence requires an explicit calendar."
            )
        return self.calendar


_FREQUENCIES = {
    "daily": FixedIntervalRecurrence(),
    "business_daily": FixedIntervalRecurrence(unit="business_days"),
    "trading_daily": FixedIntervalRecurrence(unit="trading_days"),
    "weekly": WeeklyRecurrence(),
    "fortnightly": WeeklyRecurrence(2),
    "monthly": MonthlyRecurrence(),
    "every_two_months": MonthlyRecurrence(2),
    "quarterly": QuarterlyRecurrence(),
    "every_four_months": MonthlyRecurrence(4),
    "semi_annually": MonthlyRecurrence(6),
    "annually": AnnualRecurrence(),
}


def _coerce(rule):
    if type(rule) is str:
        rule = rule.strip().lower().replace("-", "_").replace(" ", "_")
        if rule not in _FREQUENCIES:
            raise ValueError(
                "Unknown recurrence frequency; custom intervals use FixedIntervalRecurrence."
            )
        rule = _FREQUENCIES[rule]
    if not isinstance(rule, Recurrence):
        raise TypeError(
            "Expected an immutable recurrence specification or supported frequency name."
        )
    return rule


def _point(rule, anchor, index, env):
    if isinstance(rule, FixedIntervalRecurrence):
        count = index * rule.interval
        if rule.unit == "months":
            return cd.add_months(anchor, count)
        return cd.add_days(anchor, count * (7 if rule.unit == "weeks" else 1))
    months = index * rule.interval * rule.month_multiplier
    month = cd.add_months(anchor.replace(day=1), months)
    try:
        if isinstance(rule, NthWeekdayRecurrence):
            return dr.NthWeekdayRule(rule.weekday, rule.n).evaluate(month)
        if isinstance(rule, NthTradingDayRecurrence):
            from .trading_days import nth_trading_day

            return env.accept_trading(
                nth_trading_day(
                    YearMonth(month.year, month.month),
                    rule.n,
                    env.require_calendar(),
                    policy=env.trading_policy,
                    as_of=env.as_of,
                    return_result=True,
                )
            )
        if isinstance(rule, NthBusinessDayRecurrence):
            return bd.nth_business_day(
                YearMonth(month.year, month.month), rule.n, env.require_calendar()
            )
        if isinstance(rule, EndOfMonthRecurrence):
            return cd.end_of_month(month)
        if rule.invalid_date == "roll_forward" and not (
            rule.end_of_month == "preserve" and cd.is_month_end(anchor)
        ):
            clamped = cd.add_months(anchor, months)
            return cd.add_days(
                clamped, max(0, anchor.day - cd.get_days_in_month(month))
            )
        policy = (
            "preserve"
            if rule.end_of_month == "preserve" and cd.is_month_end(anchor)
            else "reject"
            if rule.invalid_date in ("raise", "skip")
            else rule.end_of_month
        )
        return cd.add_months(anchor, months, end_of_month=policy)
    except (dr.InvalidRuleDateError, InvalidOffsetError, NoBusinessDayError):
        if rule.invalid_date == "skip":
            return None
        if rule.invalid_date != "clamp" or not isinstance(
            rule, (NthWeekdayRecurrence, NthBusinessDayRecurrence)
        ):
            raise
        if isinstance(rule, NthWeekdayRecurrence):
            return dr.NthWeekdayRule(rule.weekday, -1 if rule.n > 0 else 1).evaluate(
                month
            )
        if isinstance(rule, NthTradingDayRecurrence):
            from .trading_days import nth_trading_day

            return env.accept_trading(
                nth_trading_day(
                    YearMonth(month.year, month.month),
                    -1 if rule.n > 0 else 1,
                    env.require_calendar(),
                    policy=env.trading_policy,
                    as_of=env.as_of,
                    return_result=True,
                )
            )
        return bd.nth_business_day(
            YearMonth(month.year, month.month),
            -1 if rule.n > 0 else 1,
            env.require_calendar(),
        )


def _events(rule, start, end, anchor, direction, env, depth=0):
    if depth > 64 or id(rule) in env.active:
        raise ValueError("Recursive or excessively deep recurrence graph.")
    env.active.add(id(rule))
    try:
        if isinstance(rule, CustomDateRecurrence):
            if rule.rule is None:
                result = set()
                for day in rule.dates:
                    env.tick()
                    if day > end:
                        break
                    if start <= day:
                        result.add(day)
                        if len(result) > env.max_dates:
                            raise ValueError("Irregular schedule exceeds max_dates.")
                return result
            lo = cd.add_days(start, -rule.max_displacement_days, overflow="clamp")
            hi = cd.add_days(end, rule.max_displacement_days, overflow="clamp")
            bases = _events(rule.base, lo, hi, anchor, 1, env, depth + 1) | _events(
                rule.base, lo, hi, anchor, -1, env, depth + 1
            )
            result = set()
            for base in sorted(bases):
                env.tick()
                value = rule.rule.evaluate(base, context=env.context)
                if value is None:
                    continue
                value = bd._date(value)
                if abs((value - base).days) > rule.max_displacement_days:
                    raise ValueError(
                        "Rule result exceeds its declared recurrence displacement bound."
                    )
                if start <= value <= end:
                    result.add(value)
            return result
        if isinstance(rule, CompositeRecurrence):
            operands = [
                _events(child, start, end, anchor, direction, env, depth + 1)
                for child in rule.rules
            ]
            result = operands[0]
            for operand in operands[1:]:
                result = {
                    "union": set.union,
                    "intersection": set.intersection,
                    "difference": set.difference,
                    "symmetric_difference": set.symmetric_difference,
                }[rule.operation](result, operand)
                if len(result) > env.max_dates:
                    raise ValueError("Composite schedule exceeds max_dates.")
            return result
        if isinstance(rule, ConditionalRecurrence):
            evaluator = dr._Evaluation(env.context)
            evaluator.anchor, evaluator.effective_date = anchor, anchor
            dependencies = (
                (rule.condition.name,)
                if rule.condition.kind in ("event_before", "event_after")
                else ()
            )
            evaluator.events_from(env.context.events, dependencies)
            yes = _events(rule.rule, start, end, anchor, direction, env, depth + 1)
            no = (
                set()
                if rule.otherwise is None
                else _events(
                    rule.otherwise, start, end, anchor, direction, env, depth + 1
                )
            )

            def matches(day):
                env.tick()
                return rule.condition.matches(evaluator, day)

            return {day for day in yes if matches(day)} | {
                day for day in no if not matches(day)
            }
        if not isinstance(rule, (FixedIntervalRecurrence, MonthlyRecurrence)):
            raise TypeError(
                "Unsupported recurrence implementation; use declarative CustomDateRecurrence."
            )
        if isinstance(rule, FixedIntervalRecurrence) and rule.unit in (
            "business_days",
            "trading_days",
        ):
            if rule.unit == "business_days":
                engine = bd._Engine(env.require_calendar())
                eligible = engine.eligible
            else:
                from .trading_days import _Eligibility

                engine = _Eligibility(
                    env.require_calendar(), env.trading_policy, env.as_of
                )
                eligible = engine.is_business_day
            if not eligible(anchor):
                raise InvalidOffsetError(
                    "Business/trading recurrence requires an eligible regular anchor."
                )
            boundary = end if direction > 0 else start
            result, ordinal_index = set(), 0
            for ordinal in range(
                anchor.toordinal(), boundary.toordinal() + direction, direction
            ):
                env.tick()
                day = date.fromordinal(ordinal)
                if eligible(day):
                    if ordinal_index % rule.interval == 0 and start <= day <= end:
                        result.add(day)
                        if len(result) > env.max_dates:
                            raise ValueError("Schedule exceeds max_dates.")
                    ordinal_index += 1
            if rule.unit == "trading_days":
                env.projected = env.projected or engine.is_projected
                env.warnings.update(engine._warnings)
            return result
        result, index = set(), 0
        while True:
            env.tick()
            # Monthly pattern results can lie before/after their anchor day;
            # their containing month establishes safe termination even on skips.
            monthly = (
                isinstance(rule, MonthlyRecurrence)
                or isinstance(rule, FixedIntervalRecurrence)
                and rule.unit == "months"
            )
            try:
                if monthly:
                    width = rule.interval * getattr(rule, "month_multiplier", 1)
                    bucket = cd.add_months(
                        anchor.replace(day=1), index * direction * width
                    )
                    bucket_index = (bucket.year - 1) * 12 + bucket.month - 1
                    first_bucket = (start.year - 1) * 12 + start.month - 1
                    if getattr(rule, "invalid_date", None) == "roll_forward":
                        first_bucket -= 1  # A preceding bucket can roll into the query's first month.
                    if (
                        direction > 0
                        and (bucket.year, bucket.month) > (end.year, end.month)
                        or direction < 0
                        and bucket_index < first_bucket
                    ):
                        break
                value = _point(rule, anchor, index * direction, env)
            except DateOverflowError:
                break  # The next anchored point is outside Python's date domain.
            if value is not None:
                if not monthly and (
                    direction > 0 and value > end or direction < 0 and value < start
                ):
                    break
                if start <= value <= end:
                    result.add(value)
                    if len(result) > env.max_dates:
                        raise ValueError("Schedule exceeds max_dates.")
            index += 1
        return result
    finally:
        env.active.remove(id(rule))


def _stub_dates(start, end, rule, direction, stub, first, last, env):
    allowed = (
        "none",
        "short_initial",
        "long_initial",
        "short_final",
        "long_final",
        "explicit_initial",
        "explicit_final",
        "dual",
    )
    if stub not in allowed:
        raise ValueError("Unsupported stub policy.")
    if (
        first is not None
        and not start < bd._date(first) < end
        or last is not None
        and not start < bd._date(last) < end
    ):
        raise ValueError(
            "Explicit regular boundaries must lie strictly inside the schedule."
        )
    if stub == "dual" and (first is None or last is None or first > last):
        raise ValueError(
            "Dual stubs require ordered first_regular_date and last_regular_date."
        )
    if (
        stub == "explicit_initial"
        and (first is None or last is not None)
        or stub == "explicit_final"
        and (last is None or first is not None)
    ):
        raise ValueError(
            "Supply exactly the regular boundary required by the explicit stub policy."
        )
    if stub not in ("dual", "explicit_initial", "explicit_final") and (
        first is not None or last is not None
    ):
        raise ValueError(
            "Explicit regular boundaries require an explicit or dual stub policy."
        )
    if stub in ("short_initial", "long_initial", "explicit_final"):
        anchor, sign = last or end, -1
    elif stub in ("short_final", "long_final", "explicit_initial", "dual"):
        anchor, sign = first or start, 1
    else:
        anchor, sign = (start, 1) if direction == "forward" else (end, -1)
    lo, hi = first or start, last or end
    regular = sorted(_events(rule, lo, hi, anchor, sign, env))
    if stub == "none" and (start not in regular or end not in regular):
        raise ValueError("No-stub schedules require exact boundary alignment.")
    if stub.endswith("final") and stub != "explicit_final" and start not in regular:
        raise ValueError("A final stub requires an aligned initial boundary.")
    if stub.endswith("initial") and stub != "explicit_initial" and end not in regular:
        raise ValueError("An initial stub requires an aligned final boundary.")
    if (
        stub in ("explicit_initial", "dual")
        and first not in regular
        or stub in ("explicit_final", "dual")
        and last not in regular
    ):
        raise ValueError(
            "Explicit regular boundary does not belong to the recurrence grid."
        )
    if (
        stub == "explicit_initial"
        and end not in regular
        or stub == "explicit_final"
        and start not in regular
    ):
        raise ValueError("The boundary opposite an explicit stub must align exactly.")
    dates = sorted({start, end, *regular})
    if stub == "long_initial" and start not in regular:
        if len(dates) < 3:
            raise ValueError("A long initial stub requires an adjacent regular period.")
        dates.pop(1)
    if stub == "long_final" and end not in regular:
        if len(dates) < 3:
            raise ValueError("A long final stub requires an adjacent regular period.")
        dates.pop(-2)
    return dates, regular


def _adjust(
    values,
    regular,
    env,
    rule,
    direction,
    stub,
    adjustment,
    adjustment_options,
    collisions,
):
    from .adjustments import _snapshot_options, adjust_with_trace

    options = _snapshot_options(adjustment_options or {})
    if _uses_trading(rule):
        options.setdefault("eligibility", "trading")
    if (
        "calendar" not in options
        and "registry" not in options
        and env.calendar is not None
    ):
        options["calendar"] = env.calendar
    if env.as_of is not None:
        cutoff = options.get("as_of")
        cutoff = (
            cutoff
            if cutoff is None or isinstance(cutoff, UTCTimestamp)
            else UTCTimestamp(cutoff)
        )
        if cutoff is not None and cutoff != env.as_of:
            raise ValueError("Adjustment and recurrence publication cutoffs disagree.")
        options["as_of"] = env.as_of
    if options.get("eligibility") == "trading" and "trading_policy" not in options:
        options["trading_policy"] = env.trading_policy
    traces = tuple(adjust_with_trace(value, adjustment, **options) for value in values)
    adjusted = tuple(trace.value for trace in traces)
    if any(a > b for a, b in pairwise(adjusted)):
        raise ValueError("Adjustment inverted the original schedule order.")
    if (
        collisions not in ("raise", "preserve")
        or collisions == "raise"
        and len(set(adjusted)) != len(adjusted)
    ):
        raise ValueError("Adjusted schedule collisions require explicit preservation.")
    positions = {day: index for index, day in enumerate(regular)}
    result = []
    for index, (value, trace) in enumerate(zip(values, traces)):
        adjacent = (
            index > 0
            and value in positions
            and values[index - 1] in positions
            and positions[value] - positions[values[index - 1]] == 1
        )
        selected = trace.steps[-1] if trace.steps else None
        identity = (
            getattr(selected, "calendar_id", None)
            or getattr(env.calendar, "calendar_id", "")
            or ""
        )
        version = (
            getattr(selected, "calendar_version", None)
            or getattr(env.calendar, "version", "")
            or ""
        )
        result.append(
            ScheduleDate(
                value,
                trace.value,
                index,
                value in positions and (index == 0 or adjacent),
                index > 0 and not adjacent,
                identity,
                version,
            )
        )
        env.projected = env.projected or trace.is_projected
        env.warnings.update(trace.warnings)
    return GeneratedSchedule(
        tuple(result),
        rule,
        direction,
        stub,
        env.as_of,
        env.projected,
        tuple(sorted(env.warnings)),
        traces,
    )


def _uses_trading(rule, depth=0):
    if depth > 64:
        raise ValueError("Recurrence graph exceeds maximum depth.")
    if (
        isinstance(rule, NthTradingDayRecurrence)
        or isinstance(rule, FixedIntervalRecurrence)
        and rule.unit == "trading_days"
    ):
        return True
    if isinstance(rule, CompositeRecurrence):
        return any(_uses_trading(child, depth + 1) for child in rule.rules)
    if isinstance(rule, ConditionalRecurrence):
        return (
            _uses_trading(rule.rule, depth + 1)
            or rule.otherwise is not None
            and _uses_trading(rule.otherwise, depth + 1)
        )
    if isinstance(rule, CustomDateRecurrence) and rule.rule is not None:
        return _uses_trading(rule.base, depth + 1)
    return False


def generate_schedule(
    start,
    end,
    recurrence="monthly",
    *,
    direction="forward",
    stub=None,
    first_regular_date=None,
    last_regular_date=None,
    include_boundaries=True,
    calendar=None,
    rule_context=None,
    as_of=None,
    recorded_as_of=None,
    registry=None,
    calendar_id=None,
    version=None,
    desk=None,
    unknown_publication="raise",
    allow_projected=False,
    trading_policy=None,
    adjustment="unadjusted",
    adjustment_options=None,
    return_metadata=False,
    collisions="raise",
    max_dates=100000,
    max_iterations=1000000,
):
    from .historical import HistoricalCalendar, bind_calendar
    from .versioning import CalendarVersionHistory

    start, end, rule = bd._date(start), bd._date(end), _coerce(recurrence)
    if start > end or direction not in ("forward", "backward"):
        raise ValueError(
            "Schedule bounds must be ordered and direction forward/backward."
        )
    if any(
        type(flag) is not bool
        for flag in (include_boundaries, return_metadata, allow_projected)
    ):
        raise TypeError("Schedule boundary/metadata/projection flags must be bools.")
    if as_of is None:
        as_of = (adjustment_options or {}).get("as_of")
    has_historical = (
        registry is not None
        or calendar_id is not None
        or version is not None
        or desk is not None
        or recorded_as_of is not None
        or unknown_publication != "raise"
        or allow_projected
        or isinstance(calendar, (str, HistoricalCalendar, CalendarVersionHistory))
    )
    if has_historical:
        if (
            trading_policy is not None
            and allow_projected
            and not trading_policy.allow_projected
        ):
            trading_policy = replace(trading_policy, allow_projected=True)
        calendar = bind_calendar(
            calendar,
            registry=registry,
            calendar_id=calendar_id,
            version=version,
            as_of=as_of,
            recorded_as_of=recorded_as_of,
            desk=desk,
            unknown_publication=unknown_publication,
            allow_projected=allow_projected
            or bool(trading_policy is not None and trading_policy.allow_projected),
        )
        as_of = calendar.as_of
    env = _Environment(
        calendar, rule_context, as_of, trading_policy, max_dates, max_iterations
    )
    if include_boundaries:
        stub = (
            ("short_final" if direction == "forward" else "short_initial")
            if stub is None
            else stub
        )
        values, regular = _stub_dates(
            start,
            end,
            rule,
            direction,
            stub,
            first_regular_date,
            last_regular_date,
            env,
        )
    else:
        if (
            stub is not None
            or first_regular_date is not None
            or last_regular_date is not None
        ):
            raise ValueError("Event-only schedules do not have boundary stubs.")
        anchor, sign = (start, 1) if direction == "forward" else (end, -1)
        values = regular = sorted(_events(rule, start, end, anchor, sign, env))
    if len(values) > max_dates:
        raise ValueError("Schedule including boundary stubs exceeds max_dates.")
    if isinstance(env.calendar, HistoricalCalendar):
        env.projected = env.projected or env.calendar.is_projected
        env.warnings.update(env.calendar.warnings)
    result = _adjust(
        values,
        regular,
        env,
        rule,
        direction,
        stub,
        adjustment,
        adjustment_options,
        collisions,
    )
    if isinstance(env.calendar, HistoricalCalendar):
        result = replace(
            result,
            is_projected=result.is_projected or env.calendar.is_projected,
            warnings=tuple(sorted(set(result.warnings) | env.calendar.warnings)),
        )
    research = (
        allow_projected
        or trading_policy is not None
        and (trading_policy.allow_projected or trading_policy.missing_data != "raise")
    )
    adjustment_policy = (adjustment_options or {}).get("trading_policy")
    research = (
        research
        or adjustment_policy is not None
        and (
            adjustment_policy.allow_projected
            or adjustment_policy.missing_data != "raise"
        )
    )
    return (
        result
        if return_metadata or research or result.is_projected or result.warnings
        else result.adjusted_dates
    )


def generate_forward_schedule(start, end, recurrence="monthly", **options):
    return generate_schedule(start, end, recurrence, direction="forward", **options)


def generate_backward_schedule(start, end, recurrence="monthly", **options):
    return generate_schedule(start, end, recurrence, direction="backward", **options)


def generate_daily_schedule(start, end, **options):
    return generate_schedule(start, end, "daily", **options)


def generate_weekly_schedule(start, end, *, interval=1, **options):
    return generate_schedule(start, end, WeeklyRecurrence(interval), **options)


def generate_monthly_schedule(
    start, end, *, interval=1, invalid_date="clamp", end_of_month="clamp", **options
):
    return generate_schedule(
        start, end, MonthlyRecurrence(interval, invalid_date, end_of_month), **options
    )


def generate_quarterly_schedule(start, end, **options):
    return generate_schedule(start, end, QuarterlyRecurrence(), **options)


def generate_annual_schedule(
    start, end, *, interval=1, invalid_date="raise", end_of_month="clamp", **options
):
    return generate_schedule(
        start, end, AnnualRecurrence(interval, invalid_date, end_of_month), **options
    )


def generate_nth_weekday_schedule(start, end, weekday, n=1, **options):
    return generate_schedule(
        start,
        end,
        NthWeekdayRecurrence(weekday=weekday, n=n),
        include_boundaries=False,
        **options,
    )


def generate_nth_business_day_schedule(start, end, n=1, *, calendar, **options):
    return generate_schedule(
        start,
        end,
        NthBusinessDayRecurrence(n=n),
        include_boundaries=False,
        calendar=calendar,
        **options,
    )


def generate_irregular_schedule(dates, **options):
    rule = CustomDateRecurrence(dates)
    if not rule.dates:
        return generate_schedule(
            date.min, date.min, rule, include_boundaries=False, **options
        )
    return generate_schedule(
        rule.dates[0], rule.dates[-1], rule, include_boundaries=False, **options
    )


def generate_business_day_schedule(start, end, *, calendar, **options):
    # Event collection, not a claim that closed boundary dates are regular events.
    return generate_schedule(
        start,
        end,
        ConditionalRecurrence(
            FixedIntervalRecurrence(), dr.RuleCondition("is_business_day")
        ),
        include_boundaries=False,
        calendar=calendar,
        **options,
    )


def generate_trading_day_schedule(start, end, *, calendar=None, policy=None, **options):
    # An explicit daily rule enumerates trade labels, never overnight civil dates.
    from .historical import HistoricalCalendar, bind_calendar
    from .trading_days import TradingDayPolicy, _Eligibility
    from .versioning import CalendarVersionHistory

    options = dict(options)
    hist_keys = (
        "registry",
        "calendar_id",
        "version",
        "desk",
        "unknown_publication",
        "allow_projected",
        "recorded_as_of",
    )
    hist = {k: options[k] for k in hist_keys if k in options}
    allow_proj = hist.get("allow_projected", False)
    if allow_proj:
        policy = (
            TradingDayPolicy(allow_projected=True)
            if policy is None
            else (
                policy
                if policy.allow_projected
                else replace(policy, allow_projected=True)
            )
        )
    bound_cal = calendar
    if hist or isinstance(calendar, (str, HistoricalCalendar, CalendarVersionHistory)):
        hist_for_bind = dict(hist)
        hist_for_bind.setdefault(
            "allow_projected", bool(policy is not None and policy.allow_projected)
        )
        bound_cal = bind_calendar(calendar, as_of=options.get("as_of"), **hist_for_bind)
    env = _Environment(
        bound_cal,
        options.get("rule_context"),
        options.get("as_of"),
        policy,
        options.get("max_dates", 100000),
        options.get("max_iterations", 1000000),
    )
    if (bd._date(end) - bd._date(start)).days + 1 > env.max_iterations:
        raise ValueError("Trading schedule exceeds the calendar-date iteration limit.")
    engine = _Eligibility(env.calendar, policy, env.as_of)
    dates = []
    for day in bd._range(start, end, bd._Engine(engine), True, True):
        if len(dates) >= env.max_dates:
            raise ValueError("Trading schedule exceeds max_dates.")
        dates.append(day)
    for k in hist_keys:
        options.pop(k, None)
    adjustment_options = dict(options.get("adjustment_options") or {})
    adjustment_options.setdefault("eligibility", "trading")
    options["adjustment_options"] = adjustment_options
    result = generate_irregular_schedule(
        dates, calendar=bound_cal, trading_policy=policy, **options
    )
    if isinstance(result, GeneratedSchedule):
        return replace(
            result,
            recurrence=FixedIntervalRecurrence(unit="trading_days"),
            is_projected=result.is_projected or engine.is_projected,
            warnings=tuple(sorted(set(result.warnings) | engine._warnings)),
        )
    return result


def generate_adjusted_schedule(
    schedule, algorithm="following", *, adjustment_options=None, **options
):
    """Always re-adjust original dates, never previously adjusted schedule dates."""
    values = (
        schedule.unadjusted_dates
        if isinstance(schedule, GeneratedSchedule)
        else _bounded(schedule, 100000)
    )
    if not isinstance(schedule, GeneratedSchedule):
        return generate_irregular_schedule(
            values,
            adjustment=algorithm,
            adjustment_options=adjustment_options,
            **options,
        )
    if (
        any(item.calendar_id for item in schedule.dates)
        and algorithm != "unadjusted"
        and options.get("calendar") is None
        and not any(
            name in (adjustment_options or {}) for name in ("calendar", "registry")
        )
    ):
        raise ValueError(
            "Supply the calendar or registry when re-adjusting an identified schedule; an identifier alone is not a definition."
        )
    options = {**options, "return_metadata": True}
    if schedule.as_of is not None and options.get("as_of") is None:
        options["as_of"] = schedule.as_of
    result = generate_irregular_schedule(
        values, adjustment=algorithm, adjustment_options=adjustment_options, **options
    )
    records = tuple(
        replace(
            new,
            is_regular=old.is_regular,
            is_stub=old.is_stub,
            calendar_id=new.calendar_id or old.calendar_id,
            calendar_version=new.calendar_version or old.calendar_version,
        )
        for old, new in zip(schedule.dates, result.dates)
    )
    return replace(
        result,
        dates=records,
        recurrence=schedule.recurrence,
        direction=schedule.direction,
        stub=schedule.stub,
        is_projected=result.is_projected or schedule.is_projected,
        warnings=tuple(sorted(set(result.warnings) | set(schedule.warnings))),
    )


def _dates(schedule):
    values = (
        schedule.adjusted_dates
        if isinstance(schedule, GeneratedSchedule)
        else _bounded(schedule, 1000000)
    )
    if any(type(day) is not date for day in values):
        raise TypeError("Schedule comparisons/merges require date values.")
    return values


def merge_schedules(*schedules, duplicates="merge"):
    if duplicates not in ("merge", "raise"):
        raise ValueError("duplicates must be merge or raise.")
    values, count = set(), 0
    for schedule in schedules:
        for day in _dates(schedule):
            count += 1
            if count > 1000000 or duplicates == "raise" and day in values:
                raise ValueError(
                    "Schedule merge exceeds limits or contains forbidden duplicates."
                )
            values.add(day)
    return tuple(sorted(values))


@dataclass(frozen=True, slots=True)
class ScheduleComparison:
    added: tuple[date, ...]
    removed: tuple[date, ...]
    shared: tuple[date, ...]


def compare_schedules(before, after):
    a, b = set(_dates(before)), set(_dates(after))
    return ScheduleComparison(
        tuple(sorted(b - a)), tuple(sorted(a - b)), tuple(sorted(a & b))
    )


__all__ = [
    "AnnualRecurrence",
    "CompositeRecurrence",
    "ConditionalRecurrence",
    "CustomDateRecurrence",
    "EndOfMonthRecurrence",
    "FixedIntervalRecurrence",
    "GeneratedSchedule",
    "LastBusinessDayRecurrence",
    "LastTradingDayRecurrence",
    "LastWeekdayRecurrence",
    "MonthlyRecurrence",
    "NthBusinessDayRecurrence",
    "NthTradingDayRecurrence",
    "NthWeekdayRecurrence",
    "QuarterlyRecurrence",
    "Recurrence",
    "ScheduleComparison",
    "ScheduleDate",
    "WeeklyRecurrence",
    "compare_schedules",
    "generate_adjusted_schedule",
    "generate_annual_schedule",
    "generate_backward_schedule",
    "generate_business_day_schedule",
    "generate_daily_schedule",
    "generate_forward_schedule",
    "generate_irregular_schedule",
    "generate_monthly_schedule",
    "generate_nth_business_day_schedule",
    "generate_nth_weekday_schedule",
    "generate_quarterly_schedule",
    "generate_schedule",
    "generate_trading_day_schedule",
    "generate_weekly_schedule",
    "merge_schedules",
]
