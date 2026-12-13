"""Python mapping-backed lifecycle adapter (Section 25)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleEventCategory, LifecycleEventType
from ..events.serialisation import event_from_dict
from ..types import LifecycleEvent
from .base import (
    BaseLifecycleAdapter,
    LifecycleAdapterError,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = ("MappingLifecycleAdapter",)


def _coerce_event(raw: LifecycleEvent | Mapping[str, Any]) -> LifecycleEvent:
    if isinstance(raw, LifecycleEvent):
        return raw
    if isinstance(raw, Mapping):
        try:
            return event_from_dict(raw)
        except Exception as exc:
            raise LifecycleAdapterError(f"Failed to parse lifecycle event mapping: {exc}") from exc
    raise LifecycleAdapterError(
        f"Unsupported event record type {type(raw).__name__}; expected LifecycleEvent or Mapping"
    )


class MappingLifecycleAdapter(BaseLifecycleAdapter):
    """Read-only adapter backed by user-supplied Python mappings of instrument -> events."""

    def __init__(
        self,
        data: Mapping[str, Iterable[LifecycleEvent | Mapping[str, Any]]],
        *,
        provider_id: str = "mapping.lifecycle",
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.USER_CONFIGURATION,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not isinstance(data, Mapping):
            raise TypeError("data must be a Mapping of instrument_id -> iterable of events")
        parsed: dict[str, tuple[LifecycleEvent, ...]] = {}
        for inst_id, items in data.items():
            parsed[str(inst_id)] = tuple(_coerce_event(item) for item in items)
        self._data = parsed

    def list_instruments(self) -> tuple[str, ...]:
        return tuple(sorted(self._data.keys()))

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return filter_events_window(
            self._data.get(str(instrument_id), ()),
            start=start,
            end=end,
            as_of=as_of,
        )

    def get_payment_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        events = self.get_events(instrument_id, start=start, end=end, as_of=as_of)
        return tuple(
            ev
            for ev in events
            if LifecycleEventType(ev.event_type).category is LifecycleEventCategory.PAYMENT
        )

    def get_amendments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        events = self.get_events(instrument_id, as_of=as_of)
        return tuple(
            ev
            for ev in events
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
