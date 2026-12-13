"""Deterministic batch schedule generation across multiple contracts with per-item error capture."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

from ....core.calendar.business_days import BusinessDayCalendar
from ....core.calendar.types import CalendarDefinition
from ...specifications.identifiers import InstrumentId
from ..types import LifecycleId, LifecycleSchedule
from .anchors import AnchorValues
from .generator import generate_event_schedule
from .templates import ScheduleTemplate

__all__ = (
    "BatchScheduleRequest",
    "BatchScheduleItem",
    "BatchScheduleResult",
    "generate_schedules_batch",
)


@dataclass(frozen=True, slots=True)
class BatchScheduleRequest:
    """Single contract schedule generation request inside a batch."""

    schedule_id: str
    lifecycle_id: LifecycleId | str
    instrument_id: InstrumentId | str
    template: ScheduleTemplate
    anchor_values: AnchorValues
    branch_flags: Mapping[str, object] = field(default_factory=dict)
    start_date: date | None = None
    end_date: date | None = None


@dataclass(frozen=True, slots=True)
class BatchScheduleItem:
    """Per-request outcome (either generated schedule or structured error message)."""

    schedule_id: str
    instrument_id: str
    schedule: LifecycleSchedule | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.schedule is not None and self.error is None


@dataclass(frozen=True, slots=True)
class BatchScheduleResult:
    """Aggregate deterministic result across a batch of schedule generation requests."""

    items: tuple[BatchScheduleItem, ...]

    @property
    def succeeded(self) -> tuple[BatchScheduleItem, ...]:
        return tuple(i for i in self.items if i.ok)

    @property
    def failed(self) -> tuple[BatchScheduleItem, ...]:
        return tuple(i for i in self.items if not i.ok)

    @property
    def all_succeeded(self) -> bool:
        return not self.failed


def generate_schedules_batch(
    requests: Iterable[BatchScheduleRequest],
    *,
    calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
) -> BatchScheduleResult:
    """Generate schedules for every request independently, capturing per-item failures without aborting."""
    items: list[BatchScheduleItem] = []
    for req in requests:
        try:
            sched = generate_event_schedule(
                req.template.rules,
                schedule_id=req.schedule_id,
                lifecycle_id=req.lifecycle_id,
                instrument_id=req.instrument_id,
                anchor_values=req.anchor_values,
                calendars=calendars,
                conditional_branches=req.template.conditional_branches,
                branch_flags=req.branch_flags,
                window_rules=req.template.window_rules,
                deadline_rules=req.template.deadline_rules,
                start_date=req.start_date,
                end_date=req.end_date,
            )
            items.append(
                BatchScheduleItem(
                    schedule_id=req.schedule_id,
                    instrument_id=str(req.instrument_id),
                    schedule=sched,
                )
            )
        except Exception as exc:
            items.append(
                BatchScheduleItem(
                    schedule_id=req.schedule_id,
                    instrument_id=str(req.instrument_id),
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return BatchScheduleResult(items=tuple(items))
