"""Versioned calendar algebra on explicit date bases and absolute time windows.

Date eligibility never assumes that a common date label is a common instant.
Holiday predicates combine exclusions (the De Morgan dual of eligibility).
Difference and symmetric difference are binary; K-of-N generalises thresholds.
Providers are evaluated eagerly so failures cannot disappear behind a short circuit.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256
from inspect import Parameter, signature
import json
from typing import Callable

from .enums import AmbiguousTimePolicy, CalendarCombination, NonexistentTimePolicy
from .exceptions import InvalidCalendarError
from .timezones import get_timezone, localise
from .types import IntervalSet, TimeInterval, UTCTimestamp


_DATE_METHODS = {"business": "is_business_day", "settlement": "is_settlement_day",
                 "trading": "is_trading_day", "holiday": "is_holiday"}


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Calendar identifiers and versions must be nonempty strings.")
    return value


def _day(value):
    if type(value) is not date:
        raise TypeError("Date combinations require an exact Gregorian date.")
    return value


def _utc(value):
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


@dataclass(frozen=True, slots=True)
class CalendarDateBasis:
    """An explicit civil-date grid.

    same_date passes one YYYY-MM-DD label to every component. anchor_instant
    localises anchor_time in timezone, then projects that SAME instant into each
    component timezone. Nested anchor bases preserve the parent anchor instant;
    a nested same_date basis deliberately switches back to civil-label semantics.
    """
    timezone: str
    mode: str = "same_date"
    anchor_time: time = time(12)
    ambiguous: AmbiguousTimePolicy = AmbiguousTimePolicy.RAISE
    nonexistent: NonexistentTimePolicy = NonexistentTimePolicy.RAISE

    def __post_init__(self):
        get_timezone(self.timezone)
        if self.mode not in {"same_date", "anchor_instant"}:
            raise ValueError("Date basis must be same_date or anchor_instant.")
        if type(self.anchor_time) is not time or self.anchor_time.tzinfo is not None:
            raise TypeError("anchor_time must be a naive wall-clock time.")
        object.__setattr__(self, "ambiguous", AmbiguousTimePolicy.from_wire(self.ambiguous))
        object.__setattr__(self, "nonexistent", NonexistentTimePolicy.from_wire(self.nonexistent))


@dataclass(frozen=True, slots=True)
class CalendarComponent:
    """A pinned component identity and explicit provider interface mapping.

    Providers without their own version (e.g. frozen BusinessDayCalendar objects)
    use this declared snapshot version. Versioned providers are checked on every
    query. Map settlement_method='is_business_day' only when explicitly intended.
    """
    calendar_id: str
    version: str
    calendar: object
    timezone: str | None = None
    business_method: str = "is_business_day"
    settlement_method: str = "is_settlement_day"
    trading_method: str = "is_trading_day"
    holiday_method: str = "is_holiday"
    session_method: str = "session_intervals"

    def __post_init__(self):
        _text(self.calendar_id)
        _text(self.version)
        for name in (self.business_method, self.settlement_method, self.trading_method,
                     self.holiday_method, self.session_method):
            if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
                raise ValueError("Provider method mappings must name public methods.")
        inferred = getattr(self.calendar, "timezone", None)
        if isinstance(self.calendar, CompositeCalendar):
            inferred = self.calendar.date_basis.timezone
            if (any(name not in _DATE_METHODS.values() for name in (self.business_method, self.settlement_method,
                    self.trading_method, self.holiday_method)) or self.session_method != "session_intervals"):
                raise InvalidCalendarError("Nested composites require canonical eligibility/session method mappings.")
        if self.timezone is not None and inferred is not None and str(self.timezone) != str(inferred):
            raise InvalidCalendarError("Component timezone disagrees with its provider.")
        zone = inferred if self.timezone is None else self.timezone
        if zone is not None:
            get_timezone(zone)
            object.__setattr__(self, "timezone", str(zone))
        _check_component(self)


def _check_component(component):
    identifier = getattr(component.calendar, "calendar_id", component.calendar_id)
    version = getattr(component.calendar, "version", component.version)
    if identifier != component.calendar_id or str(version) != component.version:
        raise InvalidCalendarError("Component identity/version differs from its pinned snapshot.")


@dataclass(frozen=True, slots=True)
class CompositeCalendar:
    calendar_id: str
    components: tuple[CalendarComponent, ...]
    date_basis: CalendarDateBasis
    operation: CalendarCombination = CalendarCombination.INTERSECTION
    version: str = "1"
    k: int | None = None
    predicate: Callable[[tuple[bool, ...]], bool] | None = None
    predicate_id: str | None = None
    predicate_version: str | None = None
    max_depth: int = 64

    def __post_init__(self):
        _text(self.calendar_id)
        _text(self.version)
        object.__setattr__(self, "components", tuple(self.components))
        object.__setattr__(self, "operation", CalendarCombination.from_wire(self.operation))
        if not isinstance(self.date_basis, CalendarDateBasis):
            raise TypeError("An explicit CalendarDateBasis is required.")
        if type(self.max_depth) is not int or not 1 <= self.max_depth <= 128:
            raise ValueError("max_depth must be an integer in 1..128.")
        if not self.components or any(not isinstance(c, CalendarComponent) for c in self.components):
            raise InvalidCalendarError("A composite requires at least one CalendarComponent.")
        identities = [(c.calendar_id, c.version) for c in self.components]
        if len(set(identities)) != len(identities) or len({id(c.calendar) for c in self.components}) != len(self.components):
            raise InvalidCalendarError("Repeated components cannot receive multiple votes.")
        if self.operation in {CalendarCombination.DIFFERENCE, CalendarCombination.SYMMETRIC_DIFFERENCE} and len(self.components) != 2:
            raise InvalidCalendarError("Difference and symmetric difference require exactly two components.")
        if self.operation == CalendarCombination.K_OF_N:
            if type(self.k) is not int or not 1 <= self.k <= len(self.components):
                raise ValueError("k must lie in 1..N.")
        elif self.k is not None:
            raise ValueError("k applies only to K-of-N combinations.")
        if self.operation == CalendarCombination.CUSTOM:
            if not callable(self.predicate):
                raise TypeError("CUSTOM combinations require an explicit trusted predicate.")
            _text(self.predicate_id)
            _text(self.predicate_version)
        elif any(v is not None for v in (self.predicate, self.predicate_id, self.predicate_version)):
            raise ValueError("Custom predicate metadata applies only to CUSTOM combinations.")
        dependency_graph(self)

    def is_business_day(self, day, *, as_of=None):
        return evaluate_date(self, day, as_of=as_of).eligible

    def is_settlement_day(self, day, *, as_of=None):
        return evaluate_date(self, day, kind="settlement", as_of=as_of).eligible

    def is_trading_day(self, day, *, as_of=None):
        return evaluate_date(self, day, kind="trading", as_of=as_of).eligible

    def is_holiday(self, day, *, as_of=None):
        return evaluate_date(self, day, kind="holiday", as_of=as_of).eligible

    def session_intervals(self, start, end, *, permission="execution", as_of=None):
        return combine_sessions(self, start, end, permission=permission, as_of=as_of)


def dependency_graph(calendar):
    """Return ordered (id,version) edges; validate cycles, depth and version drift.

    A shared dependency is legal. Two objects claiming the same id/version are
    rejected, preventing ambiguous configuration and double attribution.
    """
    graph, active, definitions = {}, set(), {}
    def walk(node, key, remaining):
        if remaining < 0:
            raise InvalidCalendarError("Maximum composite dependency depth exceeded.")
        identity = id(node)
        if identity in active:
            raise InvalidCalendarError("Circular calendar dependency detected.")
        if key in definitions:
            if definitions[key] is not node:
                raise InvalidCalendarError("Conflicting definitions claim the same calendar identity/version.")
            return
        definitions[key] = node
        active.add(identity)
        edges = ()
        if isinstance(node, CompositeCalendar):
            remaining = min(remaining, node.max_depth)
            edges = tuple((c.calendar_id, c.version) for c in node.components)
            for component in node.components:
                _check_component(component)
                walk(component.calendar, (component.calendar_id, component.version), remaining - 1)
        graph[key] = edges
        active.remove(identity)
    walk(calendar, (calendar.calendar_id, calendar.version), calendar.max_depth)
    return graph


def component_versions(calendar):
    return tuple(dependency_graph(calendar))


def calendar_fingerprint(calendar):
    """Stable rule/identity fingerprint. Versions identify provider snapshots.

    It is not a checksum of arbitrary provider code or external reference data.
    Custom predicate identity/version are explicit rather than callback reprs.
    """
    dependency_graph(calendar)
    def payload(node):
        basis = node.date_basis
        return dict(id=node.calendar_id, version=node.version, operation=node.operation.value, k=node.k,
            basis=[basis.mode, basis.timezone, basis.anchor_time.isoformat(), basis.ambiguous.value, basis.nonexistent.value],
            predicate=[node.predicate_id, node.predicate_version], max_depth=node.max_depth,
            components=[dict(id=c.calendar_id, version=c.version, timezone=c.timezone,
                methods=[c.business_method, c.settlement_method, c.trading_method, c.holiday_method, c.session_method],
                composite=payload(c.calendar) if isinstance(c.calendar, CompositeCalendar) else None) for c in node.components])
    return sha256(json.dumps(payload(calendar), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _combine(calendar, values):
    operation = calendar.operation
    if operation == CalendarCombination.INTERSECTION:
        return all(values)
    if operation == CalendarCombination.UNION:
        return any(values)
    if operation == CalendarCombination.DIFFERENCE:
        return values[0] and not values[1]
    if operation == CalendarCombination.SYMMETRIC_DIFFERENCE:
        return values[0] != values[1]
    if operation == CalendarCombination.K_OF_N:
        return sum(values) >= calendar.k
    result = calendar.predicate(tuple(values))
    if type(result) is not bool:
        raise TypeError("Custom eligibility predicates must return bool.")
    return result


def _invoke(component, method_name, *args, as_of=None, **kwargs):
    method = getattr(component.calendar, method_name, None)
    if not callable(method):
        raise InvalidCalendarError(f"Component {component.calendar_id} requires an explicit {method_name} provider.")
    if as_of is not None:
        parameters = signature(method).parameters
        if "as_of" in parameters or any(p.kind == Parameter.VAR_KEYWORD for p in parameters.values()):
            kwargs["as_of"] = as_of
    return method(*args, **kwargs)


@dataclass(frozen=True, slots=True)
class EligibilityResult:
    calendar_id: str
    version: str
    date: date
    eligible: bool
    kind: str
    components: tuple[EligibilityResult, ...] = ()


def evaluate_date(calendar, day, *, kind="business", as_of=None):
    """Evaluate all components with an immutable audit of mapped dates and versions.

    Holiday queries combine exclusion indicators, not weekend eligibility. For
    intersection eligibility, any component holiday excludes the composite;
    for union eligibility, all component holiday exclusions are required.
    """
    dependency_graph(calendar)
    day = _day(day)
    if kind not in {"business", "settlement", "trading", "holiday"}:
        raise ValueError("Unknown date eligibility kind.")
    cutoff = None if as_of is None else _utc(as_of)
    memo = {}
    def evaluate(node, label, query_kind, anchor=None):
        cache_key = (id(node), label, query_kind, anchor)
        if cache_key in memo:
            return memo[cache_key]
        basis = node.date_basis
        if basis.mode == "anchor_instant" and anchor is None:
            anchor = localise(datetime.combine(label, basis.anchor_time), basis.timezone,
                              ambiguous=basis.ambiguous, nonexistent=basis.nonexistent)
        results = []
        for component in node.components:
            mapped = label
            if basis.mode == "anchor_instant":
                if component.timezone is None:
                    raise InvalidCalendarError("Instant-based date projection requires every component timezone.")
                mapped = anchor.value.astimezone(get_timezone(component.timezone)).date()
            method = getattr(component, f"{query_kind}_method")
            if isinstance(component.calendar, CompositeCalendar):
                child_kind = next(key for key, value in _DATE_METHODS.items() if value == method)
                result = evaluate(component.calendar, mapped, child_kind, anchor if basis.mode == "anchor_instant" else None)
            else:
                value = _invoke(component, method, mapped, as_of=cutoff)
                if type(value) is not bool:
                    raise TypeError("Calendar date predicates must return bool.")
                result = EligibilityResult(component.calendar_id, component.version, mapped, value, query_kind)
            results.append(result)
        flags = tuple(r.eligible for r in results)
        eligible = not _combine(node, tuple(not v for v in flags)) if query_kind == "holiday" else _combine(node, flags)
        result = EligibilityResult(node.calendar_id, node.version, label, eligible, query_kind, tuple(results))
        memo[cache_key] = result
        return result
    return evaluate(calendar, day, kind)


def _session_set(value, domain):
    windows = value if isinstance(value, IntervalSet) else IntervalSet(value)
    if any(not isinstance(iv, TimeInterval) for iv in windows.intervals):
        raise TypeError("Session combinations require absolute TimeIntervals.")
    return windows.intersection(IntervalSet((domain,)))


def _sweep(calendar, inputs, domain):
    events = {domain.start: [], domain.end: []}
    for index, windows in enumerate(inputs):
        for window in windows.intervals:
            events.setdefault(window.start, []).append((index, 1))
            events.setdefault(window.end, []).append((index, -1))
    points = sorted(events)
    counts, result = [0] * len(inputs), []
    for start, end in zip(points, points[1:]):
        for index, change in events[start]:
            counts[index] += change
        if _combine(calendar, tuple(count > 0 for count in counts)):
            result.append(TimeInterval(start, end))
    return IntervalSet(result)


def combine_sessions(calendar, start, end, *, permission="execution", as_of=None):
    """Combine permission windows in the absolute half-open [start,end) domain.

    Timezone/date-basis conversions never re-label or shift physical instants.
    Empty regions are included only if an explicit custom predicate permits them.
    """
    dependency_graph(calendar)
    if permission not in {"execution", "order_entry", "order_cancel"}:
        raise ValueError("Select an explicit execution, order_entry or order_cancel permission.")
    domain = TimeInterval(_utc(start), _utc(end))
    if domain.is_empty():
        return IntervalSet(())
    cutoff = None if as_of is None else _utc(as_of)
    memo = {}
    def evaluate(node):
        if id(node) in memo:
            return memo[id(node)]
        inputs = []
        for component in node.components:
            if isinstance(component.calendar, CompositeCalendar):
                windows = evaluate(component.calendar)
            else:
                windows = _invoke(component, component.session_method, domain.start, domain.end,
                                  permission=permission, as_of=cutoff)
            inputs.append(_session_set(windows, domain))
        result = _sweep(node, inputs, domain)
        memo[id(node)] = result
        return result
    return evaluate(calendar)


def combine_calendars(calendar_id, components, *, date_basis, operation="intersection", **options):
    return CompositeCalendar(calendar_id, tuple(components), date_basis, operation=operation, **options)


def session_intersection(calendar, start, end, **options):
    from dataclasses import replace
    return combine_sessions(replace(calendar, operation=CalendarCombination.INTERSECTION, k=None,
        predicate=None, predicate_id=None, predicate_version=None), start, end, **options)


def session_union(calendar, start, end, **options):
    from dataclasses import replace
    return combine_sessions(replace(calendar, operation=CalendarCombination.UNION, k=None,
        predicate=None, predicate_id=None, predicate_version=None), start, end, **options)


def combine_settlement_calendars(calendar_id, components, *, date_basis, **options):
    """Joint settlement eligibility; components must expose explicit settlement methods."""
    return combine_calendars(calendar_id, components, date_basis=date_basis, operation="intersection", **options)


def combine_holiday_calendars(calendar_id, components, *, date_basis, **options):
    """Any component holiday excludes joint eligibility; query with is_holiday()."""
    return combine_calendars(calendar_id, components, date_basis=date_basis, operation="intersection", **options)


__all__ = ["CalendarDateBasis", "CalendarComponent", "CompositeCalendar", "EligibilityResult",
    "combine_calendars", "combine_settlement_calendars", "combine_holiday_calendars", "evaluate_date",
    "combine_sessions", "session_intersection", "session_union", "dependency_graph", "component_versions", "calendar_fingerprint"]
