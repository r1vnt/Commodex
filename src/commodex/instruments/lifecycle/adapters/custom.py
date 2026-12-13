"""Extensible custom lifecycle adapter and thread-safe provider registry (Section 25)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime
from threading import RLock

from ....core.calendar.types import UTCTimestamp
from ..delivery.types import DeliveryRecord
from ..exercise.types import AssignmentRecord, ExerciseRecord
from ..fixing.types import ObservedFixingRecord
from ..nominations.types import AllocationRecord, NominationRecord
from ..notices.types import NoticeRecord
from ..settlement.types import SettlementLifecycleRecord
from ..types import LifecycleEvent, LifecycleSchedule
from .base import (
    BaseLifecycleAdapter,
    LifecycleProviderCategory,
    filter_events_window,
)
from .composite import CompositeConflictPolicy, CompositeLifecycleAdapter

__all__ = (
    "CustomLifecycleAdapter",
    "LifecycleProviderRegistry",
)


class CustomLifecycleAdapter(BaseLifecycleAdapter):
    """Hook-based adapter enabling external exchange/clearing/logistics/registry integrations without modifying Commodex."""

    def __init__(
        self,
        provider_id: str,
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CUSTOM,
        events_fn: Callable[[str], Iterable[LifecycleEvent]] | None = None,
        schedule_fn: Callable[[str, date | datetime | UTCTimestamp | None], LifecycleSchedule | None] | None = None,
        notices_fn: Callable[[str], Iterable[NoticeRecord]] | None = None,
        exercises_fn: Callable[[str], Iterable[ExerciseRecord]] | None = None,
        assignments_fn: Callable[[str], Iterable[AssignmentRecord]] | None = None,
        deliveries_fn: Callable[[str], Iterable[DeliveryRecord]] | None = None,
        nominations_fn: Callable[[str], Iterable[NominationRecord]] | None = None,
        allocations_fn: Callable[[str], Iterable[AllocationRecord]] | None = None,
        fixings_fn: Callable[[str], Iterable[ObservedFixingRecord]] | None = None,
        settlements_fn: Callable[[str], Iterable[SettlementLifecycleRecord]] | None = None,
        payments_fn: Callable[[str], Iterable[LifecycleEvent]] | None = None,
        amendments_fn: Callable[[str], Iterable[LifecycleEvent]] | None = None,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._events_fn = events_fn
        self._schedule_fn = schedule_fn
        self._notices_fn = notices_fn
        self._exercises_fn = exercises_fn
        self._assignments_fn = assignments_fn
        self._deliveries_fn = deliveries_fn
        self._nominations_fn = nominations_fn
        self._allocations_fn = allocations_fn
        self._fixings_fn = fixings_fn
        self._settlements_fn = settlements_fn
        self._payments_fn = payments_fn
        self._amendments_fn = amendments_fn

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        if self._events_fn is None:
            return ()
        return filter_events_window(
            self._events_fn(str(instrument_id)), start=start, end=end, as_of=as_of
        )

    def get_schedule(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleSchedule | None:
        return None if self._schedule_fn is None else self._schedule_fn(str(instrument_id), as_of)

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NoticeRecord, ...]:
        return () if self._notices_fn is None else tuple(self._notices_fn(str(instrument_id)))

    def get_exercises(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ExerciseRecord, ...]:
        return () if self._exercises_fn is None else tuple(self._exercises_fn(str(instrument_id)))

    def get_assignments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AssignmentRecord, ...]:
        return () if self._assignments_fn is None else tuple(self._assignments_fn(str(instrument_id)))

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        return () if self._deliveries_fn is None else tuple(self._deliveries_fn(str(instrument_id)))

    def get_nominations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NominationRecord, ...]:
        return () if self._nominations_fn is None else tuple(self._nominations_fn(str(instrument_id)))

    def get_allocations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AllocationRecord, ...]:
        return () if self._allocations_fn is None else tuple(self._allocations_fn(str(instrument_id)))

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ObservedFixingRecord, ...]:
        return () if self._fixings_fn is None else tuple(self._fixings_fn(str(instrument_id)))

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]:
        return () if self._settlements_fn is None else tuple(self._settlements_fn(str(instrument_id)))

    def get_payment_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        if self._payments_fn is None:
            return ()
        return filter_events_window(
            self._payments_fn(str(instrument_id)), start=start, end=end, as_of=as_of
        )

    def get_amendments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        if self._amendments_fn is None:
            return ()
        return filter_events_window(self._amendments_fn(str(instrument_id)), as_of=as_of)

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return self.get_events(instrument_id, start=start, end=end, as_of=as_of)


class LifecycleProviderRegistry:
    """Thread-safe registry managing external lifecycle data providers."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._providers: dict[str, object] = {}

    def register_provider(self, provider: object, *, replace: bool = False) -> None:
        pid = getattr(provider, "provider_id", None)
        if not isinstance(pid, str) or not pid.strip():
            raise TypeError("Registered provider must expose a non-blank string provider_id")
        with self._lock:
            if not replace and pid in self._providers:
                raise ValueError(f"Lifecycle provider {pid!r} is already registered")
            self._providers[pid] = provider

    def unregister_provider(self, provider_id: str) -> None:
        with self._lock:
            if provider_id not in self._providers:
                raise KeyError(f"Unknown lifecycle provider {provider_id!r}")
            del self._providers[provider_id]

    def get_provider(self, provider_id: str) -> object:
        with self._lock:
            try:
                return self._providers[provider_id]
            except KeyError as exc:
                raise KeyError(f"Unknown lifecycle provider {provider_id!r}") from exc

    def list_providers(self, *, protocol: type | None = None) -> tuple[str, ...]:
        with self._lock:
            return tuple(
                sorted(
                    pid
                    for pid, prov in self._providers.items()
                    if protocol is None or isinstance(prov, protocol)
                )
            )

    def build_composite(
        self,
        *,
        provider_id: str = "registry.composite",
        conflict_policy: CompositeConflictPolicy | str = CompositeConflictPolicy.RAISE_ON_CONFLICT,
    ) -> CompositeLifecycleAdapter:
        with self._lock:
            ordered = tuple(self._providers[pid] for pid in sorted(self._providers))
        return CompositeLifecycleAdapter(
            ordered, provider_id=provider_id, conflict_policy=conflict_policy
        )
