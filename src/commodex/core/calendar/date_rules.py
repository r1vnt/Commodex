"""Composable contractual date rules, deterministic event graphs and audit traces.

Rules are immutable data. Serialisation uses an explicit type allowlist and never
imports or executes code from a payload. Extensions must be registered locally
with a pinned version. Recurrences use bounded commodity-calendar patterns;
they do not claim RFC 5545 compatibility. Applicability and amendment effective
dates refer to the original contract anchor (or context.effective_date).
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import hashlib
import heapq
import json
import math
from types import MappingProxyType, SimpleNamespace
from typing import Any, ClassVar

from commodex.core.calendar import business_days as bd
from commodex.core.calendar.enums import AmbiguousTimePolicy, BusinessDayConvention, EndOfMonthPolicy, NonexistentTimePolicy
from commodex.core.calendar.exceptions import CircularDateRuleError, DateRuleEvaluationError, InvalidDateRuleError
from commodex.core.calendar.timezones import get_timezone, localise
from commodex.core.calendar.types import CalendarDefinition, CalendarSnapshot, DateRange, UTCTimestamp, YearMonth, YearQuarter

RuleValue = date | UTCTimestamp | tuple[date, ...] | tuple[UTCTimestamp, ...] | None


class InvalidRuleDateError(InvalidDateRuleError):
    """A requested day or weekday occurrence does not exist in its calendar period."""


def _date(value):
    if type(value) is not date:
        raise TypeError("Rule dates must be exact Gregorian dates.")
    return value


def _int(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer.")
    return value


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise InvalidDateRuleError("Rule identifiers must be nonempty strings.")
    return value.strip()


def _depth(value):
    if not 1 <= _int(value, 'max_depth') <= 128:
        raise InvalidDateRuleError("max_depth must be in 1..128.")
    return value


def _calendar_timezone(calendar, default):
    return getattr(getattr(calendar, 'definition', calendar), 'timezone', default)


def _freeze(value):
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("Parameter keys must be strings.")
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, float) and not math.isfinite(value) or isinstance(value, Decimal) and not value.is_finite():
        raise InvalidDateRuleError("Rule parameters must be finite.")
    if value is None or isinstance(value, (str, int, float, bool, Decimal, UTCTimestamp, YearMonth, YearQuarter, DateRange)) or type(value) in (date, time):
        return value
    raise TypeError(f"Unsupported declarative parameter {type(value).__name__}.")


@dataclass(frozen=True, slots=True)
class RuleApplicability:
    effective_from: date | None = None
    effective_to: date | None = None
    months: tuple[int, ...] = ()
    weekdays: tuple[int, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        for value in (self.effective_from, self.effective_to):
            if value is not None:
                _date(value)
        if self.effective_from is not None and self.effective_to is not None and self.effective_from >= self.effective_to:
            raise InvalidDateRuleError("Applicability uses a nonempty half-open date range.")
        for name, lower, upper in (('months', 1, 12), ('weekdays', 0, 6)):
            values = tuple(getattr(self, name))
            if any(not lower <= _int(v, name) <= upper for v in values):
                raise InvalidDateRuleError(f"Invalid applicability {name}.")
            object.__setattr__(self, name, values)
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Applicability parameters must be a mapping.")
        object.__setattr__(self, 'parameters', _freeze(self.parameters))

    def matches(self, day, parameters):
        return ((self.effective_from is None or day >= self.effective_from)
            and (self.effective_to is None or day < self.effective_to)
            and (not self.months or day.month in self.months)
            and (not self.weekdays or day.weekday() in self.weekdays)
            and all(key in parameters and parameters[key] == value for key, value in self.parameters.items()))


@dataclass(frozen=True, slots=True, kw_only=True)
class Rule:
    calendar_id: str | None = None
    applicability: RuleApplicability | None = None

    def __post_init__(self):
        if self.calendar_id is not None:
            object.__setattr__(self, 'calendar_id', _text(self.calendar_id))
        if self.applicability is not None and not isinstance(self.applicability, RuleApplicability):
            raise TypeError("applicability must be RuleApplicability.")
        for name in ('source', 'rule', 'base', 'if_true', 'if_false'):
            value = getattr(self, name, None)
            if value is not None and not isinstance(value, Rule):
                raise TypeError(f"{name} must be a Rule.")
        self._validate()

    def _validate(self):
        pass

    def _apply(self, evaluator, anchor, depth, details):
        raise NotImplementedError

    def _own_dependencies(self):
        return ()

    def dependencies(self, *, max_depth=64):
        return tuple(sorted(_dependencies(self, _depth(max_depth))))

    def evaluate(self, anchor, calendar=None, *, context=None):
        return self.explain(anchor, calendar, context=context).value

    def explain(self, anchor, calendar=None, *, context=None):
        evaluator = _Evaluation(_context(anchor, calendar, context))
        evaluator.anchor = anchor
        evaluator.effective_date = evaluator.context.effective_date or evaluator.as_date(anchor)
        evaluator.events_from(evaluator.context.events, self.dependencies(max_depth=evaluator.context.max_depth))
        value = evaluator.run(self, anchor, 1)
        return evaluator.result(value, self.to_dict())

    def to_dict(self):
        _dependencies(self, 128)
        return {'schema_version': 1, 'type': type(self).__name__,
                'parameters': {f.name: _encode(getattr(self, f.name)) for f in fields(self) if f.init}}

    def to_json(self):
        return json.dumps(self.to_dict(), sort_keys=True, separators=(',', ':'), allow_nan=False)


@dataclass(frozen=True, slots=True)
class FixedDateRule(Rule):
    value: date

    def _validate(self):
        _date(self.value)

    def _apply(self, e, anchor, depth, details):
        return self.value


@dataclass(frozen=True, slots=True)
class FixedDayOfMonthRule(Rule):
    day: int
    source: Rule | None = None
    invalid_date: str = 'raise'

    def _validate(self):
        if not 1 <= _int(self.day, 'day') <= 31 or self.invalid_date not in {'raise', 'clamp', 'skip'}:
            raise InvalidDateRuleError("Day must be in 1..31 with invalid_date=raise, clamp or skip.")

    def _apply(self, e, anchor, depth, details):
        current = e.as_date(e.source(self, anchor, depth))
        last = monthrange(current.year, current.month)[1]
        if self.day > last:
            details['invalid_date_policy'] = self.invalid_date
            if self.invalid_date == 'skip':
                return None
            if self.invalid_date == 'raise':
                raise InvalidRuleDateError(f"Day {self.day} does not exist in {current.year}-{current.month:02d}.")
        return date(current.year, current.month, min(self.day, last))


class _BoundaryRule(Rule):
    __slots__ = ()
    period: ClassVar[str]
    last: ClassVar[bool] = False

    def _apply(self, e, anchor, depth, details):
        current = e.as_date(e.source(self, anchor, depth))
        month = current.month if self.period == 'month' else ((current.month - 1) // 3 * 3 + 1 if self.period == 'quarter' else 1)
        if self.last:
            month += 0 if self.period == 'month' else 2 if self.period == 'quarter' else 11
        return date(current.year, month, monthrange(current.year, month)[1] if self.last else 1)


@dataclass(frozen=True, slots=True)
class MonthStartRule(_BoundaryRule):
    source: Rule | None = None
    period: ClassVar[str] = 'month'


@dataclass(frozen=True, slots=True)
class MonthEndRule(MonthStartRule):
    last: ClassVar[bool] = True


@dataclass(frozen=True, slots=True)
class QuarterStartRule(_BoundaryRule):
    source: Rule | None = None
    period: ClassVar[str] = 'quarter'


@dataclass(frozen=True, slots=True)
class QuarterEndRule(QuarterStartRule):
    last: ClassVar[bool] = True


@dataclass(frozen=True, slots=True)
class YearStartRule(_BoundaryRule):
    source: Rule | None = None
    period: ClassVar[str] = 'year'


@dataclass(frozen=True, slots=True)
class YearEndRule(YearStartRule):
    last: ClassVar[bool] = True


@dataclass(frozen=True, slots=True)
class NthWeekdayRule(Rule):
    weekday: int
    n: int = 1
    source: Rule | None = None

    def _validate(self):
        if not 0 <= _int(self.weekday, 'weekday') <= 6 or not 1 <= abs(_int(self.n, 'n')) <= 5:
            raise InvalidDateRuleError("Weekday must be in 0..6 and n in -5..-1 or 1..5.")

    def _apply(self, e, anchor, depth, details):
        current = e.as_date(e.source(self, anchor, depth))
        last = monthrange(current.year, current.month)[1]
        edge = date(current.year, current.month, 1 if self.n > 0 else last)
        day = (1 + (self.weekday - edge.weekday()) % 7 + 7 * (self.n - 1)) if self.n > 0 else (last - (edge.weekday() - self.weekday) % 7 + 7 * (self.n + 1))
        if not 1 <= day <= last:
            raise InvalidRuleDateError("Requested weekday occurrence does not exist in this month.")
        return date(current.year, current.month, day)


@dataclass(frozen=True, slots=True)
class LastWeekdayRule(NthWeekdayRule):
    n: int = field(default=-1, init=False)


@dataclass(frozen=True, slots=True)
class NthBusinessDayRule(Rule):
    n: int
    period: str = 'month'
    source: Rule | None = None

    def _validate(self):
        if _int(self.n, 'n') == 0 or self.period not in {'month', 'quarter', 'year', 'range'}:
            raise InvalidDateRuleError("Use a nonzero ordinal and month, quarter, year or range period.")

    def _apply(self, e, anchor, depth, details):
        value = e.source(self, anchor, depth)
        current = e.as_date(value)
        period = {'month': YearMonth(current.year, current.month), 'quarter': YearQuarter(current.year, (current.month - 1) // 3 + 1), 'year': current.year}.get(self.period, value)
        if self.period == 'range' and not isinstance(period, DateRange):
            raise InvalidDateRuleError("A range business-day rule requires a DateRange anchor.")
        return bd.nth_business_day(period, self.n, e.calendar(self))


@dataclass(frozen=True, slots=True)
class FirstBusinessDayRule(NthBusinessDayRule):
    n: int = field(default=1, init=False)


@dataclass(frozen=True, slots=True)
class LastBusinessDayRule(NthBusinessDayRule):
    n: int = field(default=-1, init=False)


@dataclass(frozen=True, slots=True)
class CalendarDayOffsetRule(Rule):
    days: int
    source: Rule | None = None

    def _validate(self):
        _int(self.days, 'days')

    def _apply(self, e, anchor, depth, details):
        return e.as_date(e.source(self, anchor, depth)) + timedelta(days=self.days)


@dataclass(frozen=True, slots=True)
class BusinessDayOffsetRule(CalendarDayOffsetRule):
    def _apply(self, e, anchor, depth, details):
        return bd.add_business_days(e.as_date(e.source(self, anchor, depth)), self.days, e.calendar(self), max_search_days=e.context.max_search_days)


@dataclass(frozen=True, slots=True)
class TradingDayOffsetRule(CalendarDayOffsetRule):
    def _apply(self, e, anchor, depth, details):
        calendar = e.calendar(self)
        method = getattr(calendar, 'is_trading_day', None)
        if not callable(method):
            raise InvalidDateRuleError("Trading offsets require an explicit is_trading_day calendar.")
        adapter = SimpleNamespace(is_business_day=method, definition=getattr(calendar, 'definition', calendar))
        return bd.add_business_days(e.as_date(e.source(self, anchor, depth)), self.days, adapter, max_search_days=e.context.max_search_days)


@dataclass(frozen=True, slots=True)
class MonthOffsetRule(Rule):
    months: int
    source: Rule | None = None
    end_of_month: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP

    def _validate(self):
        _int(self.months, 'months')
        object.__setattr__(self, 'end_of_month', EndOfMonthPolicy.from_wire(self.end_of_month))

    def _apply(self, e, anchor, depth, details):
        return bd.add_calendar_months(e.as_date(e.source(self, anchor, depth)), self.months, e.calendar(self), end_of_month=self.end_of_month)


@dataclass(frozen=True, slots=True)
class QuarterOffsetRule(Rule):
    quarters: int
    source: Rule | None = None
    end_of_month: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP

    def _validate(self):
        _int(self.quarters, 'quarters')
        object.__setattr__(self, 'end_of_month', EndOfMonthPolicy.from_wire(self.end_of_month))

    def _apply(self, e, anchor, depth, details):
        return bd.add_calendar_quarters(e.as_date(e.source(self, anchor, depth)), self.quarters, e.calendar(self), end_of_month=self.end_of_month)


@dataclass(frozen=True, slots=True)
class YearOffsetRule(Rule):
    years: int
    source: Rule | None = None
    end_of_month: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP

    def _validate(self):
        _int(self.years, 'years')
        object.__setattr__(self, 'end_of_month', EndOfMonthPolicy.from_wire(self.end_of_month))

    def _apply(self, e, anchor, depth, details):
        return bd.add_calendar_years(e.as_date(e.source(self, anchor, depth)), self.years, e.calendar(self), end_of_month=self.end_of_month)


@dataclass(frozen=True, slots=True)
class EventRelativeRule(Rule):
    event: str
    days: int = 0
    business: bool = False

    def _validate(self):
        object.__setattr__(self, 'event', _text(self.event))
        _int(self.days, 'days')
        if type(self.business) is not bool:
            raise TypeError("business must be a bool.")

    def _own_dependencies(self):
        return (self.event,)

    def _apply(self, e, anchor, depth, details):
        value = e.events[self.event]
        details['event_reference'] = self.event
        if self.days == 0 and not self.business:
            return value
        day = e.as_date(value)
        return bd.add_business_days(day, self.days, e.calendar(self), max_search_days=e.context.max_search_days) if self.business else day + timedelta(days=self.days)


@dataclass(frozen=True, slots=True)
class AdjustmentRule(Rule):
    convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    source: Rule | None = None

    def _validate(self):
        object.__setattr__(self, 'convention', BusinessDayConvention.from_wire(self.convention))

    def _apply(self, e, anchor, depth, details):
        return bd.adjust_business_day(e.as_date(e.source(self, anchor, depth)), self.convention, e.calendar(self), max_search_days=e.context.max_search_days)


@dataclass(frozen=True, slots=True)
class RuleCondition:
    kind: str
    value: Any = None
    name: str | None = None
    calendar_id: str | None = None

    def __post_init__(self):
        if self.kind not in {'is_business_day', 'is_holiday', 'is_weekend', 'weekday', 'parameter_equals', 'event_before', 'event_after'}:
            raise InvalidDateRuleError("Unknown declarative condition.")
        if self.kind in {'parameter_equals', 'event_before', 'event_after'}:
            object.__setattr__(self, 'name', _text(self.name))
        if self.kind == 'weekday' and not 0 <= _int(self.value, 'weekday') <= 6:
            raise InvalidDateRuleError("Condition weekday must be in 0..6.")
        object.__setattr__(self, 'value', _freeze(self.value))
        if self.calendar_id is not None:
            object.__setattr__(self, 'calendar_id', _text(self.calendar_id))

    def matches(self, e, anchor):
        if self.kind == 'parameter_equals':
            if self.name not in e.context.parameters:
                raise InvalidDateRuleError(f"Missing condition parameter {self.name!r}.")
            return e.context.parameters[self.name] == self.value
        if isinstance(anchor, UTCTimestamp):
            zone = _calendar_timezone(e.calendar(self), e.context.timezone)
            day = anchor.value.astimezone(get_timezone(zone)).date()
        else:
            day = e.as_date(anchor)
        if self.kind == 'weekday':
            return day.weekday() == self.value
        if self.kind in {'event_before', 'event_after'}:
            other = e.as_date(e.events[self.name])
            return day < other if self.kind == 'event_before' else day > other
        return getattr(bd, self.kind)(day, e.calendar(self))


@dataclass(frozen=True, slots=True)
class ConditionalRule(Rule):
    condition: RuleCondition
    if_true: Rule
    if_false: Rule

    def _validate(self):
        if not isinstance(self.condition, RuleCondition):
            raise TypeError("condition must be a RuleCondition.")

    def _own_dependencies(self):
        return (self.condition.name,) if self.condition.kind in {'event_before', 'event_after'} else ()

    def _apply(self, e, anchor, depth, details):
        selected = self.condition.matches(e, anchor)
        details['selected_branch'] = 'if_true' if selected else 'if_false'
        return e.run(self.if_true if selected else self.if_false, anchor, depth + 1)


@dataclass(frozen=True, slots=True)
class SequenceRule(Rule):
    rules: tuple[Rule, ...]

    def _validate(self):
        rules = tuple(self.rules)
        if not rules or not all(isinstance(rule, Rule) for rule in rules):
            raise InvalidDateRuleError("Composition requires a nonempty sequence of Rules.")
        object.__setattr__(self, 'rules', rules)

    def _apply(self, e, anchor, depth, details):
        value = anchor
        for rule in self.rules:
            value = e.run(rule, value, depth + 1)
        return value


@dataclass(frozen=True, slots=True)
class MinimumDateRule(SequenceRule):
    def _apply(self, e, anchor, depth, details):
        values = [e.run(rule, anchor, depth + 1) for rule in self.rules]
        if any(type(value) is not type(values[0]) for value in values) or type(values[0]) not in (date, UTCTimestamp):
            raise InvalidDateRuleError("Date extrema require homogeneous scalar dates or absolute timestamps.")
        return min(values)


@dataclass(frozen=True, slots=True)
class MaximumDateRule(MinimumDateRule):
    def _apply(self, e, anchor, depth, details):
        values = [e.run(rule, anchor, depth + 1) for rule in self.rules]
        if any(type(value) is not type(values[0]) for value in values) or type(values[0]) not in (date, UTCTimestamp):
            raise InvalidDateRuleError("Date extrema require homogeneous scalar dates or absolute timestamps.")
        return max(values)


@dataclass(frozen=True, slots=True)
class RuleAmendment:
    version: str
    rule: Rule
    effective_from: date
    published_at: UTCTimestamp
    source: str
    effective_to: date | None = None

    def __post_init__(self):
        for name in ('version', 'source'):
            object.__setattr__(self, name, _text(getattr(self, name)))
        if not isinstance(self.rule, Rule) or not isinstance(self.published_at, UTCTimestamp):
            raise TypeError("An amendment requires a Rule and an absolute publication timestamp.")
        RuleApplicability(self.effective_from, self.effective_to)
        _date(self.effective_from)


def _versions(values):
    versions = tuple(values)
    if not versions or not all(isinstance(v, RuleAmendment) for v in versions):
        raise InvalidDateRuleError("Supply published RuleAmendment records.")
    if len({v.version for v in versions}) != len(versions):
        raise InvalidDateRuleError("Amendment versions must be unique.")
    return tuple(sorted(versions, key=lambda v: (v.published_at, v.version)))


def _amended(e, versions, details):
    day = e.effective_date
    matches = [v for v in versions if v.effective_from <= day and (v.effective_to is None or day < v.effective_to)
               and (e.context.as_of is None or v.published_at <= e.context.as_of)]
    if not matches:
        return None
    newest = max(v.published_at for v in matches)
    winners = [v for v in matches if v.published_at == newest]
    if len(winners) != 1:
        raise InvalidDateRuleError("Conflicting amendments have the same publication timestamp and overlapping applicability.")
    selected = winners[0]
    details.update(version=selected.version, published_at=selected.published_at.isoformat(), source=selected.source)
    return selected.rule


@dataclass(frozen=True, slots=True)
class OverrideRule(Rule):
    base: Rule
    overrides: tuple[RuleAmendment, ...]

    def _validate(self):
        object.__setattr__(self, 'overrides', _versions(self.overrides))

    def _apply(self, e, anchor, depth, details):
        rule = _amended(e, self.overrides, details)
        details['overridden'] = rule is not None
        return e.run(self.base if rule is None else rule, anchor, depth + 1)


@dataclass(frozen=True, slots=True)
class EffectiveDatedRule(Rule):
    versions: tuple[RuleAmendment, ...]

    def _validate(self):
        object.__setattr__(self, 'versions', _versions(self.versions))

    def _apply(self, e, anchor, depth, details):
        rule = _amended(e, self.versions, details)
        if rule is None:
            raise InvalidDateRuleError("No published rule version applies to this contract and as_of.")
        return e.run(rule, anchor, depth + 1)


@dataclass(frozen=True, slots=True)
class RecurrenceRule(Rule):
    rule: Rule | None = None
    frequency: str = 'monthly'
    interval: int = 1
    count: int | None = None
    start: date | None = None
    end: date | None = None
    invalid_date: str = 'raise'
    max_occurrences: int = 10000

    def _validate(self):
        if self.frequency not in {'daily', 'weekly', 'monthly', 'quarterly', 'yearly'} or self.invalid_date not in {'raise', 'skip'}:
            raise InvalidDateRuleError("Unsupported recurrence pattern or invalid-date policy.")
        for name in ('interval', 'max_occurrences', 'count'):
            value = getattr(self, name)
            if value is not None and _int(value, name) <= 0:
                raise InvalidDateRuleError("Recurrence counts and intervals must be positive.")
        for value in (self.start, self.end):
            if value is not None:
                _date(value)
        if self.start is not None and self.end is not None and self.start > self.end:
            raise InvalidDateRuleError("Recurrence start must not exceed end.")

    def _apply(self, e, anchor, depth, details):
        a = self.start or e.as_date(anchor)
        if self.end is not None:
            b = self.end
        elif isinstance(anchor, DateRange):
            b = anchor.end
        else:
            b = bd.add_calendar_months(a.replace(day=1), 3 if isinstance(anchor, YearQuarter) else 1)
        DateRange(a, b)
        seed = a if self.frequency in {'daily', 'weekly'} else date(a.year, a.month if self.frequency == 'monthly' else (a.month - 1) // 3 * 3 + 1 if self.frequency == 'quarterly' else 1, 1)
        results, attempts = [], 0
        while seed < b:
            if attempts >= self.max_occurrences:
                raise InvalidDateRuleError("Recurrence exceeded max_occurrences candidate bound.")
            attempts += 1
            try:
                value = seed if self.rule is None else e.run(self.rule, seed, depth + 1)
            except InvalidRuleDateError:
                if self.invalid_date != 'skip':
                    raise
                value = None
                e.trace[-1] = replace(e.trace[-1], status='skipped')
            if value is not None:
                if type(value) is not date:
                    raise InvalidDateRuleError("A date recurrence requires scalar dates; attach a cutoff after recurrence.")
                if a <= value < b and value not in results:
                    results.append(value)
                    if self.count is not None and len(results) >= self.count:
                        break
            if self.frequency in {'daily', 'weekly'}:
                step = timedelta(days=self.interval * (7 if self.frequency == 'weekly' else 1))
                if step >= b - seed:
                    break
                seed += step
            else:
                months = self.interval * {'monthly': 1, 'quarterly': 3, 'yearly': 12}[self.frequency]
                remaining = (b.year - seed.year) * 12 + b.month - seed.month
                if months > remaining:
                    break
                seed = bd.add_calendar_months(seed, months)
        details.update(frequency=self.frequency, candidates=attempts, emitted=len(results))
        return tuple(sorted(set(results)))


@dataclass(frozen=True, slots=True)
class CutoffTimeRule(Rule):
    cutoff: time
    source: Rule | None = None
    timezone: str | None = None
    ambiguous: AmbiguousTimePolicy = AmbiguousTimePolicy.RAISE
    nonexistent: NonexistentTimePolicy = NonexistentTimePolicy.RAISE

    def _validate(self):
        if type(self.cutoff) is not time or self.cutoff.tzinfo is not None:
            raise TypeError("cutoff must be a timezone-naive time.")
        if self.timezone is not None:
            _text(self.timezone)
            get_timezone(self.timezone)
        object.__setattr__(self, 'ambiguous', AmbiguousTimePolicy.from_wire(self.ambiguous))
        object.__setattr__(self, 'nonexistent', NonexistentTimePolicy.from_wire(self.nonexistent))

    def _apply(self, e, anchor, depth, details):
        value = e.source(self, anchor, depth)
        zone = self.timezone or _calendar_timezone(e.calendar(self), e.context.timezone)
        details.update(timezone=zone, local_cutoff=self.cutoff.isoformat(), ambiguous=self.ambiguous.value, nonexistent=self.nonexistent.value)
        def attach(day):
            return localise(datetime.combine(e.as_date(day), self.cutoff), zone, ambiguous=self.ambiguous, nonexistent=self.nonexistent)
        return tuple(attach(day) for day in value) if isinstance(value, tuple) else attach(value)


class RuleRegistry:
    """Explicit trusted extension registration; no dynamic imports from rule payloads."""
    def __init__(self):
        self._handlers = {}

    def register(self, name: str, evaluator: Callable, *, version='1', overwrite=False):
        name, version = _text(name), _text(version)
        if not callable(evaluator):
            raise TypeError("Extension evaluator must be callable.")
        if name in self._handlers and not overwrite:
            raise InvalidDateRuleError(f"Extension {name!r} is already registered.")
        self._handlers[name] = (version, evaluator)


@dataclass(frozen=True, slots=True)
class CustomDateRule(Rule):
    name: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    version: str = '1'
    event_dependencies: tuple[str, ...] = ()

    def _validate(self):
        for name in ('name', 'version'):
            object.__setattr__(self, name, _text(getattr(self, name)))
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Custom rule parameters must be a mapping.")
        object.__setattr__(self, 'parameters', _freeze(self.parameters))
        object.__setattr__(self, 'event_dependencies', tuple(_text(v) for v in self.event_dependencies))

    def _own_dependencies(self):
        return self.event_dependencies

    def _apply(self, e, anchor, depth, details):
        if self.name not in e.extensions:
            raise InvalidDateRuleError(f"Extension {self.name!r} is not registered.")
        version, callback = e.extensions[self.name]
        if version != self.version:
            raise InvalidDateRuleError("Extension version differs from the version pinned by the rule.")
        details.update(extension=self.name, extension_version=version)
        context = replace(e.context, event_values=e.events, calendar=e.calendar(self),
                          timezone=_calendar_timezone(e.calendar(self), e.context.timezone))
        return callback(anchor, context, self.parameters)


@dataclass(frozen=True, slots=True)
class RuleContext:
    calendar: Any = None
    calendars: Mapping[str, Any] = field(default_factory=dict)
    events: Mapping[str, Rule] = field(default_factory=dict)
    parameters: Mapping[str, Any] = field(default_factory=dict)
    timezone: str = 'UTC'
    as_of: UTCTimestamp | None = None
    effective_date: date | None = None
    max_depth: int = 64
    max_search_days: int = 366
    extensions: RuleRegistry | None = None
    event_values: Mapping[str, RuleValue] = field(default_factory=dict)

    def __post_init__(self):
        _depth(self.max_depth)
        if not isinstance(self.calendars, Mapping) or not isinstance(self.events, Mapping):
            raise TypeError("calendars and events must be mappings.")
        if _int(self.max_search_days, 'max_search_days') <= 0:
            raise InvalidDateRuleError("max_search_days must be positive.")
        _text(self.timezone)
        get_timezone(self.timezone)
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            raise TypeError("as_of must be an absolute UTCTimestamp; no wall-clock 'now' is inferred.")
        if self.effective_date is not None:
            _date(self.effective_date)
        if self.extensions is not None and not isinstance(self.extensions, RuleRegistry):
            raise TypeError("extensions must be a RuleRegistry.")
        calendars = {_text(k): v for k, v in self.calendars.items()}
        if len(calendars) != len(self.calendars):
            raise InvalidDateRuleError("Calendar selectors must be unique after normalisation.")
        object.__setattr__(self, 'calendars', MappingProxyType(calendars))
        events = {_text(k): v for k, v in self.events.items()}
        if len(events) != len(self.events):
            raise InvalidDateRuleError("Event names must be unique after normalisation.")
        if not all(isinstance(v, Rule) for v in events.values()):
            raise TypeError("Named events must contain Rules.")
        object.__setattr__(self, 'events', MappingProxyType(events))
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Context parameters must be a mapping.")
        object.__setattr__(self, 'parameters', _freeze(self.parameters))
        object.__setattr__(self, 'event_values', MappingProxyType(dict(self.event_values)))


def _context(anchor, calendar, context):
    if context is not None:
        if calendar is not None or not isinstance(context, RuleContext):
            raise TypeError("Supply either calendar or a RuleContext.")
        return context
    return RuleContext(calendar=calendar)


@dataclass(frozen=True, slots=True)
class TraceStep:
    index: int
    event: str | None
    rule_type: str
    input: Any
    output: Any
    calendar: Mapping[str, Any]
    details: Mapping[str, Any]
    status: str = 'ok'

    def to_dict(self):
        return {f.name: _encode(getattr(self, f.name)) for f in fields(self)}


@dataclass(frozen=True, slots=True)
class RuleResult:
    value: Any
    trace: tuple[TraceStep, ...]
    events: Mapping[str, RuleValue]
    event_order: tuple[str, ...]
    definition: Mapping[str, Any]
    definition_hash: str
    context: Mapping[str, Any]

    def to_dict(self):
        return {'schema_version': 1, 'value': _encode(self.value), 'events': _encode(self.events),
                'event_order': list(self.event_order), 'trace': [step.to_dict() for step in self.trace],
                'definition': _plain(self.definition), 'definition_hash': self.definition_hash, 'context': _encode(self.context)}


def _children(rule):
    for f in fields(rule):
        value = getattr(rule, f.name)
        if isinstance(value, Rule):
            yield value
        elif isinstance(value, tuple):
            for item in value:
                if isinstance(item, Rule):
                    yield item
                elif isinstance(item, RuleAmendment):
                    yield item.rule


def _dependencies(rule, max_depth, level=1, active=None):
    if level > max_depth:
        raise InvalidDateRuleError("Rule nesting exceeds maximum recursion depth.")
    active = set() if active is None else active
    if id(rule) in active:
        raise CircularDateRuleError("Rule objects contain a circular composition.")
    active.add(id(rule))
    try:
        result = set(rule._own_dependencies())
        for child in _children(rule):
            result.update(_dependencies(child, max_depth, level + 1, active))
        return result
    finally:
        active.remove(id(rule))


def _plan(events, targets, max_depth):
    if isinstance(targets, str):
        targets = (targets,)
    required, pending = set(), list(events if targets is None else targets)
    dependencies = {}
    while pending:
        name = pending.pop()
        if name in required:
            continue
        if name not in events:
            raise InvalidDateRuleError(f"Unknown event dependency {name!r}.")
        required.add(name)
        dependencies[name] = set(events[name].dependencies(max_depth=max_depth))
        pending.extend(dependencies[name])
    incoming = {name: len(dependencies[name]) for name in required}
    outgoing = {name: set() for name in required}
    for name, deps in dependencies.items():
        for dep in deps:
            outgoing[dep].add(name)
    ready = [name for name, count in incoming.items() if count == 0]
    heapq.heapify(ready)
    order, levels = [], {}
    while ready:
        name = heapq.heappop(ready)
        levels[name] = 1 + max((levels[dep] for dep in dependencies[name]), default=0)
        if levels[name] > max_depth:
            raise InvalidDateRuleError("Event dependency chain exceeds maximum recursion depth.")
        order.append(name)
        for target in sorted(outgoing[name]):
            incoming[target] -= 1
            if incoming[target] == 0:
                heapq.heappush(ready, target)
    if len(order) != len(required):
        raise CircularDateRuleError("Circular event dependencies: " + ', '.join(sorted(required - set(order))))
    return tuple(order)


class _Evaluation:
    def __init__(self, context):
        self.context = context
        self.trace, self.events, self.order = [], {}, []
        self.anchor, self.effective_date = None, None
        self.active, self.event_name = set(), None
        self.calendar_stack = []
        self.calendar_snapshots = {}
        self.extensions = dict(context.extensions._handlers) if context.extensions is not None else {}

    def as_date(self, value):
        if type(value) is date:
            return value
        if isinstance(value, YearMonth):
            return value.start_date
        if isinstance(value, YearQuarter):
            return date(value.year, (value.quarter - 1) * 3 + 1, 1)
        if isinstance(value, DateRange):
            return value.start
        if isinstance(value, UTCTimestamp):
            calendar = self.calendar_stack[-1][1] if self.calendar_stack else self.context.calendar
            return value.value.astimezone(get_timezone(_calendar_timezone(calendar, self.context.timezone))).date()
        raise InvalidDateRuleError("A scalar date/period/absolute timestamp is required at this rule step.")

    def calendar(self, rule):
        if rule.calendar_id is None:
            calendar = self.calendar_stack[-1][1] if self.calendar_stack else self.context.calendar
        else:
            if rule.calendar_id not in self.context.calendars:
                raise InvalidDateRuleError(f"Unknown calendar {rule.calendar_id!r}.")
            calendar = self.context.calendars[rule.calendar_id]
        if self.context.as_of is not None:
            if isinstance(calendar, CalendarDefinition):
                if id(calendar) not in self.calendar_snapshots:
                    self.calendar_snapshots[id(calendar)] = calendar.snapshot(self.context.as_of)
                calendar = self.calendar_snapshots[id(calendar)]
            elif isinstance(calendar, CalendarSnapshot) and calendar.as_of != self.context.as_of:
                raise InvalidDateRuleError("Calendar snapshot as_of conflicts with the rule context.")
        return calendar

    def calendar_info(self, rule):
        calendar = self.calendar(rule)
        selector = rule.calendar_id or (self.calendar_stack[-1][0] if self.calendar_stack else None)
        info = {'id': selector or getattr(calendar, 'calendar_id', None), 'version': getattr(calendar, 'version', None)}
        if calendar is None or isinstance(calendar, bd.BusinessDayCalendar):
            rules = bd.BusinessDayCalendar() if calendar is None else calendar
            info['working_week_rules'] = {name: _encode(getattr(rules, name)) if name != 'weekmask' else rules.weekmask.to_bitstring()
                for name in ('weekmask', 'valid_from', 'valid_to')}
            info['working_week_rules'].update({name: [day.isoformat() for day in sorted(getattr(rules, name))]
                                               for name in ('holidays', 'working_days', 'closures')})
            info['working_week_rules']['weekmask_changes'] = [[day.isoformat(), mask.to_bitstring()] for day, mask in rules.weekmask_changes]
        elif callable(getattr(calendar, 'definition_hash', None)):
            info['definition_hash'] = calendar.definition_hash()
        elif getattr(calendar, 'snapshot_hash', None):
            info['snapshot_hash'] = calendar.snapshot_hash
        return _freeze(info)

    def source(self, rule, anchor, depth):
        source = getattr(rule, 'source', None)
        return anchor if source is None else self.run(source, anchor, depth + 1)

    def events_from(self, definitions, targets=None):
        for name in _plan(definitions, targets, self.context.max_depth):
            self.event_name = name
            self.events[name] = self.run(definitions[name], self.anchor, 1)
            self.order.append(name)
        self.event_name = None

    def run(self, rule, anchor, depth):
        if not isinstance(rule, Rule):
            raise TypeError("Expected a Rule.")
        if self.anchor is None:
            self.anchor = anchor
            self.effective_date = self.context.effective_date or self.as_date(anchor)
        if depth > self.context.max_depth:
            raise InvalidDateRuleError("Rule evaluation exceeds maximum recursion depth.")
        if id(rule) in self.active:
            raise CircularDateRuleError("Circular rule composition during evaluation.")
        self.active.add(id(rule))
        details = {}
        scoped = False
        try:
            details['parameters'] = rule.to_dict()['parameters']
            calendar = self.calendar_info(rule)
            selector = rule.calendar_id or (self.calendar_stack[-1][0] if self.calendar_stack else None)
            self.calendar_stack.append((selector, self.calendar(rule)))
            scoped = True
            if rule.applicability is not None and not rule.applicability.matches(self.effective_date, self.context.parameters):
                raise InvalidDateRuleError("Rule is not applicable to this contract anchor/context.")
            value = _result_value(rule._apply(self, anchor, depth, details))
            self.trace.append(TraceStep(len(self.trace), self.event_name, type(rule).__name__, anchor, value, calendar, _freeze(details)))
            return value
        except Exception as error:
            self.trace.append(TraceStep(len(self.trace), self.event_name, type(rule).__name__, anchor, None,
                MappingProxyType({}), _freeze(dict(details, error=type(error).__name__, message=str(error))), 'error'))
            if isinstance(error, (InvalidDateRuleError, CircularDateRuleError, DateRuleEvaluationError)):
                raise
            raise DateRuleEvaluationError(f"{type(rule).__name__}: {error}", cause=error,
                details={'trace': [step.to_dict() for step in self.trace]}) from error
        finally:
            if scoped:
                self.calendar_stack.pop()
            self.active.remove(id(rule))

    def result(self, value, definition):
        canonical = json.dumps(definition, sort_keys=True, separators=(',', ':'), allow_nan=False)
        metadata = _freeze({'anchor': self.anchor, 'effective_date': self.effective_date, 'timezone': self.context.timezone,
                             'as_of': self.context.as_of, 'parameters': self.context.parameters,
                             'amendment_selection': 'latest declared publication' if self.context.as_of is None else 'published at or before as_of'})
        return RuleResult(value, tuple(self.trace), MappingProxyType(dict(self.events)), tuple(self.order),
                          _freeze(definition), hashlib.sha256(canonical.encode()).hexdigest(), metadata)


def _result_value(value):
    if value is None or type(value) is date or isinstance(value, UTCTimestamp):
        return value
    if type(value) is datetime:
        return UTCTimestamp(value)
    if isinstance(value, (tuple, list)):
        result = tuple(_result_value(item) for item in value)
        if any(type(item) not in (date, UTCTimestamp) for item in result) or len({type(item) for item in result}) > 1:
            raise InvalidDateRuleError("Rule series require homogeneous scalar temporal values.")
        return result
    raise InvalidDateRuleError("A rule must return a date, absolute timestamp, temporal series, or explicit None.")


@dataclass(frozen=True, slots=True)
class RuleGraph:
    events: Mapping[str, Rule]

    def __post_init__(self):
        if not isinstance(self.events, Mapping):
            raise TypeError("Graph events must be a mapping.")
        definitions = {_text(k): v for k, v in self.events.items()}
        if len(definitions) != len(self.events) or not all(isinstance(v, Rule) for v in definitions.values()):
            raise InvalidDateRuleError("Graph event names must be unique after normalisation and values must be Rules.")
        object.__setattr__(self, 'events', MappingProxyType(definitions))
        _plan(self.events, None, 128)

    def topological_order(self, *, targets=None, max_depth=64):
        return _plan(self.events, targets, _depth(max_depth))

    def evaluate(self, anchor, calendar=None, *, context=None, targets=None):
        context = _context(anchor, calendar, context)
        if context.events:
            raise InvalidDateRuleError("A RuleGraph supplies its own event definitions; omit context.events.")
        evaluator = _Evaluation(context)
        evaluator.anchor, evaluator.effective_date = anchor, context.effective_date or evaluator.as_date(anchor)
        evaluator.events_from(self.events, targets)
        return evaluator.result(MappingProxyType(dict(evaluator.events)), self.to_dict())

    def to_dict(self):
        return {'schema_version': 1, 'events': {name: self.events[name].to_dict() for name in sorted(self.events)}}

    def to_json(self):
        return json.dumps(self.to_dict(), sort_keys=True, separators=(',', ':'), allow_nan=False)

    def inspect(self, *, max_depth=64):
        order = self.topological_order(max_depth=max_depth)
        return {'event_order': order, 'dependencies': {name: self.events[name].dependencies(max_depth=max_depth) for name in order},
                'definitions': self.to_dict()}


def _plain(value):
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _encode(value):
    if isinstance(value, Rule):
        return {'$rule': value.to_dict()}
    if isinstance(value, (RuleApplicability, RuleCondition, RuleAmendment)):
        return {'$type': type(value).__name__, 'fields': {f.name: _encode(getattr(value, f.name)) for f in fields(value)}}
    if isinstance(value, Mapping):
        return {'$map': {key: _encode(value[key]) for key in sorted(value)}}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    if isinstance(value, UTCTimestamp):
        return {'$type': 'UTCTimestamp', 'value': value.isoformat()}
    if type(value) is date or type(value) is time:
        return {'$type': type(value).__name__, 'value': value.isoformat()}
    if isinstance(value, Decimal):
        return {'$type': 'Decimal', 'value': str(value)}
    if isinstance(value, (YearMonth, YearQuarter)):
        return {'$type': type(value).__name__, 'value': str(value)}
    if isinstance(value, DateRange):
        return {'$type': 'DateRange', 'start': value.start.isoformat(), 'end': value.end.isoformat()}
    if isinstance(value, (BusinessDayConvention, EndOfMonthPolicy, AmbiguousTimePolicy, NonexistentTimePolicy)):
        return value.value
    if value is None or type(value) in (str, int, float, bool):
        if isinstance(value, float) and not math.isfinite(value):
            raise InvalidDateRuleError("Cannot serialise nonfinite values.")
        return value
    raise InvalidDateRuleError(f"Cannot serialise {type(value).__name__}.")


_RULE_TYPES = {cls.__name__: cls for cls in (
    FixedDateRule, FixedDayOfMonthRule, MonthStartRule, MonthEndRule, QuarterStartRule, QuarterEndRule,
    YearStartRule, YearEndRule, NthWeekdayRule, LastWeekdayRule, NthBusinessDayRule, FirstBusinessDayRule,
    LastBusinessDayRule, CalendarDayOffsetRule, BusinessDayOffsetRule, TradingDayOffsetRule, MonthOffsetRule,
    QuarterOffsetRule, YearOffsetRule, EventRelativeRule, AdjustmentRule, ConditionalRule, MinimumDateRule,
    MaximumDateRule, SequenceRule, OverrideRule, EffectiveDatedRule, RecurrenceRule, CutoffTimeRule, CustomDateRule,
)}


def _decode(value, depth, limit, data_depth=0):
    if data_depth > limit:
        raise InvalidDateRuleError("Serialised parameters exceed maximum nesting depth.")
    if isinstance(value, list):
        return tuple(_decode(item, depth, limit, data_depth + 1) for item in value)
    if not isinstance(value, dict):
        return _freeze(value)
    if set(value) == {'$rule'}:
        return _read_rule(value['$rule'], depth + 1, limit)
    if set(value) == {'$map'} and isinstance(value['$map'], dict):
        return {key: _decode(item, depth, limit, data_depth + 1) for key, item in value['$map'].items()}
    kind = value.get('$type')
    if kind in {'RuleApplicability', 'RuleCondition', 'RuleAmendment'} and set(value) == {'$type', 'fields'}:
        cls = {'RuleApplicability': RuleApplicability, 'RuleCondition': RuleCondition, 'RuleAmendment': RuleAmendment}[kind]
        return cls(**{key: _decode(item, depth, limit, data_depth + 1) for key, item in value['fields'].items()})
    if set(value) == {'$type', 'value'}:
        constructors = {'date': date.fromisoformat, 'time': time.fromisoformat, 'UTCTimestamp': UTCTimestamp.from_iso,
                        'Decimal': Decimal, 'YearMonth': YearMonth.from_str, 'YearQuarter': YearQuarter.from_str}
        if kind in constructors:
            return constructors[kind](value['value'])
    if kind == 'DateRange' and set(value) == {'$type', 'start', 'end'}:
        return DateRange(date.fromisoformat(value['start']), date.fromisoformat(value['end']))
    raise InvalidDateRuleError("Unknown or malformed declarative value; executable payloads are not supported.")


def _read_rule(payload, depth, limit):
    if depth > limit:
        raise InvalidDateRuleError("Serialised rule exceeds maximum recursion depth.")
    if not isinstance(payload, dict) or set(payload) != {'schema_version', 'type', 'parameters'} or type(payload['schema_version']) is not int or payload['schema_version'] != 1:
        raise InvalidDateRuleError("Unsupported or malformed rule schema.")
    if payload['type'] not in _RULE_TYPES or not isinstance(payload['parameters'], dict):
        raise InvalidDateRuleError("Unknown rule type or malformed parameters.")
    cls = _RULE_TYPES[payload['type']]
    return cls(**{key: _decode(value, depth, limit) for key, value in payload['parameters'].items()})


def rule_from_dict(payload, *, max_depth=64):
    try:
        return _read_rule(payload, 1, _depth(max_depth))
    except InvalidDateRuleError:
        raise
    except (TypeError, ValueError, KeyError, RecursionError) as error:
        raise InvalidDateRuleError(f"Invalid rule payload: {error}") from error


def rule_from_json(payload: str, *, max_depth=64):
    if not isinstance(payload, str) or len(payload) > 1_000_000:
        raise InvalidDateRuleError("Rule JSON must be a string of at most 1,000,000 characters.")
    try:
        parsed = json.loads(payload, object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError) as error:
        raise InvalidDateRuleError("Malformed rule JSON.") from error
    return rule_from_dict(parsed, max_depth=max_depth)


def graph_from_dict(payload, *, max_depth=64):
    if not isinstance(payload, dict) or set(payload) != {'schema_version', 'events'} or type(payload['schema_version']) is not int or payload['schema_version'] != 1 or not isinstance(payload['events'], dict):
        raise InvalidDateRuleError("Unsupported or malformed rule graph schema.")
    graph = RuleGraph({name: rule_from_dict(rule, max_depth=max_depth) for name, rule in payload['events'].items()})
    graph.topological_order(max_depth=max_depth)
    return graph


def graph_from_json(payload: str, *, max_depth=64):
    if not isinstance(payload, str) or len(payload) > 1_000_000:
        raise InvalidDateRuleError("Graph JSON must be a string of at most 1,000,000 characters.")
    try:
        parsed = json.loads(payload, object_pairs_hook=_unique_pairs)
    except (ValueError, RecursionError) as error:
        raise InvalidDateRuleError("Malformed graph JSON.") from error
    return graph_from_dict(parsed, max_depth=max_depth)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidDateRuleError(f"Duplicate JSON key {key!r}.")
        result[key] = value
    return result


def inspect_rule(rule: Rule, *, max_depth=64):
    if not isinstance(rule, Rule):
        raise TypeError("Expected a Rule.")
    return {'type': type(rule).__name__, 'dependencies': rule.dependencies(max_depth=max_depth), 'definition': rule.to_dict()}


__all__ = tuple(_RULE_TYPES) + (
    'Rule', 'RuleApplicability', 'RuleCondition', 'RuleAmendment', 'RuleContext', 'RuleGraph', 'RuleRegistry',
    'RuleResult', 'RuleValue', 'TraceStep', 'InvalidRuleDateError', 'rule_from_dict', 'rule_from_json',
    'graph_from_dict', 'graph_from_json', 'inspect_rule',
)
