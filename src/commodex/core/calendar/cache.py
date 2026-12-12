"""Explicit-instance, bounded LRU schedule caches with historical context keys.

Loaders run outside the cache lock; concurrent identical requests share a flight.
Invalidation detaches old flights and prevents their results entering a newer cache
generation. SQLite persistence stores only the safe calendar JSON format, never
pickle. Registry/history snapshots are resolved before keys are created.
"""

from __future__ import annotations

import sqlite3
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event, RLock, get_ident
from types import MappingProxyType

from .exceptions import CommodityCalendarError, ReferenceDataIntegrityError
from .policies import CalculationPolicies, current_policies, policy_hash, policy_profile
from .registry import CalendarRegistry, canonical_identifier
from .serialisation import SerialisationLimits, dumps, immutable_copy, loads
from .types import CalendarDefinition, DateRange, TimeInterval, UTCTimestamp


def _text(value):
    if type(value) is not str or not value.strip():
        raise ValueError("Cache identities require nonempty strings.")
    return value


def _hash(value):
    if (
        type(value) is not str
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise ValueError("Cache fingerprints must be lowercase SHA-256 hashes.")
    return value


def _instant(value):
    return (
        None
        if value is None
        else (
            value.value
            if isinstance(value, UTCTimestamp)
            else UTCTimestamp(value).value
        )
    )


@dataclass(frozen=True, slots=True)
class CacheKey:
    calendar_id: str
    calendar_version: str
    timezone_version: str | None
    date_range: DateRange | TimeInterval | None
    calculation_policy: str | CalculationPolicies
    as_of: datetime | None
    registry_hash: str
    kind: str = "calendar"
    recorded_as_of: datetime | None = None
    history_hash: str | None = None
    provider_versions: tuple[tuple[str, str], ...] = ()
    desk: str | None = None
    parameters: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "calendar_id", canonical_identifier(self.calendar_id))
        _text(self.calendar_version)
        _text(self.kind)
        _hash(self.registry_hash)
        if self.history_hash is not None:
            _hash(self.history_hash)
        if self.timezone_version is not None:
            _text(self.timezone_version)
        if self.date_range is not None and not isinstance(
            self.date_range, (DateRange, TimeInterval)
        ):
            raise TypeError(
                "Cache date_range requires an immutable date/time interval."
            )
        policy = self.calculation_policy
        if isinstance(policy, CalculationPolicies):
            policy = policy_hash(policy)
        elif isinstance(policy, str) and policy in {"strict", "research", "legacy"}:
            policy = policy_hash(policy_profile(policy))
        object.__setattr__(self, "calculation_policy", _hash(policy))
        object.__setattr__(self, "as_of", _instant(self.as_of))
        object.__setattr__(self, "recorded_as_of", _instant(self.recorded_as_of))
        if self.recorded_as_of is not None and self.as_of is None:
            raise ValueError(
                "Recorded-time cache isolation requires an information as_of."
            )
        if self.desk is not None:
            object.__setattr__(self, "desk", _text(self.desk).upper())
        providers = tuple(sorted(tuple(pin) for pin in self.provider_versions))
        if any(
            len(pin) != 2
            or any(type(value) is not str or not value.strip() for value in pin)
            for pin in providers
        ):
            raise ValueError(
                "Provider cache dependencies require explicit (id,version) pins."
            )
        if len({name for name, _ in providers}) != len(providers):
            raise ValueError("Duplicate or conflicting provider cache pins.")
        object.__setattr__(self, "provider_versions", providers)
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Cache parameters require a mapping.")
        object.__setattr__(self, "parameters", immutable_copy(self.parameters))

    def fingerprint(self):
        return sha256(dumps(self).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class BusinessDayIndex:
    """Compatibility cache envelope delegating calculations to date_index."""

    calendar_id: str
    calendar_version: str
    date_range: DateRange
    dates: tuple[date, ...]
    cache_fingerprint: str
    _index: object = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        canonical_identifier(self.calendar_id)
        _text(self.calendar_version)
        if not isinstance(self.date_range, DateRange):
            raise TypeError("Business-day index requires a DateRange.")
        object.__setattr__(self, "dates", tuple(self.dates))
        if any(
            type(day) is not date
            or not self.date_range.start <= day < self.date_range.end
            for day in self.dates
        ) or self.dates != tuple(sorted(set(self.dates))):
            raise ValueError(
                "Index dates must be unique, sorted and inside the half-open domain."
            )
        _hash(self.cache_fingerprint)
        from .date_index import BusinessDayIndex as IndexedCalendar

        object.__setattr__(
            self,
            "_index",
            IndexedCalendar(
                self.calendar_id,
                self.calendar_version,
                self.date_range.start,
                self.date_range.end,
                self.dates,
                {day: position for position, day in enumerate(self.dates)},
                source_hash=self.cache_fingerprint,
            ),
        )

    def contains(self, day):
        return self._index.is_business_day(day)

    def count(self, start, end):
        return self._index.count(start, end)


@dataclass(frozen=True, slots=True)
class CacheStatistics:
    hits: int
    misses: int
    loads: int
    waits: int
    evictions: int
    invalidations: int
    load_errors: int
    corruptions: int
    bypasses: int
    entries: int
    bytes: int
    persistent_entries: int
    inflight: int


@dataclass(frozen=True, slots=True)
class HistoricalCalendarView:
    """Owned ledger plus explicit cutoffs; version selection is repeated per date."""

    history: object
    effective_date: date
    as_of: datetime
    recorded_as_of: datetime

    def __post_init__(self):
        from .versioning import CalendarVersionHistory

        if (
            not isinstance(self.history, CalendarVersionHistory)
            or type(self.effective_date) is not date
        ):
            raise TypeError(
                "Historical view requires an immutable history and effective date."
            )
        object.__setattr__(self, "as_of", _instant(self.as_of))
        object.__setattr__(self, "recorded_as_of", _instant(self.recorded_as_of))
        if self.as_of is None or self.recorded_as_of is None:
            raise ValueError("Historical view requires both time cutoffs.")
        self.snapshot_for_date(self.effective_date)

    @property
    def calendar_id(self):
        return self.history.calendar_id

    @property
    def version(self):
        return self.snapshot_for_date(self.effective_date).version

    @property
    def timezone(self):
        return self.snapshot_for_date(self.effective_date).definition.timezone

    def snapshot_for_date(self, day):
        from .versioning import reconstruct_calendar_as_of

        visible = tuple(
            record
            for record in self.history.records
            if record.version.recorded_at <= self.recorded_as_of
            and record.version.published_at is not None
            and record.version.published_at <= self.as_of
        )
        return reconstruct_calendar_as_of(
            visible,
            self.as_of,
            effective_date=day,
            calendar_id=self.calendar_id,
            respect_recorded_time=False,
        )

    def is_business_day(self, day):
        return self.snapshot_for_date(day).is_business_day(day)

    def is_holiday(self, day):
        return self.snapshot_for_date(day).is_holiday(day)

    def session_for_date(self, day):
        return _session(self.snapshot_for_date(day), day)


def _session(view, day):
    """Bridge native definitions/snapshots to the session engine without a live clock."""
    from .sessions import SessionCalendar, SessionSchedule, get_session
    from .types import CalendarSnapshot

    definition = getattr(view, "definition", view)
    if isinstance(definition, CalendarDefinition):
        cutoff = getattr(view, "as_of", None)
        snapshot = definition.snapshot(cutoff) if cutoff is not None else None
        business = snapshot or definition
        amendments = (
            definition.overrides if snapshot is None else snapshot.effective_overrides
        )
        templates = definition.session_templates
        for amendment in amendments:
            if (
                amendment.effective_date == day
                and amendment.session_overrides is not None
            ):
                templates = amendment.session_overrides
        calendar = SessionCalendar(
            definition.calendar_id,
            definition.timezone,
            (
                SessionSchedule(
                    templates,
                    version=definition.version,
                    provenance=definition.provenance,
                ),
            ),
            business_calendar=business,
            valid_from=definition.valid_from,
            valid_to=definition.valid_to or date.max,
        )
        return get_session(calendar, day, as_of=cutoff)
    if isinstance(definition, SessionCalendar):
        return get_session(definition, day, as_of=getattr(view, "as_of", None))
    if isinstance(view, CalendarSnapshot):
        raise TypeError("Unsupported historical session definition.")
    return view.session_for_date(day)


@dataclass(frozen=True, slots=True)
class _Entry:
    key: CacheKey
    value: object
    size: int


class _Flight:
    def __init__(self, generation):
        self.owner, self.generation, self.event = get_ident(), generation, Event()
        self.value, self.error = None, None


class ScheduleCache:
    def __init__(
        self,
        *,
        max_entries=1024,
        max_bytes=67_108_864,
        persistent_path=None,
        bindings=(),
        limits=None,
        wait_timeout=30,
    ):
        if type(max_entries) is not int or not 0 <= max_entries <= 1_000_000:
            raise ValueError("max_entries must lie in 0..1000000.")
        if type(max_bytes) is not int or not 0 <= max_bytes <= 1_073_741_824:
            raise ValueError("max_bytes must lie in 0..1073741824.")
        if (
            isinstance(wait_timeout, bool)
            or not isinstance(wait_timeout, (int, float))
            or not 0 < wait_timeout <= 3600
        ):
            raise ValueError("wait_timeout must lie in (0,3600].")
        self.max_entries, self.max_bytes, self.wait_timeout = (
            max_entries,
            max_bytes,
            wait_timeout,
        )
        self.bindings, self.limits = (
            tuple(bindings),
            SerialisationLimits() if limits is None else limits,
        )
        if not isinstance(self.limits, SerialisationLimits):
            raise TypeError("Expected SerialisationLimits.")
        self._lock, self._entries, self._flights = RLock(), OrderedDict(), {}
        self._bytes, self._generation, self._tick, self._closed = 0, 0, 0, False
        self._stats = {
            name: 0
            for name in (
                "hits",
                "misses",
                "loads",
                "waits",
                "evictions",
                "invalidations",
                "load_errors",
                "corruptions",
                "bypasses",
            )
        }
        self._database = None
        if persistent_path is not None:
            self._database = sqlite3.connect(
                str(Path(persistent_path)), check_same_thread=False
            )
            self._database.execute(
                "CREATE TABLE IF NOT EXISTS calendar_cache (key_hash TEXT PRIMARY KEY, key_json TEXT NOT NULL, value_json TEXT NOT NULL, value_hash TEXT NOT NULL, size INTEGER NOT NULL, accessed INTEGER NOT NULL)"
            )
            self._tick = self._database.execute(
                "SELECT COALESCE(MAX(accessed),0) FROM calendar_cache"
            ).fetchone()[0]
            self._database.commit()
            self._trim_disk()

    def _check(self):
        if self._closed:
            raise RuntimeError("Schedule cache is closed.")

    def _put_memory(self, fingerprint, entry):
        existing = self._entries.pop(fingerprint, None)
        self._bytes -= 0 if existing is None else existing.size
        self._entries[fingerprint] = entry
        self._bytes += entry.size
        while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
            _, old = self._entries.popitem(last=False)
            self._bytes -= old.size
            self._stats["evictions"] += 1

    def _trim_disk(self):
        if self._database is None:
            return
        rows = self._database.execute(
            "SELECT key_hash,size FROM calendar_cache ORDER BY accessed DESC,key_hash"
        ).fetchall()
        total = 0
        for index, (fingerprint, size) in enumerate(rows):
            total += size
            if index >= self.max_entries or total > self.max_bytes:
                self._database.execute(
                    "DELETE FROM calendar_cache WHERE key_hash=?", (fingerprint,)
                )
        self._database.commit()

    def _disk_get(self, fingerprint, key):
        if self._database is None:
            return None
        row = self._database.execute(
            "SELECT key_json,value_json,value_hash,size FROM calendar_cache WHERE key_hash=?",
            (fingerprint,),
        ).fetchone()
        if row is None:
            return None
        try:
            if (
                sha256(row[0].encode()).hexdigest() != fingerprint
                or sha256(row[1].encode()).hexdigest() != row[2]
            ):
                raise ReferenceDataIntegrityError(
                    "Persistent schedule cache checksum mismatch."
                )
            restored_key = loads(row[0], bindings=self.bindings, limits=self.limits)
            if (
                not isinstance(restored_key, CacheKey)
                or restored_key.fingerprint() != key.fingerprint()
            ):
                raise ReferenceDataIntegrityError(
                    "Persistent schedule cache context mismatch."
                )
            value = loads(row[1], bindings=self.bindings, limits=self.limits)
            if row[3] != len(row[1].encode("utf-8")):
                raise ReferenceDataIntegrityError(
                    "Persistent schedule cache size mismatch."
                )
        except (ValueError, TypeError, CommodityCalendarError):
            self._stats["corruptions"] += 1
            self._database.execute(
                "DELETE FROM calendar_cache WHERE key_hash=?", (fingerprint,)
            )
            self._database.commit()
            raise
        self._tick += 1
        self._database.execute(
            "UPDATE calendar_cache SET accessed=? WHERE key_hash=?",
            (self._tick, fingerprint),
        )
        self._database.commit()
        return _Entry(key, value, row[3])

    def get_or_compute(self, key, loader):
        if not isinstance(key, CacheKey) or not callable(loader):
            raise TypeError("Supply an immutable CacheKey and callable loader.")
        fingerprint = key.fingerprint()
        with self._lock:
            self._check()
            bypass = (
                not self.max_entries
                or not self.max_bytes
                or key.kind in {"session", "schedule", "date_rule"}
                and key.timezone_version is None
            )
            if bypass:
                self._stats["bypasses"] += 1
            else:
                entry = self._entries.pop(fingerprint, None)
                if entry is None:
                    entry = self._disk_get(fingerprint, key)
                if entry is not None:
                    self._put_memory(fingerprint, entry)
                    self._stats["hits"] += 1
                    return entry.value
                flight = self._flights.get(fingerprint)
                if flight is not None and flight.generation == self._generation:
                    if flight.owner == get_ident():
                        raise RuntimeError(
                            "Recursive loading of the same cache key would deadlock."
                        )
                    self._stats["waits"] += 1
                    owner = False
                else:
                    flight = _Flight(self._generation)
                    self._flights[fingerprint] = flight
                    self._stats["misses"] += 1
                    self._stats["loads"] += 1
                    owner = True
        if bypass:
            return immutable_copy(loader(), bindings=self.bindings, limits=self.limits)
        if not owner:
            if not flight.event.wait(self.wait_timeout):
                raise TimeoutError("Timed out waiting for a schedule cache loader.")
            if flight.error is not None:
                raise flight.error
            return flight.value
        try:
            value = immutable_copy(loader(), bindings=self.bindings, limits=self.limits)
            text = dumps(value, bindings=self.bindings, limits=self.limits)
            size = len(text.encode("utf-8"))
            with self._lock:
                if (
                    not self._closed
                    and flight.generation == self._generation
                    and size <= self.max_bytes
                ):
                    self._put_memory(fingerprint, _Entry(key, value, size))
                    if self._database is not None:
                        self._tick += 1
                        self._database.execute(
                            "INSERT OR REPLACE INTO calendar_cache VALUES (?,?,?,?,?,?)",
                            (
                                fingerprint,
                                dumps(key),
                                text,
                                sha256(text.encode()).hexdigest(),
                                size,
                                self._tick,
                            ),
                        )
                        self._database.commit()
                        self._trim_disk()
                elif size > self.max_bytes:
                    self._stats["bypasses"] += 1
                flight.value = value
        except BaseException as error:
            with self._lock:
                self._stats["load_errors"] += 1
                flight.error = error
            raise
        finally:
            with self._lock:
                if self._flights.get(fingerprint) is flight:
                    self._flights.pop(fingerprint)
                flight.event.set()
        return value

    def get_many(self, requests):
        results, seen = [], {}
        for key, loader in requests:
            fingerprint = key.fingerprint()
            if fingerprint not in seen:
                seen[fingerprint] = self.get_or_compute(key, loader)
            results.append(seen[fingerprint])
        return tuple(results)

    def _invalidate(self, predicate):
        with self._lock:
            self._check()
            affected = {
                fingerprint
                for fingerprint, entry in self._entries.items()
                if predicate(entry.key)
            }
            if self._database is not None:
                for fingerprint, key_text in self._database.execute(
                    "SELECT key_hash,key_json FROM calendar_cache"
                ).fetchall():
                    key = loads(key_text, limits=self.limits)
                    if (
                        not isinstance(key, CacheKey)
                        or sha256(key_text.encode()).hexdigest() != fingerprint
                    ):
                        raise ReferenceDataIntegrityError(
                            "Unknown persistent cache key type."
                        )
                    if predicate(key):
                        affected.add(fingerprint)
                self._database.executemany(
                    "DELETE FROM calendar_cache WHERE key_hash=?",
                    ((fingerprint,) for fingerprint in affected),
                )
                self._database.commit()
            for fingerprint in affected:
                entry = self._entries.pop(fingerprint, None)
                self._bytes -= 0 if entry is None else entry.size
            self._generation += 1
            # Detach all flights: new calls cannot join results computed before invalidation.
            self._flights.clear()
            self._stats["invalidations"] += len(affected)
            return len(affected)

    def invalidate_calendar(self, calendar_id):
        identifier = canonical_identifier(calendar_id)
        return self._invalidate(lambda key: key.calendar_id == identifier)

    def invalidate_version(self, calendar_id, version):
        identifier, version = canonical_identifier(calendar_id), _text(version)
        return self._invalidate(
            lambda key: (
                key.calendar_id == identifier and key.calendar_version == version
            )
        )

    def invalidate_provider(self, provider_id, version=None):
        identifier = _text(provider_id).strip().casefold()
        names = {
            identifier,
            "provider:" + identifier,
            "adapter:" + identifier,
            "date_rule:" + identifier,
        }
        return self._invalidate(
            lambda key: any(
                name.casefold() in names and (version is None or revision == version)
                for name, revision in key.provider_versions
            )
        )

    def clear_cache(self):
        return self._invalidate(lambda key: True)

    def cache_statistics(self):
        with self._lock:
            self._check()
            persistent = (
                0
                if self._database is None
                else self._database.execute(
                    "SELECT COUNT(*) FROM calendar_cache"
                ).fetchone()[0]
            )
            return CacheStatistics(
                **self._stats,
                entries=len(self._entries),
                bytes=self._bytes,
                persistent_entries=persistent,
                inflight=len(self._flights),
            )

    def close(self):
        with self._lock:
            if self._database is not None:
                self._database.close()
                self._database = None
            self._closed = True
            self._entries.clear()
            self._bytes = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _context(
    calendar_id,
    *,
    registry=None,
    history=None,
    version=None,
    on_date=None,
    as_of=None,
    recorded_as_of=None,
    policies=None,
    desk=None,
    provider_versions=(),
    timezone_version=None,
    unknown_publication="raise",
):
    from .timezones import timezone_data_version
    from .versioning import CalendarVersionHistory

    if unknown_publication not in {"raise", "include_unpublished"}:
        raise ValueError("unknown_publication must be raise or include_unpublished.")
    if (registry is None) == (history is None):
        raise ValueError("Supply exactly one registry or historical ledger.")
    profile = (
        current_policies()
        if policies is None
        else policy_profile(policies)
        if isinstance(policies, str)
        else policies
    )
    if not isinstance(profile, CalculationPolicies):
        raise TypeError("Expected CalculationPolicies.")
    if registry is not None:
        if not isinstance(registry, CalendarRegistry) or recorded_as_of is not None:
            raise ValueError("Recorded-time queries require CalendarVersionHistory.")
        snapshot = registry.snapshot()
        include = unknown_publication == "include_unpublished"
        view = snapshot.get_calendar(
            calendar_id,
            version=version,
            on_date=on_date,
            as_of=as_of,
            desk=desk,
            include_unpublished=include,
        )
        pins = tuple(
            ("provider:" + ext.extension_id, ext.version)
            for ext in snapshot.list_providers()
        )
        pins += tuple(
            ("adapter:" + ext.extension_id, ext.version)
            for ext in snapshot.list_adapters()
        )
        actual_version, registry_hash, history_hash, recorded = (
            view.version,
            view.registry_hash,
            None,
            None,
        )
    else:
        if (
            not isinstance(history, CalendarVersionHistory)
            or type(on_date) is not date
            or as_of is None
        ):
            raise ValueError(
                "Historical caching requires an effective date and explicit as_of."
            )
        if desk is not None or canonical_identifier(
            calendar_id
        ) != canonical_identifier(history.calendar_id):
            raise ValueError(
                "History identity must match; desk overrides require a registry."
            )
        history = immutable_copy(history)
        view = HistoricalCalendarView(
            history, on_date, _instant(as_of), _instant(recorded_as_of or as_of)
        )
        actual_version = view.version
        if version is not None and version != actual_version:
            raise ValueError(
                "Pinned cache version differs from the historically selected version."
            )
        history_hash = sha256(dumps(history).encode()).hexdigest()
        registry_hash, recorded, pins = history_hash, view.recorded_as_of, ()
    actual_timezone = (
        timezone_data_version() if timezone_version is None else timezone_version
    )
    actual_timezone = None if actual_timezone == "system-zoneinfo" else actual_timezone
    return (
        view,
        profile,
        {
            "calendar_id": view.calendar_id,
            "calendar_version": actual_version,
            "timezone_version": actual_timezone,
            "calculation_policy": profile,
            "as_of": as_of,
            "registry_hash": registry_hash,
            "history_hash": history_hash,
            "recorded_as_of": recorded,
            "desk": desk,
            "provider_versions": tuple(dict.fromkeys((*pins, *provider_versions))),
        },
    )


def get_cached_calendar(calendar_id, *, cache, **context):
    view, _, key = _context(calendar_id, **context)
    key = CacheKey(
        **key,
        kind="calendar",
        date_range=None,
        parameters={"on_date": context.get("on_date")},
    )
    return cache.get_or_compute(key, lambda: view)


def get_cached_session(calendar_id, day, *, cache, **context):
    context = dict(context, on_date=day)
    view, _, key = _context(calendar_id, **context)
    span = DateRange(day, day + timedelta(days=1)) if day < date.max else None
    key = CacheKey(
        **key, kind="session", date_range=span, parameters={"trade_date": day}
    )
    return cache.get_or_compute(key, lambda: _session(view, day))


def get_cached_schedule(calendar_id, start, end, *, cache, **context):
    span = DateRange(start, end)
    _range_limit(span, cache)
    context = _freeze_context(context)
    view, _, key = _context(calendar_id, **dict(context, on_date=start))
    key = CacheKey(**key, kind="schedule", date_range=span)

    def load():
        return tuple(
            session
            for offset in range((end - start).days)
            if (
                session := _session(
                    _day_view(view, context, start + timedelta(days=offset)),
                    start + timedelta(days=offset),
                )
            )
            is not None
        )

    return cache.get_or_compute(key, load)


def get_cached_holidays(calendar_id, start, end, *, cache, **context):
    from .holidays import HolidayCalendar, get_holidays

    span = DateRange(start, end)
    _range_limit(span, cache)
    context = _freeze_context(context)
    view, _, key = _context(calendar_id, **dict(context, on_date=start))
    key = CacheKey(**key, kind="holidays", date_range=span)

    def load():
        records = []
        for offset in range((end - start).days):
            day = start + timedelta(days=offset)
            daily = _day_view(view, context, day)
            definition = getattr(daily, "definition", None)
            if isinstance(definition, HolidayCalendar):
                records.extend(
                    get_holidays(definition, day, as_of=context.get("as_of"))
                )
            elif daily.is_holiday(day):
                records.append(day)
        return tuple(records)

    return cache.get_or_compute(key, load)


def get_cached_business_day_index(calendar_id, start, end, *, cache, **context):
    span = DateRange(start, end)
    _range_limit(span, cache)
    context = _freeze_context(context)
    view, _, key = _context(calendar_id, **dict(context, on_date=start))
    key = CacheKey(**key, kind="business_day_index", date_range=span)

    def load():
        dates = tuple(
            start + timedelta(days=offset)
            for offset in range((end - start).days)
            if _day_view(view, context, start + timedelta(days=offset)).is_business_day(
                start + timedelta(days=offset)
            )
        )
        return BusinessDayIndex(
            view.calendar_id, key.calendar_version, span, dates, key.fingerprint()
        )

    return cache.get_or_compute(key, load)


def _freeze_context(context):
    result = dict(context)
    if isinstance(result.get("registry"), CalendarRegistry):
        result["registry"] = result["registry"].snapshot()
    return result


def _range_limit(span, cache):
    if (span.end - span.start).days > cache.limits.max_records:
        raise ValueError("Requested cache range exceeds the configured record limit.")


def _day_view(view, context, day):
    registry = context.get("registry")
    if registry is None:
        return view
    include = context.get("unknown_publication", "raise") == "include_unpublished"
    return registry.get_calendar(
        view.calendar_id,
        version=context.get("version"),
        on_date=day,
        as_of=context.get("as_of"),
        desk=context.get("desk"),
        include_unpublished=include,
    )


def get_cached_date_rule(
    calendar_id, rule, anchor, *, cache, rule_context=None, **context
):
    from .date_rules import Rule, RuleContext, RuleRegistry
    from .historical import HistoricalCalendar

    if not isinstance(rule, Rule):
        raise TypeError("Expected a declarative date Rule.")
    if rule_context is not None and not isinstance(rule_context, RuleContext):
        raise TypeError("Expected RuleContext.")
    selected = RuleContext() if rule_context is None else rule_context
    context = dict(context)
    if selected.as_of is not None:
        if (
            context.get("as_of") is not None
            and _instant(context["as_of"]) != selected.as_of.value
        ):
            raise ValueError("Rule and cache information cutoffs disagree.")
        context["as_of"] = selected.as_of
    effective = selected.effective_date or (
        anchor.value.date()
        if isinstance(anchor, UTCTimestamp)
        else anchor.to_date_range().start
        if hasattr(anchor, "to_date_range")
        else anchor
    )
    view, profile, key = _context(calendar_id, **dict(context, on_date=effective))
    if selected.calendar is not None and dumps(
        selected.calendar, bindings=cache.bindings
    ) != dumps(view, bindings=cache.bindings):
        raise ValueError(
            "Supply the calendar through the registry/history context, without a conflicting rule calendar."
        )
    # Freeze trusted extension registrations and include their exact pins in the key.
    extensions = None
    if selected.extensions is not None:
        extensions = RuleRegistry()
        extensions._handlers = MappingProxyType(dict(selected.extensions._handlers))
    extension_pins = (
        ()
        if extensions is None
        else tuple(
            ("date_rule:" + name, version)
            for name, (version, _) in sorted(extensions._handlers.items())
        )
    )
    calendars = {
        name: immutable_copy(value, bindings=cache.bindings)
        for name, value in selected.calendars.items()
    }
    eval_calendar = view
    if context.get("registry") is not None:
        eval_calendar = HistoricalCalendar(
            registry=context["registry"],
            calendar_id=calendar_id,
            version=context.get("version"),
            as_of=context.get("as_of"),
            desk=context.get("desk"),
            unknown_publication=context.get("unknown_publication", "raise"),
        )
    selected = replace(
        selected,
        calendar=eval_calendar,
        as_of=None
        if context.get("as_of") is None
        else UTCTimestamp(_instant(context["as_of"])),
        max_search_days=profile.business_day.max_search_days,
        extensions=extensions,
        calendars=calendars,
    )
    metadata = {
        f.name: getattr(selected, f.name)
        for f in fields(selected)
        if f.name not in {"calendar", "calendars", "extensions"}
    }
    metadata["calendars"] = {
        name: sha256(dumps(value, bindings=cache.bindings).encode()).hexdigest()
        for name, value in calendars.items()
    }
    if context.get("unknown_publication", "raise") != "raise":
        metadata["unknown_publication"] = context["unknown_publication"]
    key["provider_versions"] = tuple(
        dict.fromkeys((*key["provider_versions"], *extension_pins))
    )
    request = CacheKey(
        **key,
        kind="date_rule",
        date_range=None,
        parameters={
            "anchor": anchor,
            "rule": rule.to_dict(),
            "context": metadata,
            "extensions": extension_pins,
        },
    )
    return cache.get_or_compute(
        request, lambda: rule.evaluate(anchor, context=selected)
    )


def invalidate_calendar(calendar_id, *, cache):
    return cache.invalidate_calendar(calendar_id)


def invalidate_version(calendar_id, version, *, cache):
    return cache.invalidate_version(calendar_id, version)


def invalidate_provider(provider_id, *, cache, version=None):
    return cache.invalidate_provider(provider_id, version)


def clear_cache(*, cache):
    return cache.clear_cache()


def cache_statistics(*, cache):
    return cache.cache_statistics()


__all__ = [
    "BusinessDayIndex",
    "CacheKey",
    "CacheStatistics",
    "HistoricalCalendarView",
    "ScheduleCache",
    "cache_statistics",
    "clear_cache",
    "get_cached_business_day_index",
    "get_cached_calendar",
    "get_cached_date_rule",
    "get_cached_holidays",
    "get_cached_schedule",
    "get_cached_session",
    "invalidate_calendar",
    "invalidate_provider",
    "invalidate_version",
]
