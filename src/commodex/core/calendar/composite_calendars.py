"""Versioned calendar algebra on explicit date bases and absolute time windows.

Date eligibility never assumes that a common date label is a common instant.
Holiday predicates combine exclusions (the De Morgan dual of eligibility).
Difference and symmetric difference are binary; K-of-N generalises thresholds.
Exclusive eligibility means exactly one vote (not odd parity); majority requires
strictly more than half. Publication/recording timestamps remain attached to
component pins; an unknown timestamp remains None rather than invented evidence.
Providers are evaluated eagerly so failures cannot disappear behind a short circuit.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from hashlib import sha256
from inspect import Parameter, signature
from threading import RLock

from .enums import AmbiguousTimePolicy, CalendarCombination, NonexistentTimePolicy
from .exceptions import InvalidCalendarError
from .timezones import get_timezone, localise
from .types import CalendarDefinition, IntervalSet, TimeInterval, UTCTimestamp

_DATE_METHODS = {
    "business": "is_business_day",
    "settlement": "is_settlement_day",
    "trading": "is_trading_day",
    "holiday": "is_holiday",
}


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


def _published(calendar):
    source = getattr(calendar, "definition", calendar)
    value = getattr(
        source,
        "published_at",
        getattr(getattr(source, "provenance", None), "published_at", None),
    )
    return None if value is None else _utc(value)


def _cutoff(calendar, as_of):
    pinned = calendar.as_of
    cutoff = None if as_of is None else _utc(as_of)
    if pinned is not None and cutoff is not None and pinned != cutoff:
        raise InvalidCalendarError(
            "Composite cutoff conflicts with its pinned snapshot."
        )
    cutoff = pinned if cutoff is None else cutoff
    # A nested pinned calendar must never lose its cutoff when traversed through
    # an unpinned parent. Conflicting pins are rejected rather than reconciled.
    stack, seen, pins = [calendar], set(), set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if node.as_of is not None:
            pins.add(node.as_of)
        for component in node.components:
            component_pin = getattr(component.calendar, "as_of", None)
            if component_pin is not None:
                pins.add(_utc(component_pin))
            if isinstance(component.calendar, CompositeCalendar):
                stack.append(component.calendar)
    if cutoff is not None:
        pins.add(cutoff)
    if len(pins) > 1:
        raise InvalidCalendarError("Nested composite snapshot cutoffs conflict.")
    if pins:
        cutoff = next(iter(pins))
    if cutoff is not None:
        for publication in (
            calendar.published_at,
            getattr(calendar.predicate, "published_at", None),
        ):
            if publication is not None and publication > cutoff:
                raise InvalidCalendarError(
                    "Composite definition/predicate was not available at as_of."
                )
    return cutoff


@dataclass(frozen=True, slots=True)
class RegisteredCompositePredicate:
    name: str
    version: str
    callback: Callable
    published_at: UTCTimestamp | None = None

    def __post_init__(self):
        _text(self.name)
        _text(self.version)
        if not callable(self.callback):
            raise TypeError("Composite predicate must be callable.")
        if self.published_at is not None:
            object.__setattr__(self, "published_at", _utc(self.published_at))

    def __call__(self, flags):
        result = self.callback(tuple(flags))
        if type(result) is not bool:
            raise TypeError("Composite predicates must return bool.")
        return result


class CompositePredicateRegistry:
    """Explicit local, versioned deterministic predicates; no payload code loading.

    Determinism is a registration contract. Published calendars retain the frozen
    registration, so later registrations cannot replace its callback/version.
    """

    def __init__(self):
        self._entries, self._lock = {}, RLock()

    def register(self, name, callback, *, version, published_at=None):
        record = RegisteredCompositePredicate(name, version, callback, published_at)
        with self._lock:
            key = (record.name, record.version)
            if key in self._entries:
                raise InvalidCalendarError(
                    "Composite predicate/version is already registered."
                )
            self._entries[key] = record
        return record

    def resolve(self, name, version):
        with self._lock:
            key = (_text(name), _text(version))
            if key not in self._entries:
                raise InvalidCalendarError(
                    "Composite predicate/version is not registered."
                )
            return self._entries[key]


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
        object.__setattr__(
            self, "ambiguous", AmbiguousTimePolicy.from_wire(self.ambiguous)
        )
        object.__setattr__(
            self, "nonexistent", NonexistentTimePolicy.from_wire(self.nonexistent)
        )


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
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None

    def __post_init__(self):
        _text(self.calendar_id)
        _text(self.version)
        publication = _published(self.calendar)
        declared = None if self.published_at is None else _utc(self.published_at)
        if declared is not None and publication is not None and declared < publication:
            raise InvalidCalendarError(
                "A component cannot predate its source publication."
            )
        object.__setattr__(
            self, "published_at", publication if declared is None else declared
        )
        recorded = self.recorded_at
        if recorded is None:
            recorded = getattr(
                self.calendar,
                "recorded_at",
                getattr(
                    getattr(self.calendar, "definition", None), "recorded_at", None
                ),
            )
        if recorded is not None:
            object.__setattr__(self, "recorded_at", _utc(recorded))
        for name in (
            self.business_method,
            self.settlement_method,
            self.trading_method,
            self.holiday_method,
            self.session_method,
        ):
            if (
                not isinstance(name, str)
                or not name.isidentifier()
                or name.startswith("_")
            ):
                raise ValueError("Provider method mappings must name public methods.")
        inferred = getattr(self.calendar, "timezone", None)
        if isinstance(self.calendar, CompositeCalendar):
            inferred = self.calendar.date_basis.timezone
            if (
                any(
                    name not in _DATE_METHODS.values()
                    for name in (
                        self.business_method,
                        self.settlement_method,
                        self.trading_method,
                        self.holiday_method,
                    )
                )
                or self.session_method != "session_intervals"
            ):
                raise InvalidCalendarError(
                    "Nested composites require canonical eligibility/session method mappings."
                )
        if (
            self.timezone is not None
            and inferred is not None
            and str(self.timezone) != str(inferred)
        ):
            raise InvalidCalendarError(
                "Component timezone disagrees with its provider."
            )
        zone = inferred if self.timezone is None else self.timezone
        if zone is not None:
            get_timezone(zone)
            object.__setattr__(self, "timezone", str(zone))
        _check_component(self)

    @property
    def available_at(self):
        known = tuple(
            value
            for value in (self.published_at, self.recorded_at)
            if value is not None
        )
        return max(known) if known else None


def _check_component(component):
    identifier = getattr(component.calendar, "calendar_id", component.calendar_id)
    version = getattr(component.calendar, "version", component.version)
    if identifier != component.calendar_id or str(version) != component.version:
        raise InvalidCalendarError(
            "Component identity/version differs from its pinned snapshot."
        )
    publication = _published(component.calendar)
    if publication is not None and (
        component.published_at is None or publication > component.published_at
    ):
        raise InvalidCalendarError(
            "Component source publication changed after it was pinned."
        )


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
    as_of: UTCTimestamp | None = None
    published_at: UTCTimestamp | None = None

    def __post_init__(self):
        _text(self.calendar_id)
        _text(self.version)
        for name in ("as_of", "published_at"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _utc(getattr(self, name)))
        object.__setattr__(self, "components", tuple(self.components))
        object.__setattr__(
            self, "operation", CalendarCombination.from_wire(self.operation)
        )
        if not isinstance(self.date_basis, CalendarDateBasis):
            raise TypeError("An explicit CalendarDateBasis is required.")
        if type(self.max_depth) is not int or not 1 <= self.max_depth <= 128:
            raise ValueError("max_depth must be an integer in 1..128.")
        if not self.components or any(
            not isinstance(c, CalendarComponent) for c in self.components
        ):
            raise InvalidCalendarError(
                "A composite requires at least one CalendarComponent."
            )
        identities = [(c.calendar_id, c.version) for c in self.components]
        if len(set(identities)) != len(identities) or len(
            {id(c.calendar) for c in self.components}
        ) != len(self.components):
            raise InvalidCalendarError(
                "Repeated components cannot receive multiple votes."
            )
        if (
            self.operation
            in {
                CalendarCombination.DIFFERENCE,
                CalendarCombination.SYMMETRIC_DIFFERENCE,
            }
            and len(self.components) != 2
        ):
            raise InvalidCalendarError(
                "Difference and symmetric difference require exactly two components."
            )
        if self.operation == CalendarCombination.K_OF_N:
            if type(self.k) is not int or not 1 <= self.k <= len(self.components):
                raise ValueError("k must lie in 1..N.")
        elif self.k is not None:
            raise ValueError("k applies only to K-of-N combinations.")
        if self.operation == CalendarCombination.CUSTOM:
            if not callable(self.predicate):
                raise TypeError(
                    "CUSTOM combinations require an explicit trusted predicate."
                )
            _text(self.predicate_id)
            _text(self.predicate_version)
            if isinstance(self.predicate, RegisteredCompositePredicate) and (
                self.predicate.name,
                self.predicate.version,
            ) != (self.predicate_id, self.predicate_version):
                raise InvalidCalendarError(
                    "Custom predicate identity/version conflicts with its registration."
                )
        elif any(
            v is not None
            for v in (self.predicate, self.predicate_id, self.predicate_version)
        ):
            raise ValueError(
                "Custom predicate metadata applies only to CUSTOM combinations."
            )
        dependency_graph(self)
        _cutoff(self, None)

    def _at(self, as_of):
        cutoff = _cutoff(self, as_of)
        return self if cutoff == self.as_of else replace(self, as_of=cutoff)

    def add_business_days(self, day, days, *, as_of=None, **options):
        from .business_days import add_business_days

        return add_business_days(day, days, self._at(as_of), **options)

    def business_day_distance(self, start, end, *, as_of=None, **options):
        from .business_days import business_day_distance

        return business_day_distance(start, end, self._at(as_of), **options)

    def adjust_business_day(
        self, day, convention="following", *, as_of=None, **options
    ):
        from .adjustments import adjust_date

        return adjust_date(day, convention, calendar=self._at(as_of), **options)

    def business_date_range(self, start, end=None, *, as_of=None, **options):
        from .business_days import business_date_range

        return business_date_range(start, end, self._at(as_of), **options)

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
                raise InvalidCalendarError(
                    "Conflicting definitions claim the same calendar identity/version."
                )
            return
        definitions[key] = node
        active.add(identity)
        edges = ()
        if isinstance(node, CompositeCalendar):
            remaining = min(remaining, node.max_depth)
            edges = tuple((c.calendar_id, c.version) for c in node.components)
            for component in node.components:
                _check_component(component)
                walk(
                    component.calendar,
                    (component.calendar_id, component.version),
                    remaining - 1,
                )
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
        return {
            "id": node.calendar_id,
            "version": node.version,
            "operation": node.operation.value,
            "k": node.k,
            "as_of": None if node.as_of is None else node.as_of.isoformat(),
            "published_at": None
            if node.published_at is None
            else node.published_at.isoformat(),
            "basis": [
                basis.mode,
                basis.timezone,
                basis.anchor_time.isoformat(),
                basis.ambiguous.value,
                basis.nonexistent.value,
            ],
            "predicate": [node.predicate_id, node.predicate_version],
            "max_depth": node.max_depth,
            "predicate_publication": None
            if getattr(node.predicate, "published_at", None) is None
            else node.predicate.published_at.isoformat(),
            "components": [
                {
                    "id": c.calendar_id,
                    "version": c.version,
                    "timezone": c.timezone,
                    "published_at": None
                    if c.published_at is None
                    else c.published_at.isoformat(),
                    "recorded_at": None
                    if c.recorded_at is None
                    else c.recorded_at.isoformat(),
                    "methods": [
                        c.business_method,
                        c.settlement_method,
                        c.trading_method,
                        c.holiday_method,
                        c.session_method,
                    ],
                    "composite": payload(c.calendar)
                    if isinstance(c.calendar, CompositeCalendar)
                    else None,
                }
                for c in node.components
            ],
        }

    return sha256(
        json.dumps(payload(calendar), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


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
    if operation == CalendarCombination.EXCLUSIVE:
        return sum(values) == 1
    if operation == CalendarCombination.MAJORITY:
        return sum(values) > len(values) // 2
    result = calendar.predicate(tuple(values))
    if type(result) is not bool:
        raise TypeError("Custom eligibility predicates must return bool.")
    return result


def _invoke(component, method_name, *args, as_of=None, **kwargs):
    provider = component.calendar
    if as_of is not None:
        if component.available_at is not None and component.available_at > as_of:
            raise InvalidCalendarError(
                "Component was not available at the calculation cutoff."
            )
        pinned = getattr(provider, "as_of", None)
        if pinned is not None and _utc(pinned) != as_of:
            raise InvalidCalendarError(
                "Component snapshot cutoff conflicts with composite as_of."
            )
        if isinstance(provider, CalendarDefinition):
            provider = provider.snapshot(as_of)
        elif callable(getattr(provider, "_at", None)):
            provider = provider._at(as_of)
    method = getattr(provider, method_name, None)
    if not callable(method):
        raise InvalidCalendarError(
            f"Component {component.calendar_id} requires an explicit {method_name} provider."
        )
    if as_of is not None:
        parameters = signature(method).parameters
        if "as_of" in parameters or any(
            p.kind == Parameter.VAR_KEYWORD for p in parameters.values()
        ):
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
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    available_at: UTCTimestamp | None = None
    as_of: UTCTimestamp | None = None

    def __post_init__(self):
        _text(self.calendar_id)
        _text(self.version)
        _day(self.date)
        if type(self.eligible) is not bool or self.kind not in _DATE_METHODS:
            raise TypeError(
                "Eligibility results require an actual bool and a known date kind."
            )
        parts = tuple(self.components)
        if any(not isinstance(part, EligibilityResult) for part in parts):
            raise TypeError("Eligibility components must retain their result records.")
        object.__setattr__(self, "components", parts)
        for name in ("published_at", "recorded_at", "available_at", "as_of"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _utc(getattr(self, name)))
        known = tuple(
            value
            for value in (
                self.published_at,
                self.recorded_at,
                *(part.available_at for part in parts),
            )
            if value is not None
        )
        if known and self.available_at is None:
            object.__setattr__(self, "available_at", max(known))
        if known and self.available_at < max(known):
            raise InvalidCalendarError(
                "Eligibility information availability cannot predate its sources."
            )
        if (
            self.as_of is not None
            and self.available_at is not None
            and self.available_at > self.as_of
        ):
            raise InvalidCalendarError(
                "Eligibility result uses information unavailable at as_of."
            )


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
    cutoff = _cutoff(calendar, as_of)
    memo = {}

    def evaluate(node, label, query_kind, anchor=None):
        _cutoff(node, cutoff)
        cache_key = (id(node), label, query_kind, anchor)
        if cache_key in memo:
            return memo[cache_key]
        basis = node.date_basis
        if basis.mode == "anchor_instant" and anchor is None:
            anchor = localise(
                datetime.combine(label, basis.anchor_time),
                basis.timezone,
                ambiguous=basis.ambiguous,
                nonexistent=basis.nonexistent,
            )
        results = []
        for component in node.components:
            if (
                cutoff is not None
                and component.available_at is not None
                and component.available_at > cutoff
            ):
                raise InvalidCalendarError(
                    "Component was not available at the calculation cutoff."
                )
            mapped = label
            if basis.mode == "anchor_instant":
                if component.timezone is None:
                    raise InvalidCalendarError(
                        "Instant-based date projection requires every component timezone."
                    )
                mapped = anchor.value.astimezone(
                    get_timezone(component.timezone)
                ).date()
            method = getattr(component, f"{query_kind}_method")
            if isinstance(component.calendar, CompositeCalendar):
                child_kind = next(
                    key for key, value in _DATE_METHODS.items() if value == method
                )
                result = evaluate(
                    component.calendar,
                    mapped,
                    child_kind,
                    anchor if basis.mode == "anchor_instant" else None,
                )
                availability = tuple(
                    value
                    for value in (component.available_at, result.available_at)
                    if value is not None
                )
                result = replace(
                    result,
                    published_at=component.published_at or result.published_at,
                    recorded_at=component.recorded_at or result.recorded_at,
                    available_at=max(availability) if availability else None,
                )
            else:
                value = _invoke(component, method, mapped, as_of=cutoff)
                if type(value) is not bool:
                    raise TypeError("Calendar date predicates must return bool.")
                result = EligibilityResult(
                    component.calendar_id,
                    component.version,
                    mapped,
                    value,
                    query_kind,
                    published_at=component.published_at,
                    recorded_at=component.recorded_at,
                    available_at=component.available_at,
                    as_of=cutoff,
                )
            results.append(result)
        flags = tuple(r.eligible for r in results)
        eligible = (
            not _combine(node, tuple(not v for v in flags))
            if query_kind == "holiday"
            else _combine(node, flags)
        )
        known = tuple(
            value
            for value in (
                *(result.available_at for result in results),
                getattr(node.predicate, "published_at", None),
            )
            if value is not None
        )
        available = (
            max((*known, node.published_at))
            if node.published_at is not None
            else max(known)
            if known
            else None
        )
        result = EligibilityResult(
            node.calendar_id,
            node.version,
            label,
            eligible,
            query_kind,
            tuple(results),
            published_at=node.published_at,
            available_at=available,
            as_of=cutoff,
        )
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
    for start, end in itertools.pairwise(points):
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
        raise ValueError(
            "Select an explicit execution, order_entry or order_cancel permission."
        )
    domain = TimeInterval(_utc(start), _utc(end))
    if domain.is_empty():
        return IntervalSet(())
    cutoff = _cutoff(calendar, as_of)
    memo = {}

    def evaluate(node):
        _cutoff(node, cutoff)
        if id(node) in memo:
            return memo[id(node)]
        inputs = []
        for component in node.components:
            if (
                cutoff is not None
                and component.available_at is not None
                and component.available_at > cutoff
            ):
                raise InvalidCalendarError(
                    "Component was not available at the calculation cutoff."
                )
            if isinstance(component.calendar, CompositeCalendar):
                windows = evaluate(component.calendar)
            else:
                windows = _invoke(
                    component,
                    component.session_method,
                    domain.start,
                    domain.end,
                    permission=permission,
                    as_of=cutoff,
                )
            inputs.append(_session_set(windows, domain))
        result = _sweep(node, inputs, domain)
        memo[id(node)] = result
        return result

    return evaluate(calendar)


def combine_calendars(
    calendar_id,
    components,
    *,
    date_basis,
    operation="intersection",
    predicate_registry=None,
    **options,
):
    if predicate_registry is not None:
        if (
            not isinstance(predicate_registry, CompositePredicateRegistry)
            or CalendarCombination.from_wire(operation) != CalendarCombination.CUSTOM
            or options.get("predicate") is not None
        ):
            raise InvalidCalendarError(
                "Registered predicates apply only to custom combinations without an inline predicate."
            )
        options["predicate"] = predicate_registry.resolve(
            options.get("predicate_id"), options.get("predicate_version")
        )
    return CompositeCalendar(
        calendar_id, tuple(components), date_basis, operation=operation, **options
    )


def session_intersection(calendar, start, end, **options):
    from dataclasses import replace

    return combine_sessions(
        replace(
            calendar,
            operation=CalendarCombination.INTERSECTION,
            k=None,
            predicate=None,
            predicate_id=None,
            predicate_version=None,
        ),
        start,
        end,
        **options,
    )


def session_union(calendar, start, end, **options):
    from dataclasses import replace

    return combine_sessions(
        replace(
            calendar,
            operation=CalendarCombination.UNION,
            k=None,
            predicate=None,
            predicate_id=None,
            predicate_version=None,
        ),
        start,
        end,
        **options,
    )


def combine_settlement_calendars(calendar_id, components, *, date_basis, **options):
    """Joint settlement eligibility; components must expose explicit settlement methods."""
    return combine_calendars(
        calendar_id,
        components,
        date_basis=date_basis,
        operation="intersection",
        **options,
    )


def combine_holiday_calendars(calendar_id, components, *, date_basis, **options):
    """Any component holiday excludes joint eligibility; query with is_holiday()."""
    return combine_calendars(
        calendar_id,
        components,
        date_basis=date_basis,
        operation="intersection",
        **options,
    )


__all__ = [
    "CalendarComponent",
    "CalendarDateBasis",
    "CompositeCalendar",
    "CompositePredicateRegistry",
    "EligibilityResult",
    "RegisteredCompositePredicate",
    "calendar_fingerprint",
    "combine_calendars",
    "combine_holiday_calendars",
    "combine_sessions",
    "combine_settlement_calendars",
    "component_versions",
    "dependency_graph",
    "evaluate_date",
    "session_intersection",
    "session_union",
]
