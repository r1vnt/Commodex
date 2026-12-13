"""Dedicated settlement, payment, and exercise/assignment provider adapters (Section 25.1)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ..exercise.types import AssignmentRecord, ExerciseRecord
from ..queries.events import _compare_points
from ..settlement.types import SettlementLifecycleRecord
from ..types import LifecycleEvent, _temporal_point
from .base import (
    BaseLifecycleAdapter,
    LifecycleProviderCategory,
    filter_events_window,
)

__all__ = (
    "InMemorySettlementProvider",
    "CallbackSettlementProvider",
    "InMemoryPaymentProvider",
    "InMemoryExerciseProvider",
)


def _settlement_ref_point(rec: SettlementLifecycleRecord):
    return (
        rec.dates.settlement_calculation_date
        or rec.dates.settlement_due_date
        or rec.dates.settlement_reference_date
        or rec.dates.cash_payment_date
        or rec.dates.physical_settlement_date
    )


class InMemorySettlementProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`SettlementEventProvider`."""

    def __init__(
        self,
        provider_id: str = "settlement.memory",
        *,
        settlements: Iterable[SettlementLifecycleRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CLEARING_HOUSE,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._by_inst: dict[str, list[SettlementLifecycleRecord]] = {}
        for s in settlements:
            self.add_settlement(s)

    def add_settlement(self, settlement: SettlementLifecycleRecord) -> None:
        if not isinstance(settlement, SettlementLifecycleRecord):
            raise TypeError("settlement must be a SettlementLifecycleRecord")
        self._by_inst.setdefault(str(settlement.instrument_id), []).append(settlement)

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._by_inst.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        out: list[SettlementLifecycleRecord] = []
        for rec in items:
            pt = _settlement_ref_point(rec)
            if pt is None or _compare_points(pt, cutoff) <= 0:
                out.append(rec)
        return tuple(out)


class CallbackSettlementProvider(BaseLifecycleAdapter):
    """Adapts a clearing-house or settlement-agent callable into a :class:`SettlementEventProvider`."""

    def __init__(
        self,
        provider_id: str,
        fetch_fn: Callable[[str], Iterable[SettlementLifecycleRecord]],
        *,
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CLEARING_HOUSE,
    ) -> None:
        super().__init__(provider_id, category=category)
        if not callable(fetch_fn):
            raise TypeError("fetch_fn must be callable")
        self._fetch_fn = fetch_fn

    def get_settlements(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[SettlementLifecycleRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = tuple(self._fetch_fn(str(instrument_id)))
        if cutoff is None:
            return items
        return tuple(
            rec
            for rec in items
            if (pt := _settlement_ref_point(rec)) is None or _compare_points(pt, cutoff) <= 0
        )


class InMemoryPaymentProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`PaymentEventProvider`."""

    def __init__(
        self,
        provider_id: str = "payments.memory",
        *,
        payment_events: Iterable[LifecycleEvent] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.PAYMENT_PROCESSOR,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._by_inst: dict[str, list[LifecycleEvent]] = {}
        for ev in payment_events:
            self.add_payment_event(ev)

    def add_payment_event(self, event: LifecycleEvent) -> None:
        if not isinstance(event, LifecycleEvent):
            raise TypeError("event must be a LifecycleEvent")
        self._by_inst.setdefault(str(event.instrument_id), []).append(event)

    def get_payment_events(
        self,
        instrument_id: str,
        *,
        start: date | datetime | UTCTimestamp | None = None,
        end: date | datetime | UTCTimestamp | None = None,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[LifecycleEvent, ...]:
        return filter_events_window(
            self._by_inst.get(str(instrument_id), ()),
            start=start,
            end=end,
            as_of=as_of,
        )


class InMemoryExerciseProvider(BaseLifecycleAdapter):
    """In-memory implementation of :class:`ExerciseEventProvider`."""

    def __init__(
        self,
        provider_id: str = "exercise.memory",
        *,
        exercises: Iterable[ExerciseRecord] = (),
        assignments: Iterable[AssignmentRecord] = (),
        category: LifecycleProviderCategory | str = LifecycleProviderCategory.CLEARING_HOUSE,
    ) -> None:
        super().__init__(provider_id, category=category)
        self._ex: dict[str, list[ExerciseRecord]] = {}
        self._asg: dict[str, list[AssignmentRecord]] = {}
        for e in exercises:
            self.add_exercise(e)
        for a in assignments:
            self.add_assignment(a)

    def add_exercise(self, exercise: ExerciseRecord) -> None:
        if not isinstance(exercise, ExerciseRecord):
            raise TypeError("exercise must be an ExerciseRecord")
        self._ex.setdefault(str(exercise.instrument_id), []).append(exercise)

    def add_assignment(self, assignment: AssignmentRecord) -> None:
        if not isinstance(assignment, AssignmentRecord):
            raise TypeError("assignment must be an AssignmentRecord")
        self._asg.setdefault(str(assignment.instrument_id), []).append(assignment)

    def get_exercises(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[ExerciseRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._ex.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        return tuple(e for e in items if _compare_points(e.exercise_at, cutoff) <= 0)

    def get_assignments(
        self,
        instrument_id: str,
        *,
        as_of: date | datetime | UTCTimestamp | None = None,
    ) -> tuple[AssignmentRecord, ...]:
        cutoff = _temporal_point(as_of, "as_of")
        items = self._asg.get(str(instrument_id), ())
        if cutoff is None:
            return tuple(items)
        return tuple(a for a in items if _compare_points(a.assigned_at, cutoff) <= 0)
