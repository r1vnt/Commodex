"""Fluent immutable builder for assembling custom lifecycle schedules."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

from ....core.calendar.business_days import BusinessDayCalendar
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..events.ordering import EventOrderingPolicy, order_events
from ..types import (
    LifecycleEvent,
    LifecycleId,
    LifecycleMetadata,
    LifecycleSchedule,
)
from .anchors import AnchorValues, EventAnchorRule
from .base import filter_schedule_by_range
from .conditional import ConditionalBranch
from .deadlines import DeadlineRule, build_schedule_deadlines
from .windows import WindowRule, build_schedule_windows

__all__ = ("LifecycleScheduleBuilder",)


@dataclass(frozen=True, slots=True)
class LifecycleScheduleBuilder:
    """Immutable fluent builder composing explicit events, anchor rules, windows, and deadlines."""

    schedule_id: str
    lifecycle_id: LifecycleId | str
    instrument_id: InstrumentId | str
    rules: tuple[EventAnchorRule, ...] = ()
    explicit_events: tuple[LifecycleEvent, ...] = ()
    window_rules: tuple[WindowRule, ...] = ()
    deadline_rules: tuple[DeadlineRule, ...] = ()
    conditional_branches: tuple[ConditionalBranch, ...] = ()
    as_of: datetime | UTCTimestamp | None = None
    specification_version: SpecificationVersion | str | None = None
    metadata: LifecycleMetadata | None = None

    def with_rules(self, rules: Iterable[EventAnchorRule]) -> LifecycleScheduleBuilder:
        return LifecycleScheduleBuilder(
            schedule_id=self.schedule_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            rules=(*self.rules, *tuple(rules)),
            explicit_events=self.explicit_events,
            window_rules=self.window_rules,
            deadline_rules=self.deadline_rules,
            conditional_branches=self.conditional_branches,
            as_of=self.as_of,
            specification_version=self.specification_version,
            metadata=self.metadata,
        )

    def with_events(self, events: Iterable[LifecycleEvent]) -> LifecycleScheduleBuilder:
        return LifecycleScheduleBuilder(
            schedule_id=self.schedule_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            rules=self.rules,
            explicit_events=(*self.explicit_events, *tuple(events)),
            window_rules=self.window_rules,
            deadline_rules=self.deadline_rules,
            conditional_branches=self.conditional_branches,
            as_of=self.as_of,
            specification_version=self.specification_version,
            metadata=self.metadata,
        )

    def with_windows(self, window_rules: Iterable[WindowRule]) -> LifecycleScheduleBuilder:
        return LifecycleScheduleBuilder(
            schedule_id=self.schedule_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            rules=self.rules,
            explicit_events=self.explicit_events,
            window_rules=(*self.window_rules, *tuple(window_rules)),
            deadline_rules=self.deadline_rules,
            conditional_branches=self.conditional_branches,
            as_of=self.as_of,
            specification_version=self.specification_version,
            metadata=self.metadata,
        )

    def with_deadlines(self, deadline_rules: Iterable[DeadlineRule]) -> LifecycleScheduleBuilder:
        return LifecycleScheduleBuilder(
            schedule_id=self.schedule_id,
            lifecycle_id=self.lifecycle_id,
            instrument_id=self.instrument_id,
            rules=self.rules,
            explicit_events=self.explicit_events,
            window_rules=self.window_rules,
            deadline_rules=(*self.deadline_rules, *tuple(deadline_rules)),
            conditional_branches=self.conditional_branches,
            as_of=self.as_of,
            specification_version=self.specification_version,
            metadata=self.metadata,
        )

    def build(
        self,
        *,
        anchor_values: AnchorValues | None = None,
        calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
        branch_flags: Mapping[str, object] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        ordering_policy: EventOrderingPolicy | None = None,
    ) -> LifecycleSchedule:
        from .generator import generate_event_schedule

        generated_events: list[LifecycleEvent] = list(self.explicit_events)
        cal_versions: dict[str, str] = {}
        if self.rules or self.conditional_branches:
            gen = generate_event_schedule(
                self.rules,
                schedule_id=self.schedule_id,
                lifecycle_id=self.lifecycle_id,
                instrument_id=self.instrument_id,
                anchor_values=anchor_values or AnchorValues(),
                calendars=calendars,
                conditional_branches=self.conditional_branches,
                branch_flags=branch_flags,
                as_of=self.as_of,
                specification_version=self.specification_version,
                ordering_policy=ordering_policy,
                metadata=self.metadata,
            )
            generated_events.extend(gen.events)
            cal_versions.update(gen.calendar_versions)

        ordered = order_events(generated_events, policy=ordering_policy)
        windows = build_schedule_windows(ordered, self.window_rules)
        deadlines = build_schedule_deadlines(ordered, self.deadline_rules, calendars=calendars)
        sched = LifecycleSchedule(
            schedule_id=self.schedule_id,
            lifecycle_id=LifecycleId(self.lifecycle_id),
            instrument_id=InstrumentId(self.instrument_id),
            events=ordered,
            windows=windows,
            deadlines=deadlines,
            as_of=self.as_of,  # type: ignore[arg-type]
            specification_version=SpecificationVersion(self.specification_version) if self.specification_version else None,
            calendar_versions=cal_versions,
            metadata=self.metadata,
        )
        return filter_schedule_by_range(sched, start_date=start_date, end_date=end_date)
