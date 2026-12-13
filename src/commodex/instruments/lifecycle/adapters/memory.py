"""Thread-safe in-memory lifecycle adapter implementing all 11 Section 25.1 provider protocols."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from threading import RLock

from ....core.calendar.types import UTCTimestamp
from ..delivery.types import DeliveryRecord
from ..enums import LifecycleEventCategory, LifecycleEventType
from ..exercise.types import AssignmentRecord, ExerciseRecord
from ..fixing.types import ObservedFixingRecord
from ..nominations.types import AllocationRecord, NominationRecord
from ..notices.types import NoticeRecord
from ..queries.events import _compare_points
from ..settlement.types import SettlementLifecycleRecord
from ..types import LifecycleEvent, LifecycleSchedule, TemporalPoint, _temporal_point
from .base import (
    BaseLifecycleAdapter,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = ("InMemoryLifecycleAdapter",)


def _before_or_at(pt: TemporalPoint | None, cutoff: TemporalPoint | None) -> bool:
    if cutoff is None or pt is None:
        return True
    return _compare_points(pt, cutoff) <= 0


class InMemoryLifecycleAdapter(BaseLifecycleAdapter):
    """Programmatic in-memory provider supporting all 11 lifecycle adapter protocols."""

    def __init__(
        self,
        provider_id: str = "memory.lifecycle",
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.INTERNAL_SYSTEM,
        events: Iterable[LifecycleEvent] = (),
        schedules: Iterable[LifecycleSchedule] = (),
        notices: Iterable[NoticeRecord] = (),
        exercises: Iterable[ExerciseRecord] = (),
        assignments: Iterable[AssignmentRecord] = (),
        deliveries: Iterable[DeliveryRecord] = (),
        nominations: Iterable[NominationRecord] = (),
        allocations: Iterable[AllocationRecord] = (),
        fixings: Iterable[ObservedFixingRecord] = (),
        settlements: Iterable[SettlementLifecycleRecord] = (),
    ) -> None:
        super().__init__(provider_id, category=category)
        self._lock = RLock()
        self._events: dict[str, list[LifecycleEvent]] = {}
        self._schedules: dict[str, list[LifecycleSchedule]] = {}
        self._notices: dict[str, list[NoticeRecord]] = {}
        self._exercises: dict[str, list[ExerciseRecord]] = {}
        self._assignments: dict[str, list[AssignmentRecord]] = {}
        self._deliveries: dict[str, list[DeliveryRecord]] = {}
        self._nominations: dict[str, list[NominationRecord]] = {}
        self._allocations: dict[str, list[AllocationRecord]] = {}
        self._fixings: dict[str, list[ObservedFixingRecord]] = {}
        self._settlements: dict[str, list[SettlementLifecycleRecord]] = {}

        for ev in events:
            self.add_event(ev)
        for sch in schedules:
            self.add_schedule(sch)
        for n in notices:
            self.add_notice(n)
        for ex in exercises:
            self.add_exercise(ex)
        for asg in assignments:
            self.add_assignment(asg)
        for d in deliveries:
            self.add_delivery(d)
        for nom in nominations:
            self.add_nomination(nom)
        for alloc in allocations:
            self.add_allocation(alloc)
        for fx in fixings:
            self.add_fixing(fx)
        for st in settlements:
            self.add_settlement(st)

    def add_event(self, event: LifecycleEvent) -> None:
        if not isinstance(event, LifecycleEvent):
            raise TypeError("event must be a LifecycleEvent")
        with self._lock:
            self._events.setdefault(str(event.instrument_id), []).append(event)

    def add_schedule(self, schedule: LifecycleSchedule) -> None:
        if not isinstance(schedule, LifecycleSchedule):
            raise TypeError("schedule must be a LifecycleSchedule")
        with self._lock:
            self._schedules.setdefault(str(schedule.instrument_id), []).append(schedule)

    def add_notice(self, notice: NoticeRecord) -> None:
        if not isinstance(notice, NoticeRecord):
            raise TypeError("notice must be a NoticeRecord")
        with self._lock:
            self._notices.setdefault(str(notice.instrument_id), []).append(notice)

    def add_exercise(self, exercise: ExerciseRecord) -> None:
        if not isinstance(exercise, ExerciseRecord):
            raise TypeError("exercise must be an ExerciseRecord")
        with self._lock:
            self._exercises.setdefault(str(exercise.instrument_id), []).append(exercise)

    def add_assignment(self, assignment: AssignmentRecord) -> None:
        if not isinstance(assignment, AssignmentRecord):
            raise TypeError("assignment must be an AssignmentRecord")
        with self._lock:
            self._assignments.setdefault(str(assignment.instrument_id), []).append(assignment)

    def add_delivery(self, delivery: DeliveryRecord) -> None:
        if not isinstance(delivery, DeliveryRecord):
            raise TypeError("delivery must be a DeliveryRecord")
        with self._lock:
            self._deliveries.setdefault(str(delivery.instrument_id), []).append(delivery)

    def add_nomination(self, nomination: NominationRecord) -> None:
        if not isinstance(nomination, NominationRecord):
            raise TypeError("nomination must be a NominationRecord")
        with self._lock:
            self._nominations.setdefault(str(nomination.instrument_id), []).append(nomination)

    def add_allocation(self, allocation: AllocationRecord) -> None:
        if not isinstance(allocation, AllocationRecord):
            raise TypeError("allocation must be an AllocationRecord")
        with self._lock:
            self._allocations.setdefault(str(allocation.instrument_id), []).append(allocation)

    def add_fixing(self, fixing: ObservedFixingRecord) -> None:
        if not isinstance(fixing, ObservedFixingRecord):
            raise TypeError("fixing must be an ObservedFixingRecord")
        with self._lock:
            self._fixings.setdefault(str(fixing.instrument_id), []).append(fixing)

    def add_settlement(self, settlement: SettlementLifecycleRecord) -> None:
        if not isinstance(settlement, SettlementLifecycleRecord):
            raise TypeError("settlement must be a SettlementLifecycleRecord")
        with self._lock:
            self._settlements.setdefault(str(settlement.instrument_id), []).append(settlement)

    def list_instruments(self) -> tuple[str, ...]:
        with self._lock:
            keys: set[str] = set()
            for store in (
                self._events,
                self._schedules,
                self._notices,
                self._exercises,
                self._assignments,
                self._deliveries,
                self._nominations,
                self._allocations,
                self._fixings,
                self._settlements,
            ):
                keys.update(store.keys())
            return tuple(sorted(keys))

    # --- Protocol implementations ---

    def get_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        with self._lock:
            raw = tuple(self._events.get(str(instrument_id), ()))
        return filter_events_window(raw, start=start, end=end, as_of=as_of)

    def get_schedule(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> LifecycleSchedule | None:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._schedules.get(str(instrument_id), ()))
        if not items:
            return None
        if cutoff is None:
            return items[-1]
        eligible = [s for s in items if _before_or_at(s.as_of, cutoff)]
        return eligible[-1] if eligible else None

    def get_notices(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NoticeRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._notices.get(str(instrument_id), ()))
        return tuple(
            n for n in items if _before_or_at(n.recorded_at or n.published_at or n.notice_at, cutoff)
        )

    def get_exercises(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ExerciseRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._exercises.get(str(instrument_id), ()))
        return tuple(ex for ex in items if _before_or_at(ex.exercise_at, cutoff))

    def get_assignments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AssignmentRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._assignments.get(str(instrument_id), ()))
        return tuple(a for a in items if _before_or_at(a.assigned_at, cutoff))

    def get_deliveries(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._deliveries.get(str(instrument_id), ()))
        return tuple(d for d in items if _before_or_at(d.delivered_at, cutoff))

    def get_nominations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[NominationRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._nominations.get(str(instrument_id), ()))
        return tuple(n for n in items if _before_or_at(n.submitted_at, cutoff))

    def get_allocations(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AllocationRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._allocations.get(str(instrument_id), ()))
        return tuple(a for a in items if _before_or_at(a.allocated_at, cutoff))

    def get_fixings(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ObservedFixingRecord, ...]:
        st = _temporal_point(start, "start")
        en = _temporal_point(end, "end")
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._fixings.get(str(instrument_id), ()))
        out: list[ObservedFixingRecord] = []
        for fx in items:
            if not _before_or_at(fx.published_at or fx.received_at, cutoff):
                continue
            if st is not None and _compare_points(fx.fixing_date, st) < 0:
                continue
            if en is not None and _compare_points(fx.fixing_date, en) > 0:
                continue
            out.append(fx)
        return tuple(out)

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        with self._lock:
            items = tuple(self._settlements.get(str(instrument_id), ()))
        out: list[SettlementLifecycleRecord] = []
        for rec in items:
            ref_pt = (
                rec.dates.settlement_calculation_date
                or rec.dates.settlement_due_date
                or rec.dates.settlement_reference_date
                or rec.dates.cash_payment_date
                or rec.dates.physical_settlement_date
            )
            if _before_or_at(ref_pt, cutoff):
                out.append(rec)
        return tuple(out)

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
            if _event_category(ev) is LifecycleEventCategory.PAYMENT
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
            if _event_category(ev) is LifecycleEventCategory.AMENDMENTS
        )

    def get_historical_events(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        if as_of is None:
            raise ValueError("as_of is required for historical lifecycle queries")
        return self.get_events(instrument_id, start=start, end=end, as_of=as_of)


def _event_category(ev: LifecycleEvent) -> LifecycleEventCategory | None:
    try:
        return LifecycleEventType(ev.event_type).category
    except ValueError:
        return None
