"""A shared cache of fixing schedules.

A portfolio repeats the same monthly fixing schedules many times: every swap
on one benchmark priced over January asks for the same publication days. The
cache keys each schedule by benchmark, pricing period, common-pricing set and
calendar version, so a calendar whose holidays change is never served an old
schedule.

The calendar version is the calendar's identity, its declared ``version``
(or ``calendar_version`` / ``revision``) when it has one, and a digest of its
closed days. Two calendars with the same id but different holidays therefore
get different entries.

The cache is bounded (least recently used entries go first) and thread-safe.
Values are immutable tuples, so a cached schedule can be shared freely.

One process-wide cache is used by default. ``use_fixing_cache(cache)`` scopes
another cache to a block (for example one per portfolio run, so their
statistics and memory stay apart); the scope follows the calling context, so
concurrent runs in different threads or tasks never see each other's cache.

A calendar that names no id and exposes no closed days cannot be told apart
from another of its type, so its schedules are built each time rather than
risk serving one calendar's days for another's.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date

from .periods import calendar_identity

__all__ = ["DEFAULT_CACHE", "UNCACHEABLE", "CacheStats", "FixingScheduleCache", "calendar_version", "fixing_schedule_cache",
           "use_fixing_cache"]

_VERSION_ATTRIBUTES = ("version", "calendar_version", "revision")
_CLOSED_DAY_ATTRIBUTES = ("holidays", "closures", "working_days")


UNCACHEABLE = object()  # marks a key that must not be cached


def _identified(calendar) -> bool:
    return calendar is None or any(isinstance(getattr(calendar, a, None), str) and getattr(calendar, a)
                                   for a in ("calendar_id", "id", "name")) \
        or any(getattr(calendar, a, None) for a in _CLOSED_DAY_ATTRIBUTES)


def calendar_version(calendar) -> tuple[str, str | None, str]:
    """(identity, declared version, closed-day digest) of a business-day calendar."""
    declared = None
    for attribute in _VERSION_ATTRIBUTES:
        value = getattr(calendar, attribute, None) if calendar is not None else None
        if value is not None and not callable(value):
            declared = str(value)
            break
    closed = [] if calendar is None else sorted(
        f"{name}:{d}" for name in _CLOSED_DAY_ATTRIBUTES for d in (getattr(calendar, name, None) or ()))
    weekmask = "" if calendar is None else str(getattr(calendar, "weekmask", ""))
    digest = hashlib.sha256(json.dumps([weekmask, closed]).encode()).hexdigest()[:16]
    return calendar_identity(calendar), declared, digest


@dataclass(frozen=True, slots=True)
class CacheStats:
    hits: int
    misses: int
    size: int
    maxsize: int

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


class FixingScheduleCache:
    """Bounded, thread-safe cache of fixing schedules keyed by benchmark, period and calendar version."""

    __slots__ = ("_entries", "_hits", "_lock", "_misses", "enabled", "maxsize")

    def __init__(self, maxsize: int = 8192, *, enabled: bool = True):
        if not isinstance(maxsize, int) or isinstance(maxsize, bool) or maxsize < 1:
            raise ValueError("A fixing schedule cache holds at least one schedule")
        self.maxsize = maxsize
        self.enabled = enabled
        self._entries: OrderedDict[Hashable, object] = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def key(benchmark_id: str, start: date, end: date, calendars, common_pricing=()):
        """The cache key, or :data:`UNCACHEABLE` when a calendar cannot be identified."""
        calendars = tuple(calendars)
        if not all(_identified(c) for c in calendars):
            return UNCACHEABLE
        return (str(benchmark_id), start, end, tuple(sorted(str(b) for b in common_pricing)),
                tuple(calendar_version(c) for c in calendars))

    def get_or_build(self, key: Hashable, build: Callable[[], object]):
        if not self.enabled or key is UNCACHEABLE:
            return build()
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                self._hits += 1
                return self._entries[key]
            self._misses += 1
        value = build()  # built outside the lock; a concurrent duplicate build gives the same value
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self.maxsize:
                self._entries.popitem(last=False)
        return value

    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(self._hits, self._misses, len(self._entries), self.maxsize)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._hits = 0
            self._misses = 0


DEFAULT_CACHE = FixingScheduleCache()
_SCOPED: ContextVar[FixingScheduleCache | None] = ContextVar("swap_fixing_schedule_cache", default=None)


def fixing_schedule_cache() -> FixingScheduleCache:
    """The cache leg pricing uses here: the scoped one inside ``use_fixing_cache``, else the process-wide one."""
    return _SCOPED.get() or DEFAULT_CACHE


@contextmanager
def use_fixing_cache(cache: FixingScheduleCache) -> Iterator[FixingScheduleCache]:
    """Use ``cache`` for fixing schedules inside the block (in this thread or task only)."""
    if not isinstance(cache, FixingScheduleCache):
        raise TypeError("use_fixing_cache takes a FixingScheduleCache")
    token = _SCOPED.set(cache)
    try:
        yield cache
    finally:
        _SCOPED.reset(token)
