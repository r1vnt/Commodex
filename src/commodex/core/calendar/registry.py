"""Independent, transactional registries of immutable calendar definitions.

Identifiers are Commodex names, not exchange instrument symbology. Every module
function requires an explicit registry. Publication timestamps control historical
visibility; version labels are opaque, never lexically interpreted as chronology.
Hashes cover definitions and registration metadata, not external provider state.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, is_dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from hashlib import sha256
from threading import RLock
from types import MappingProxyType
from zoneinfo import ZoneInfo

from .business_days import BusinessDayCalendar
from .composite_calendars import CompositeCalendar
from .enums import CalendarStatus, OverrideType
from .exceptions import (
    CalendarFrozenError,
    CalendarVersionMismatchError,
    DuplicateCalendarError,
    HistoricalDataUnavailableError,
    InvalidCalendarError,
    ReferenceDataIntegrityError,
    UnknownCalendarError,
)
from .holidays import HolidayCalendar, get_holidays, is_holiday
from .sessions import SessionCalendar, SessionOverride, get_session
from .types import CalendarDefinition, CalendarOverride, Holiday, UTCTimestamp


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty identifier or version string.")
    return value.strip()


def canonical_identifier(value):
    original = _text(value)
    if not original.isascii():
        raise InvalidCalendarError("Canonical identifiers must use ASCII characters.")
    result = original.upper()
    if (
        len(result) > 160
        or re.fullmatch(
            r"[A-Z][A-Z0-9_]*(?:\.[A-Z][A-Z0-9_]*)+", result, flags=re.ASCII
        )
        is None
    ):
        raise InvalidCalendarError(
            "Use a hierarchical Commodex calendar identifier such as BUSINESS.GB."
        )
    return result


def _alias(value):
    original = _text(value)
    if not original.isascii():
        raise InvalidCalendarError("Calendar aliases must use ASCII characters.")
    result = original.upper()
    if (
        len(result) > 160
        or re.fullmatch(r"[A-Z][A-Z0-9_.-]*", result, flags=re.ASCII) is None
    ):
        raise InvalidCalendarError(
            "Aliases must use ASCII letters, numbers, dots, underscores or hyphens."
        )
    return result


def _utc(value):
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def _date(value):
    if value is not None and type(value) is not date:
        raise TypeError("Effective dates must be Gregorian dates.")
    return value


def _published(value):
    published = getattr(value, "published_at", None)
    if published is None:
        published = getattr(getattr(value, "provenance", None), "published_at", None)
    return None if published is None else _utc(published)


def _visible(value, cutoff):
    published = _published(value)
    return cutoff is None or published is not None and published <= cutoff


def _wire(value):
    """Canonical structural data; callable identity is governed by declared versions."""
    if isinstance(value, Enum):
        return [type(value).__qualname__, value.value]
    if value is None or type(value) in (str, int, bool, float):
        return value
    if isinstance(value, (datetime, date, time)):
        return [
            type(value).__name__,
            value.isoformat(),
            getattr(value, "fold", 0),
            str(getattr(value, "tzinfo", None)),
        ]
    if isinstance(value, timedelta):
        return ["timedelta", value.days, value.seconds, value.microseconds]
    if isinstance(value, (Decimal, Fraction, ZoneInfo)):
        return [type(value).__name__, str(value)]
    if isinstance(value, bytes):
        return ["bytes", value.hex()]
    if is_dataclass(value) and not isinstance(value, type):
        return [
            f"{type(value).__module__}.{type(value).__qualname__}",
            {f.name: _wire(getattr(value, f.name)) for f in fields(value)},
        ]
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise TypeError("Calendar payload mappings require string keys.")
        return {key: _wire(item) for key, item in sorted(value.items())}
    if isinstance(value, (tuple, list)):
        return [type(value).__name__, [_wire(item) for item in value]]
    if isinstance(value, frozenset):
        return [
            "frozenset",
            sorted(
                (_wire(item) for item in value),
                key=lambda item: json.dumps(item, sort_keys=True),
            ),
        ]
    if callable(value):
        return [
            "callable",
            getattr(value, "__module__", type(value).__module__),
            getattr(value, "__qualname__", type(value).__qualname__),
        ]
    raise TypeError(
        "Calendar payloads must be frozen dataclasses and immutable values; use an adapter for mutable objects."
    )


def _digest(value):
    return sha256(
        json.dumps(
            _wire(value), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _copy(value, memo=None, active=None):
    """Detach input objects while preserving shared DAG nodes and frozen mappings."""
    memo = {} if memo is None else memo
    active = set() if active is None else active
    identity = id(value)
    if identity in active:
        raise InvalidCalendarError("Circular calendar payload dependency.")
    if identity in memo:
        return memo[identity]
    active.add(identity)
    if isinstance(value, list):
        raise TypeError("Calendar payload lists must be converted to immutable tuples.")
    if is_dataclass(value) and not isinstance(value, type):
        if not value.__dataclass_params__.frozen:
            raise TypeError(
                "Calendar definitions must be frozen; register an adapter first."
            )
        result = object.__new__(type(value))
        for item in fields(value):
            object.__setattr__(
                result, item.name, _copy(getattr(value, item.name), memo, active)
            )
    elif isinstance(value, Mapping):
        result = MappingProxyType(
            {key: _copy(item, memo, active) for key, item in value.items()}
        )
    elif isinstance(value, tuple):
        result = tuple(_copy(item, memo, active) for item in value)
    elif isinstance(value, frozenset):
        result = frozenset(_copy(item, memo, active) for item in value)
    else:
        _wire(value)
        result = value
    active.remove(identity)
    memo[identity] = result
    return result


@dataclass(frozen=True, slots=True)
class CalendarReference:
    calendar_id: str
    version: str

    def __post_init__(self):
        object.__setattr__(self, "calendar_id", canonical_identifier(self.calendar_id))
        object.__setattr__(self, "version", _text(self.version))


@dataclass(frozen=True, slots=True)
class CalendarRegistration:
    calendar_id: str
    version: str
    definition: object
    published_at: UTCTimestamp | None
    effective_from: date | None
    effective_to: date | None
    dependencies: tuple[CalendarReference, ...]
    checksum: str
    ordinal: int
    provider_id: str | None = None
    adapter_id: str | None = None


@dataclass(frozen=True, slots=True)
class ExtensionRegistration:
    extension_id: str
    version: str
    implementation: object
    calendar_ids: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OverrideRegistration:
    calendar_id: str
    version: str
    override_id: str
    override: object
    desk: str | None
    checksum: str
    ordinal: int


def _empty():
    return MappingProxyType({})


@dataclass(frozen=True, slots=True)
class _State:
    entries: Mapping = field(default_factory=_empty)
    aliases: Mapping = field(default_factory=_empty)
    providers: Mapping = field(default_factory=_empty)
    adapters: Mapping = field(default_factory=_empty)
    overrides: Mapping = field(default_factory=_empty)
    serial: int = 0
    frozen: bool = False


def _resolve(state, name):
    name = _alias(name)
    seen = set()
    while name in state.aliases:
        if name in seen:
            raise InvalidCalendarError("Circular calendar alias dependency.")
        seen.add(name)
        name = state.aliases[name]
    if not any(identifier == name for identifier, _ in state.entries):
        raise UnknownCalendarError(
            "Calendar or alias is not registered.", calendar_id=name
        )
    return name


def _validate(state):
    for name in state.aliases:
        if any(identifier == name for identifier, _ in state.entries):
            raise DuplicateCalendarError(
                "Alias collides with a canonical calendar identifier."
            )
        _resolve(state, name)
    active, heights = set(), {}

    def visit(key, depth=0):
        if depth > 128 or key in active:
            raise InvalidCalendarError(
                "Circular or excessively deep registered calendar dependency."
            )
        if key in heights:
            return heights[key]
        if key not in state.entries:
            raise UnknownCalendarError(
                "Pinned calendar dependency is not registered.",
                calendar_id=key[0],
                version=key[1],
            )
        entry = state.entries[key]
        if (
            key != (entry.calendar_id, entry.version)
            or getattr(entry.definition, "calendar_id", entry.calendar_id)
            != entry.calendar_id
            or str(getattr(entry.definition, "version", entry.version)) != entry.version
        ):
            raise ReferenceDataIntegrityError(
                "Registered calendar identity/version metadata mismatch."
            )
        if _digest(entry.definition) != entry.checksum:
            raise ReferenceDataIntegrityError(
                "Registered calendar definition checksum mismatch."
            )
        for name, collection in (
            (entry.provider_id, state.providers),
            (entry.adapter_id, state.adapters),
        ):
            if name is not None and name not in collection:
                raise UnknownCalendarError(
                    "Registered calendar extension is unavailable."
                )
        active.add(key)
        height = 0
        for dependency in entry.dependencies:
            height = max(
                height,
                1 + visit((dependency.calendar_id, dependency.version), depth + 1),
            )
        if height > 128:
            raise InvalidCalendarError(
                "Registered calendar dependency depth exceeds 128."
            )
        if isinstance(entry.definition, CompositeCalendar):
            for component in entry.definition.components:
                definition = getattr(
                    component.calendar, "definition", component.calendar
                )
                dependency = state.entries[(component.calendar_id, component.version)]
                if _digest(definition) != dependency.checksum:
                    raise CalendarVersionMismatchError(
                        "Embedded composite component differs from the registered pinned definition."
                    )
        active.remove(key)
        heights[key] = height
        return height

    for key in state.entries:
        visit(key)
    for registration in state.overrides.values():
        if (registration.calendar_id, registration.version) not in state.entries:
            raise UnknownCalendarError("Override references an unavailable version.")
        if _digest(registration.override) != registration.checksum:
            raise ReferenceDataIntegrityError("Registered override checksum mismatch.")
    for extension in (*state.providers.values(), *state.adapters.values()):
        if (
            str(getattr(extension.implementation, "version", extension.version))
            != extension.version
        ):
            raise CalendarVersionMismatchError(
                "Calendar extension version has drifted."
            )


def _state_hash(state):
    payload = {
        "entries": [
            {
                "id": e.calendar_id,
                "version": e.version,
                "definition": _digest(e.definition),
                "published": _wire(e.published_at),
                "start": _wire(e.effective_from),
                "end": _wire(e.effective_to),
                "dependencies": _wire(e.dependencies),
                "ordinal": e.ordinal,
                "provider": e.provider_id,
                "adapter": e.adapter_id,
            }
            for _, e in sorted(state.entries.items())
        ],
        "aliases": dict(sorted(state.aliases.items())),
        "providers": [_extension_wire(e) for _, e in sorted(state.providers.items())],
        "adapters": [_extension_wire(e) for _, e in sorted(state.adapters.items())],
        "overrides": [_wire(e) for _, e in sorted(state.overrides.items())],
    }
    return _digest(payload)


def _extension_wire(extension):
    implementation = extension.implementation
    return {
        "id": extension.extension_id,
        "version": extension.version,
        "calendars": list(extension.calendar_ids),
        "capabilities": list(extension.capabilities),
        "implementation": [
            getattr(implementation, "__module__", type(implementation).__module__),
            getattr(implementation, "__qualname__", type(implementation).__qualname__),
        ],
    }


@dataclass(frozen=True, slots=True)
class RegisteredCalendar:
    """Immutable materialised view with registry, version, desk and as-of identity."""

    calendar_id: str
    version: str
    definition: object
    as_of: UTCTimestamp | None
    desk: str | None
    definition_hash: str
    registry_hash: str

    def __getattr__(self, name):
        return getattr(self.definition, name)

    def is_holiday(self, day):
        if isinstance(self.definition, HolidayCalendar):
            return is_holiday(self.definition, day, as_of=self.as_of)
        return self.definition.is_holiday(day)

    def is_business_day(self, day):
        if isinstance(self.definition, HolidayCalendar):
            records = get_holidays(self.definition, day, as_of=self.as_of)
            return any(h.is_working_day for h in records) or (
                self.definition.weekmask.is_working_weekday(day.weekday())
                and not self.is_holiday(day)
            )
        return self.definition.is_business_day(day)

    def session_for_date(self, day):
        if isinstance(self.definition, SessionCalendar):
            return get_session(self.definition, day)
        return self.definition.session_for_date(day)


def _rank(entry):
    return (
        "" if entry.published_at is None else entry.published_at.value.isoformat(),
        entry.effective_from or date.min,
        entry.ordinal,
    )


def _override_day(override):
    return getattr(
        override,
        "effective_date",
        getattr(override, "trade_date", getattr(override, "nominal_date", None)),
    )


class CalendarRegistry:
    """Copy-on-write registration under an instance-local reentrant lock.

    transaction() holds the lock through the entire block and permits forward
    references until outer commit. Failed blocks restore definitions, caches and
    freezing state. Snapshots share immutable state, never future mutations.
    """

    __slots__ = ("_cache", "_cache_max_entries", "_depth", "_lock", "_state")

    def __init__(self, *, cache_max_entries=1024):
        if type(cache_max_entries) is not int or not 0 <= cache_max_entries <= 100_000:
            raise ValueError("cache_max_entries must be an integer in 0..100000.")
        self._cache_max_entries = cache_max_entries
        self._state, self._lock, self._cache, self._depth = _State(), RLock(), {}, 0

    def _mutable(self):
        if self._state.frozen:
            raise CalendarFrozenError("Calendar registry is frozen.")

    def _commit(self, state):
        if not self._depth:
            _validate(state)
        self._state = state
        self._cache.clear()

    @contextmanager
    def transaction(self):
        with self._lock:
            self._mutable()
            before, cache = self._state, dict(self._cache)
            self._depth += 1
            try:
                yield self
                if self._depth == 1:
                    _validate(self._state)
            except BaseException:
                self._state, self._cache = before, cache
                raise
            finally:
                self._depth -= 1

    def register_calendar(
        self,
        definition,
        *,
        calendar_id=None,
        version=None,
        published_at=None,
        effective_from=None,
        effective_to=None,
        aliases=(),
        dependencies=(),
        provider_id=None,
        adapter_id=None,
    ):
        with self._lock:
            self._mutable()
            if isinstance(aliases, str):
                raise TypeError(
                    "aliases must be a collection of alias strings, not one string."
                )
            if adapter_id is not None:
                adapter = self.get_adapter(adapter_id).implementation
                definition = (getattr(adapter, "adapt", None) or adapter)(definition)
            if not is_dataclass(definition) or isinstance(definition, type):
                raise TypeError(
                    "Register a frozen calendar dataclass, or supply a registered adapter."
                )
            identifier = canonical_identifier(
                getattr(definition, "calendar_id", None)
                if calendar_id is None
                else calendar_id
            )
            revision = _text(
                getattr(definition, "version", None) if version is None else version
            )
            if (
                getattr(definition, "calendar_id", identifier) != identifier
                or str(getattr(definition, "version", revision)) != revision
            ):
                raise CalendarVersionMismatchError(
                    "Definition identity/version disagrees with its registration."
                )
            key = (identifier, revision)
            if key in self._state.entries or identifier in self._state.aliases:
                raise DuplicateCalendarError(
                    "Calendar version or canonical identifier already exists."
                )
            source_publication = _published(definition)
            publication = (
                source_publication if published_at is None else _utc(published_at)
            )
            if (
                source_publication is not None
                and publication is not None
                and publication < source_publication
            ):
                raise InvalidCalendarError(
                    "Registration cannot predate its source publication."
                )
            start = _date(
                getattr(definition, "valid_from", None)
                if effective_from is None
                else effective_from
            )
            end = _date(effective_to)
            native_end = getattr(definition, "valid_to", None)
            if end is None and native_end is not None and native_end < date.max:
                end = native_end + timedelta(days=1)
            if start is not None and end is not None and start >= end:
                raise ValueError(
                    "Effective registration range must be nonempty and half-open."
                )
            references = tuple(dependencies)
            if any(not isinstance(ref, CalendarReference) for ref in references):
                raise TypeError(
                    "Dependencies require pinned CalendarReference objects."
                )
            if isinstance(definition, CompositeCalendar):
                references = tuple(
                    dict.fromkeys(
                        (
                            *references,
                            *(
                                CalendarReference(c.calendar_id, c.version)
                                for c in definition.components
                            ),
                        )
                    )
                )
            detached = _copy(definition)
            entry = CalendarRegistration(
                identifier,
                revision,
                detached,
                publication,
                start,
                end,
                references,
                _digest(detached),
                self._state.serial + 1,
                None if provider_id is None else _alias(provider_id),
                None if adapter_id is None else _alias(adapter_id),
            )
            entries, names = dict(self._state.entries), dict(self._state.aliases)
            entries[key] = entry
            for name in aliases:
                name = _alias(name)
                if name in names or any(existing == name for existing, _ in entries):
                    raise DuplicateCalendarError(
                        "Calendar alias is already registered."
                    )
                names[name] = identifier
            self._commit(
                replace(
                    self._state,
                    entries=MappingProxyType(entries),
                    aliases=MappingProxyType(names),
                    serial=entry.ordinal,
                )
            )
            return entry

    def register_version(self, calendar_id, version, definition, **options):
        return self.register_calendar(
            definition, calendar_id=calendar_id, version=version, **options
        )

    def unregister_calendar(self, calendar_id, *, version=None):
        with self._lock:
            self._mutable()
            identifier = _resolve(self._state, calendar_id)
            keys = {
                key
                for key in self._state.entries
                if key[0] == identifier and (version is None or key[1] == version)
            }
            if not keys:
                raise UnknownCalendarError("Calendar version is not registered.")
            entries = {
                key: entry
                for key, entry in self._state.entries.items()
                if key not in keys
            }
            names = {
                name: target
                for name, target in self._state.aliases.items()
                if any(key[0] == identifier for key in entries)
                or _resolve(self._state, name) != identifier
            }
            overrides = {
                key: item
                for key, item in self._state.overrides.items()
                if (item.calendar_id, item.version) not in keys
            }
            self._commit(
                replace(
                    self._state,
                    entries=MappingProxyType(entries),
                    aliases=MappingProxyType(names),
                    overrides=MappingProxyType(overrides),
                )
            )

    def register_alias(self, alias, target, *, replace_existing=False):
        with self._lock:
            self._mutable()
            name, destination = _alias(alias), _alias(target)
            if (
                any(identifier == name for identifier, _ in self._state.entries)
                or name in self._state.aliases
                and not replace_existing
            ):
                raise DuplicateCalendarError(
                    "Alias is already registered or collides with a canonical identifier."
                )
            names = dict(self._state.aliases)
            names[name] = destination
            self._commit(replace(self._state, aliases=MappingProxyType(names)))

    def resolve_alias(self, alias):
        with self._lock:
            return _resolve(self._state, alias)

    def list_aliases(self, calendar_id=None):
        with self._lock:
            identifier = (
                None if calendar_id is None else _resolve(self._state, calendar_id)
            )
            return MappingProxyType(
                {
                    name: target
                    for name, target in sorted(self._state.aliases.items())
                    if identifier is None or _resolve(self._state, name) == identifier
                }
            )

    def list_calendars(self):
        with self._lock:
            return tuple(sorted({identifier for identifier, _ in self._state.entries}))

    def search_calendars(self, query):
        with self._lock:
            needle = _text(query).casefold()
            matches = {
                identifier
                for identifier, _ in self._state.entries
                if needle in identifier.casefold()
            }
            matches.update(
                _resolve(self._state, name)
                for name in self._state.aliases
                if needle in name.casefold()
            )
            matches.update(
                entry.calendar_id
                for entry in self._state.entries.values()
                if needle in str(getattr(entry.definition, "name", "")).casefold()
            )
            return tuple(sorted(matches))

    def _entry(self, calendar_id, version, on_date, cutoff, include_unpublished=False):
        identifier = _resolve(self._state, calendar_id)
        entries = [
            e
            for e in self._state.entries.values()
            if e.calendar_id == identifier and (version is None or e.version == version)
        ]
        if not entries:
            raise UnknownCalendarError("Calendar version is not registered.")
        visible = [
            e
            for e in entries
            if (_visible(e, cutoff) or include_unpublished and e.published_at is None)
            and (
                on_date is None
                or (e.effective_from is None or e.effective_from <= on_date)
                and (e.effective_to is None or on_date < e.effective_to)
            )
        ]
        if not visible:
            raise HistoricalDataUnavailableError(
                "No published calendar version covers the requested date/as-of context."
            )
        return max(visible, key=_rank)

    def get_calendar(
        self,
        calendar_id,
        *,
        version=None,
        on_date=None,
        as_of=None,
        desk=None,
        include_unpublished=False,
    ):
        with self._lock:
            if type(include_unpublished) is not bool:
                raise TypeError("include_unpublished must be an explicit boolean.")
            cutoff = None if as_of is None else _utc(as_of)
            on_date = _date(on_date)
            desk = None if desk is None else _alias(desk)
            entry = self._entry(
                calendar_id, version, on_date, cutoff, include_unpublished
            )
            key = (
                entry.calendar_id,
                entry.version,
                on_date,
                cutoff,
                desk,
                include_unpublished,
            )
            if key in self._cache:
                value = self._cache.pop(key)
                self._cache[key] = value
                return value
            definition = _copy(
                self._materialize(entry, cutoff, desk, set(), {}, include_unpublished)
            )
            value = RegisteredCalendar(
                entry.calendar_id,
                entry.version,
                definition,
                cutoff,
                desk,
                _digest(definition),
                _state_hash(self._state),
            )
            if self._cache_max_entries:
                if len(self._cache) >= self._cache_max_entries:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[key] = value
            return value

    def resolve_calendar(self, calendar_id, **options):
        return self.get_calendar(calendar_id, **options)

    def has_calendar(self, calendar_id, **options):
        try:
            self.get_calendar(calendar_id, **options)
            return True
        except (UnknownCalendarError, HistoricalDataUnavailableError):
            return False

    def get_version(self, calendar_id, version, **options):
        return self.get_calendar(calendar_id, version=version, **options)

    def list_versions(self, calendar_id):
        with self._lock:
            identifier = _resolve(self._state, calendar_id)
            return tuple(
                e.version
                for e in sorted(self._state.entries.values(), key=_rank)
                if e.calendar_id == identifier
            )

    def get_snapshot(self, calendar_id, *, as_of, **options):
        return self.get_calendar(calendar_id, as_of=_utc(as_of), **options)

    def _materialize(
        self, entry, cutoff, desk, active, memo, include_unpublished=False
    ):
        key = (entry.calendar_id, entry.version)
        if key in active or len(active) > 128:
            raise InvalidCalendarError("Circular calendar lookup dependency.")
        if key in memo:
            return memo[key]
        active.add(key)
        definition = entry.definition
        if isinstance(definition, CompositeCalendar):
            components = tuple(
                replace(
                    c,
                    calendar=self._materialize(
                        self._entry(
                            c.calendar_id, c.version, None, cutoff, include_unpublished
                        ),
                        cutoff,
                        desk,
                        active,
                        memo,
                        include_unpublished,
                    ),
                )
                for c in definition.components
            )
            definition = replace(definition, components=components)
        else:

            def visible(value):
                return (
                    _visible(value, cutoff)
                    or include_unpublished
                    and _published(value) is None
                )

            records = [
                r
                for r in self._state.overrides.values()
                if (r.calendar_id, r.version) == key
                and r.desk in (None, desk)
                and visible(r.override)
            ]
            global_records = sorted(
                (r for r in records if r.desk is None),
                key=lambda r: (
                    _published(r.override).value.isoformat()
                    if _published(r.override)
                    else "",
                    r.ordinal,
                ),
            )
            desk_records = sorted(
                (r for r in records if r.desk is not None),
                key=lambda r: (
                    _published(r.override).value.isoformat()
                    if _published(r.override)
                    else "",
                    r.ordinal,
                ),
            )
            latest_desk = {_override_day(r.override): r.override for r in desk_records}
            latest_desk = {
                day: override
                for day, override in latest_desk.items()
                if getattr(getattr(override, "provenance", None), "status", None)
                != CalendarStatus.WITHDRAWN
            }
            field_name = (
                "notices" if isinstance(definition, HolidayCalendar) else "overrides"
            )
            base = tuple(o for o in getattr(definition, field_name, ()) if visible(o))
            amendments = (*base, *(r.override for r in global_records))
            amendments = tuple(
                o for o in amendments if _override_day(o) not in latest_desk
            ) + tuple(latest_desk.values())
            if isinstance(definition, BusinessDayCalendar):
                working, closures = (
                    set(definition.working_days),
                    set(definition.closures),
                )
                for override in amendments:
                    day = override.effective_date
                    if override.override_type == OverrideType.REOPENING:
                        working.add(day)
                        closures.discard(day)
                    else:
                        closures.add(day)
                        working.discard(day)
                definition = replace(
                    definition,
                    working_days=frozenset(working),
                    closures=frozenset(closures),
                )
            elif isinstance(
                definition, (CalendarDefinition, HolidayCalendar, SessionCalendar)
            ):
                changes = {field_name: amendments}
                if isinstance(definition, SessionCalendar):
                    changes["schedules"] = tuple(
                        s for s in definition.schedules if visible(s)
                    )
                definition = replace(definition, **changes)
            elif callable(getattr(definition, "with_registry_overrides", None)):
                options = {"include_unpublished": True} if include_unpublished else {}
                definition = definition.with_registry_overrides(
                    amendments, as_of=cutoff, **options
                )
        active.remove(key)
        memo[key] = definition
        return definition

    def register_override(
        self, calendar_id, override, *, version=None, desk=None, override_id=None
    ):
        with self._lock:
            self._mutable()
            entry = self._entry(calendar_id, version, None, None)
            definition = entry.definition
            supported = (
                isinstance(definition, (BusinessDayCalendar, CalendarDefinition))
                and isinstance(override, CalendarOverride)
                or isinstance(definition, SessionCalendar)
                and isinstance(override, SessionOverride)
                or isinstance(definition, HolidayCalendar)
                and isinstance(override, Holiday)
            )
            supported = (
                supported
                or callable(getattr(definition, "with_registry_overrides", None))
                and isinstance(override, CalendarOverride)
            )
            if not supported:
                raise TypeError(
                    "Use a native override for the registered calendar type, or register a derived custom version."
                )
            if getattr(override, "calendar_id", entry.calendar_id) != entry.calendar_id:
                raise InvalidCalendarError("Override belongs to a different calendar.")
            if isinstance(definition, HolidayCalendar):
                replace(definition, notices=(*definition.notices, override))
            if isinstance(
                definition, BusinessDayCalendar
            ) and override.override_type not in {
                OverrideType.CLOSURE,
                OverrideType.REOPENING,
                OverrideType.HOLIDAY_REPLACEMENT,
            }:
                raise InvalidCalendarError(
                    "Business-day overrides require closure or reopening semantics."
                )
            value = _copy(override)
            checksum = _digest(value)
            desk = None if desk is None else _alias(desk)
            identifier = checksum if override_id is None else _text(override_id)
            key = (entry.calendar_id, entry.version, desk or "", identifier)
            if key in self._state.overrides:
                raise DuplicateCalendarError(
                    "Override identifier is already registered in this scope."
                )
            record = OverrideRegistration(
                entry.calendar_id,
                entry.version,
                identifier,
                value,
                desk,
                checksum,
                self._state.serial + 1,
            )
            amendments = dict(self._state.overrides)
            amendments[key] = record
            self._commit(
                replace(
                    self._state,
                    overrides=MappingProxyType(amendments),
                    serial=record.ordinal,
                )
            )
            return record

    def _extension(
        self,
        kind,
        extension_id,
        implementation,
        version,
        calendar_ids=(),
        capabilities=(),
    ):
        with self._lock:
            self._mutable()
            name, version = _alias(extension_id), _text(version)
            collection = dict(getattr(self._state, kind))
            if name in collection:
                raise DuplicateCalendarError(
                    "Calendar extension is already registered."
                )
            method = "discover" if kind == "providers" else "adapt"
            if (
                not callable(implementation)
                and not callable(getattr(implementation, method, None))
                and not (
                    kind == "providers"
                    and any(
                        callable(getattr(implementation, capability, None))
                        for capability in (
                            "get_calendar",
                            "get_product",
                            "get_sessions",
                            "get_contract_cycle",
                        )
                    )
                )
            ):
                raise TypeError(
                    "Calendar extensions must be callable or implement their discovery/adaptation method."
                )
            record = ExtensionRegistration(
                name,
                version,
                implementation,
                tuple(canonical_identifier(i) for i in calendar_ids),
                tuple(_text(c) for c in capabilities),
            )
            collection[name] = record
            self._commit(replace(self._state, **{kind: MappingProxyType(collection)}))
            return record

    def register_provider(
        self,
        provider_id,
        implementation=None,
        *,
        version=None,
        calendar_ids=(),
        capabilities=(),
        replace_existing=False,
    ):
        inferred_identity = implementation is None
        if inferred_identity:
            implementation = provider_id
            provider_id = getattr(implementation, "provider_id", None)
            version = version or getattr(implementation, "version", None)
        if version is None:
            raise ValueError("Provider registration requires an explicit version.")
        if type(replace_existing) is not bool:
            raise TypeError("replace_existing must be Boolean.")
        snapshot = getattr(implementation, "snapshot", None)
        if callable(snapshot):
            implementation = snapshot()
        with self.transaction():
            existing = self._state.providers.get(_alias(provider_id))
            if (
                inferred_identity
                and existing is not None
                and existing.version == version
            ):
                old_fingerprint = getattr(existing.implementation, "fingerprint", None)
                new_fingerprint = getattr(implementation, "fingerprint", None)
                if (
                    callable(old_fingerprint)
                    and callable(new_fingerprint)
                    and old_fingerprint() == new_fingerprint()
                ):
                    return existing
            if replace_existing and _alias(provider_id) in self._state.providers:
                self.unregister_provider(provider_id)
            return self._extension(
                "providers",
                provider_id,
                implementation,
                version,
                calendar_ids,
                capabilities,
            )

    def unregister_provider(self, provider_id):
        with self._lock:
            self._mutable()
            name = _alias(provider_id)
            if name not in self._state.providers:
                raise UnknownCalendarError("Provider is not registered.")
            if any(entry.provider_id == name for entry in self._state.entries.values()):
                raise InvalidCalendarError(
                    "Remove provider-owned calendar entries before unregistering their provider."
                )
            providers = dict(self._state.providers)
            del providers[name]
            self._commit(replace(self._state, providers=MappingProxyType(providers)))

    def resolve(self, calendar_id, *, start, end, as_of=None):
        """Resolve local definitions first, then exactly one explicit provider.

        External results are validated on every call, never cached against a
        mutable remote provider. Replacement commits invalidate registry caches.
        Provider I/O executes outside the registry lock.
        """
        if type(start) is not date or type(end) is not date or start >= end:
            raise ValueError("Resolution requires a nonempty half-open date range.")
        with self._lock:
            try:
                identifier = _resolve(self._state, calendar_id)
            except UnknownCalendarError:
                identifier = canonical_identifier(calendar_id)
            local = any(key[0] == identifier for key in self._state.entries)
            providers = tuple(self._state.providers.values())
            context_hash = _state_hash(self._state)
            local_registry = self.snapshot() if local else None
        if local:
            selected = local_registry.get_calendar(
                identifier, on_date=start, as_of=as_of
            )
        else:
            candidates = []
            for registration in providers:
                provider = registration.implementation
                discover = getattr(provider, "discover", None)
                if callable(discover) and identifier in discover():
                    candidates.append(provider)
            if not candidates:
                raise UnknownCalendarError(
                    "No registered definition or provider supplies " + identifier
                )
            if len(candidates) != 1:
                raise DuplicateCalendarError(
                    "Conflicting providers supply " + identifier
                )
            getter = getattr(candidates[0], "get_calendar", None)
            if not callable(getter):
                raise TypeError(
                    "This discovery provider does not implement calendar retrieval."
                )
            supplied = getter(identifier, start=start, end=end, as_of=as_of)
            definition = (
                supplied.definition
                if isinstance(supplied, RegisteredCalendar)
                else supplied
            )
            if getattr(definition, "calendar_id", None) != identifier:
                raise InvalidCalendarError(
                    "Provider returned a conflicting calendar identity."
                )
            validation = CalendarRegistry()
            validation.register_calendar(definition)
            selected = validation.get_calendar(identifier, on_date=start, as_of=as_of)
            from datetime import timedelta

            validation.get_calendar(
                identifier, on_date=end - timedelta(days=1), as_of=as_of
            )
        from datetime import timedelta

        definition = selected.definition
        lower = getattr(definition, "valid_from", None)
        upper = getattr(definition, "valid_to", None)
        if (
            lower is not None
            and start < lower
            or upper is not None
            and end - timedelta(days=1) > upper
        ):
            raise HistoricalDataUnavailableError(
                "Provider calendar does not cover the requested range."
            )
        if local:
            last = local_registry.get_calendar(
                identifier, on_date=end - timedelta(days=1), as_of=as_of
            )
            if last.version != selected.version:
                raise HistoricalDataUnavailableError(
                    "Requested range crosses versions; split the request."
                )
        return replace(selected, registry_hash=context_hash)

    def register_adapter(self, adapter_id, implementation, *, version):
        return self._extension("adapters", adapter_id, implementation, version)

    def _get_extension(self, kind, name):
        with self._lock:
            try:
                return getattr(self._state, kind)[_alias(name)]
            except KeyError as error:
                raise UnknownCalendarError(
                    "Calendar extension is not registered."
                ) from error

    def get_provider(self, provider_id):
        return self._get_extension("providers", provider_id)

    def get_adapter(self, adapter_id):
        return self._get_extension("adapters", adapter_id)

    def list_providers(self):
        with self._lock:
            return tuple(
                self._state.providers[name] for name in sorted(self._state.providers)
            )

    def list_adapters(self):
        with self._lock:
            return tuple(
                self._state.adapters[name] for name in sorted(self._state.adapters)
            )

    def discover_calendars(self, provider_id, **options):
        # Invoke outside the registry lock: provider runtime is external state.
        provider = self.get_provider(provider_id).implementation
        if not callable(provider) and not callable(getattr(provider, "discover", None)):
            raise TypeError(
                "This provider supplies another capability and does not advertise calendars."
            )
        return tuple(
            canonical_identifier(i)
            for i in (getattr(provider, "discover", None) or provider)(**options)
        )

    def freeze(self):
        with self._lock:
            _validate(self._state)
            self._commit(replace(self._state, frozen=True))
        return self

    def is_frozen(self):
        with self._lock:
            return self._state.frozen

    def clone(self, *, frozen=False, cache_max_entries=None):
        if type(frozen) is not bool:
            raise TypeError("frozen must be bool.")
        with self._lock:
            _validate(self._state)
            result = CalendarRegistry(
                cache_max_entries=self._cache_max_entries
                if cache_max_entries is None
                else cache_max_entries
            )
            result._state = replace(self._state, frozen=frozen)
            return result

    def snapshot(self, *, cache_max_entries=None):
        return self.clone(frozen=True, cache_max_entries=cache_max_entries)

    def registry_hash(self):
        with self._lock:
            return _state_hash(self._state)

    def verify_integrity(self, expected_hash=None):
        with self._lock:
            _validate(self._state)
            if expected_hash is not None and expected_hash != _state_hash(self._state):
                raise ReferenceDataIntegrityError(
                    "Registry hash differs from the expected snapshot."
                )
            return True


# Explicit-instance functional interface; there is deliberately no global registry.
def register_calendar(*args, registry, **kwargs):
    return registry.register_calendar(*args, **kwargs)


def unregister_calendar(*args, registry, **kwargs):
    return registry.unregister_calendar(*args, **kwargs)


def get_calendar(*args, registry, **kwargs):
    return registry.get_calendar(*args, **kwargs)


def resolve_calendar(*args, registry, **kwargs):
    return registry.resolve_calendar(*args, **kwargs)


def has_calendar(*args, registry, **kwargs):
    return registry.has_calendar(*args, **kwargs)


def list_calendars(*args, registry, **kwargs):
    return registry.list_calendars(*args, **kwargs)


def search_calendars(*args, registry, **kwargs):
    return registry.search_calendars(*args, **kwargs)


def register_alias(*args, registry, **kwargs):
    return registry.register_alias(*args, **kwargs)


def resolve_alias(*args, registry, **kwargs):
    return registry.resolve_alias(*args, **kwargs)


def list_aliases(*args, registry, **kwargs):
    return registry.list_aliases(*args, **kwargs)


def register_version(*args, registry, **kwargs):
    return registry.register_version(*args, **kwargs)


def get_version(*args, registry, **kwargs):
    return registry.get_version(*args, **kwargs)


def list_versions(*args, registry, **kwargs):
    return registry.list_versions(*args, **kwargs)


def get_snapshot(*args, registry, **kwargs):
    return registry.get_snapshot(*args, **kwargs)


def register_provider(*args, registry, **kwargs):
    return registry.register_provider(*args, **kwargs)


def register_adapter(*args, registry, **kwargs):
    return registry.register_adapter(*args, **kwargs)


def register_override(*args, registry, **kwargs):
    return registry.register_override(*args, **kwargs)


def freeze(*args, registry, **kwargs):
    return registry.freeze(*args, **kwargs)


def is_frozen(*args, registry, **kwargs):
    return registry.is_frozen(*args, **kwargs)


def clone(*args, registry, **kwargs):
    return registry.clone(*args, **kwargs)


def snapshot(*args, registry, **kwargs):
    return registry.snapshot(*args, **kwargs)


def registry_hash(*args, registry, **kwargs):
    return registry.registry_hash(*args, **kwargs)


def verify_integrity(*args, registry, **kwargs):
    return registry.verify_integrity(*args, **kwargs)


__all__ = [
    "CalendarReference",
    "CalendarRegistration",
    "CalendarRegistry",
    "ExtensionRegistration",
    "OverrideRegistration",
    "RegisteredCalendar",
    "canonical_identifier",
    "clone",
    "freeze",
    "get_calendar",
    "get_snapshot",
    "get_version",
    "has_calendar",
    "is_frozen",
    "list_aliases",
    "list_calendars",
    "list_versions",
    "register_adapter",
    "register_alias",
    "register_calendar",
    "register_override",
    "register_provider",
    "register_version",
    "registry_hash",
    "resolve_alias",
    "resolve_calendar",
    "search_calendars",
    "snapshot",
    "unregister_calendar",
    "verify_integrity",
]
