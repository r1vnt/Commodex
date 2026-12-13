"""Dedicated lifecycle event, schedule, amendment, and historical provider wrappers (Section 25.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventCategory, LifecycleEventType
from ..types import LifecycleEvent, LifecycleSchedule
from .base import (
    BaseLifecycleAdapter,
    LifecycleEventProvider,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = (
    "CallbackEventProvider",
    "FilteredEventProvider",
    "CallbackScheduleProvider",
)


class CallbackEventProvider(BaseLifecycleAdapter):
    """Adapts a user-supplied callable into a :class:`LifecycleEventProvider` & :class:`HistoricalLifecycleProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_fn: Callable[[str], Iterable[LifecycleEvent]],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CUSTOM,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_fn):
            raise TypeError("fetch_fn must be callable")
        self._fetch_fn = fetch_fn

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return filter_events_window(
            self._fetch_fn(str(instrument_id)),
            start=start,
            end=end,
            as_of=as_of,
        )

    def get_amendments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return tuple(
            ev
            for ev in self.get_events(instrument_id, as_of=as_of)
            if LifecycleEventType(ev.event_type).category is LifecycleEventCategory.AMENDMENTS
        )

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return self.get_events(instrument_id, start=start, end=end, as_of=as_of)


class FilteredEventProvider(BaseLifecycleAdapter):
    """Wraps a :class:`LifecycleEventProvider` restricting output to selected event types or categories."""

    def __init__(
        self,
        provider: LifecycleEventProvider,
        *,
        provider_id: str | None = None,
        event_types: Iterable[LifecycleEventType | str] = (),
        categories: Iterable[LifecycleEventCategory | str] = (),
    ) -> None:
        if not isinstance(provider, LifecycleEventProvider):
            raise TypeError("provider must satisfy LifecycleEventProvider")
        super().__init__(
            provider_id or f"filtered:{provider.provider_id}",
            category=LifecycleProviderCategory.INTERNAL_SYSTEM,
        )
        self._provider = provider
        self._types = frozenset(LifecycleEventType(t).value for t in event_types)
        self._cats = frozenset(LifecycleEventCategory(c) for c in categories)

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        raw = self._provider.get_events(instrument_id, start=start, end=end, as_of=as_of)
        out: list[LifecycleEvent] = []
        for ev in raw:
            if self._types and str(ev.event_type) not in self._types:
                continue
            if self._cats:
                try:
                    if LifecycleEventType(ev.event_type).category not in self._cats:
                        continue
                except ValueError:
                    continue
            out.append(ev)
        return tuple(out)


class CallbackScheduleProvider(BaseLifecycleAdapter):
    """Adapts an external schedule loader callable into a :class:`LifecycleScheduleProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_schedule_fn: Callable[[str, date | datetime | UTCTimestamp | None], LifecycleSchedule | None],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.EXCHANGE,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_schedule_fn):
            raise TypeError("fetch_schedule_fn must be callable")
        self._fetch_schedule_fn = fetch_schedule_fn

    def get_schedule(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleSchedule | None:
        return self._fetch_schedule_fn(str(instrument_id), as_of)
