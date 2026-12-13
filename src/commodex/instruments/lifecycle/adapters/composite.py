"""Composite multi-provider lifecycle adapter routing across heterogeneous sources (Section 25)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ..delivery.types import DeliveryRecord
from ..events.serialisation import event_fingerprint
from ..exercise.types import AssignmentRecord, ExerciseRecord
from ..fixing.types import ObservedFixingRecord
from ..nominations.types import AllocationRecord, NominationRecord
from ..notices.types import NoticeRecord
from ..settlement.types import SettlementLifecycleRecord
from ..types import LifecycleEvent, LifecycleSchedule
from .base import (
    AmendmentProvider,
    BaseLifecycleAdapter,
    DeliveryEventProvider,
    ExerciseEventProvider,
    FixingEventProvider,
    HistoricalLifecycleProvider,
    LifecycleAdapterError,
    LifecycleEventProvider,
    LifecycleProviderCategory,
    LifecycleScheduleProvider,
    NominationEventProvider,
    NoticeProvider,
    PaymentEventProvider,
    SettlementEventProvider,
)

__all__ = (
    "CompositeConflictPolicy",
    "CompositeLifecycleAdapter",
)


class CompositeConflictPolicy(StrEnum):
    """Conflict handling when multiple providers supply the same event identifier."""

    FIRST_WINS = "first_wins"
    LAST_WINS = "last_wins"
    RAISE_ON_CONFLICT = "raise_on_conflict"
    KEEP_ALL = "keep_all"


def _merge_events(
    groups: Iterable[tuple[LifecycleEvent, ...]],
    policy: CompositeConflictPolicy,
) -> tuple[LifecycleEvent, ...]:
    if policy is CompositeConflictPolicy.KEEP_ALL:
        out: list[LifecycleEvent] = []
        for grp in groups:
            out.extend(grp)
        return tuple(out)

    by_id: dict[str, LifecycleEvent] = {}
    order: list[str] = []
    for grp in groups:
        for ev in grp:
            eid = str(ev.event_id)
            if eid not in by_id:
                by_id[eid] = ev
                order.append(eid)
                continue
            existing = by_id[eid]
            if policy is CompositeConflictPolicy.FIRST_WINS:
                continue
            if policy is CompositeConflictPolicy.LAST_WINS:
                by_id[eid] = ev
                continue
            if policy is CompositeConflictPolicy.RAISE_ON_CONFLICT:
                if event_fingerprint(existing) != event_fingerprint(ev):
                    raise LifecycleAdapterError(
                        f"Conflicting lifecycle event definitions for event_id {eid!r} across composite providers"
                    )
    return tuple(by_id[eid] for eid in order)


class CompositeLifecycleAdapter(BaseLifecycleAdapter):
    """Routes each capability query to all registered sub-providers supporting that protocol."""

    def __init__(
        self,
        providers: Iterable[object] = (),
        *,
        provider_id: str = "composite.lifecycle",
        conflict_policy: CompositeConflictPolicy | str = CompositeConflictPolicy.RAISE_ON_CONFLICT,
    ) -> None:
        super().__init__(provider_id, category=LifecycleProviderCategory.INTERNAL_SYSTEM)
        self._providers: tuple[object, ...] = tuple(providers)
        self._policy = CompositeConflictPolicy(conflict_policy)

    @property
    def providers(self) -> tuple[object, ...]:
        return self._providers

    @property
    def conflict_policy(self) -> CompositeConflictPolicy:
        return self._policy

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        groups = [
            p.get_events(instrument_id, start=start, end=end, as_of=as_of)
            for p in self._providers
            if isinstance(p, LifecycleEventProvider)
        ]
        return _merge_events(groups, self._policy)

    def get_schedule(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleSchedule | None:
        for p in self._providers:
            if isinstance(p, LifecycleScheduleProvider):
                sched = p.get_schedule(instrument_id, as_of=as_of)
                if sched is not None:
                    return sched
        return None

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NoticeRecord, ...]:
        out: list[NoticeRecord] = []
        for p in self._providers:
            if isinstance(p, NoticeProvider):
                out.extend(p.get_notices(instrument_id, as_of=as_of))
        return tuple(out)

    def get_exercises(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ExerciseRecord, ...]:
        out: list[ExerciseRecord] = []
        for p in self._providers:
            if isinstance(p, ExerciseEventProvider):
                out.extend(p.get_exercises(instrument_id, as_of=as_of))
        return tuple(out)

    def get_assignments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AssignmentRecord, ...]:
        out: list[AssignmentRecord] = []
        for p in self._providers:
            if isinstance(p, ExerciseEventProvider):
                out.extend(p.get_assignments(instrument_id, as_of=as_of))
        return tuple(out)

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        out: list[DeliveryRecord] = []
        for p in self._providers:
            if isinstance(p, DeliveryEventProvider):
                out.extend(p.get_deliveries(instrument_id, as_of=as_of))
        return tuple(out)

    def get_nominations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NominationRecord, ...]:
        out: list[NominationRecord] = []
        for p in self._providers:
            if isinstance(p, NominationEventProvider):
                out.extend(p.get_nominations(instrument_id, as_of=as_of))
        return tuple(out)

    def get_allocations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AllocationRecord, ...]:
        out: list[AllocationRecord] = []
        for p in self._providers:
            if isinstance(p, NominationEventProvider):
                out.extend(p.get_allocations(instrument_id, as_of=as_of))
        return tuple(out)

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ObservedFixingRecord, ...]:
        out: list[ObservedFixingRecord] = []
        for p in self._providers:
            if isinstance(p, FixingEventProvider):
                out.extend(p.get_fixings(instrument_id, start=start, end=end, as_of=as_of))
        return tuple(out)

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]:
        out: list[SettlementLifecycleRecord] = []
        for p in self._providers:
            if isinstance(p, SettlementEventProvider):
                out.extend(p.get_settlements(instrument_id, as_of=as_of))
        return tuple(out)

    def get_payment_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        groups = [
            p.get_payment_events(instrument_id, start=start, end=end, as_of=as_of)
            for p in self._providers
            if isinstance(p, PaymentEventProvider)
        ]
        return _merge_events(groups, self._policy)

    def get_amendments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        groups = [
            p.get_amendments(instrument_id, as_of=as_of)
            for p in self._providers
            if isinstance(p, AmendmentProvider)
        ]
        return _merge_events(groups, self._policy)

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        groups = [
            p.get_historical_events(instrument_id, as_of=as_of, start=start, end=end)
            for p in self._providers
            if isinstance(p, HistoricalLifecycleProvider)
        ]
        return _merge_events(groups, self._policy)
