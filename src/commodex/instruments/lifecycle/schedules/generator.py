"""Complete and partial lifecycle schedule generators (Section 5.2).

Assembles Core Calendar-computed dates into deterministically ordered
:class:`LifecycleSchedule` and :class:`InstrumentLifecycle` objects while
supporting multi-hop event anchors, omitted optional events, conditional
branches, and partial date-range generation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime

from ....core.calendar.business_days import BusinessDayCalendar, business_date_range
from ....core.calendar.types import CalendarDefinition, DateRange, UTCTimestamp, YearMonth
from ...specifications.identifiers import InstrumentId, SpecificationVersion
from ..base import InstrumentLifecycle
from ..enums import (
    CalendarLifecycleState,
    LifecycleCompleteness,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleTriggerType,
)
from ..events.factory import create_scheduled_event
from ..events.ordering import EventOrderingPolicy, order_events
from ..types import (
    LifecycleEvent,
    LifecycleId,
    LifecycleMetadata,
    LifecycleSchedule,
)
from .anchors import (
    AnchorValues,
    EventAnchorRule,
    OffsetUnit,
    ScheduleAnchorType,
    lookup_base_anchor_date,
    resolve_anchor_date,
)
from .base import filter_schedule_by_range
from .conditional import ConditionalBranch, evaluate_conditional_branches
from .deadlines import DeadlineRule, build_schedule_deadlines
from .templates import ScheduleTemplate
from .windows import WindowRule, build_schedule_windows

__all__ = (
    "generate_event_schedule",
    "generate_lifecycle",
    "generate_listing_schedule",
    "generate_delivery_schedule",
    "generate_fixing_schedule",
    "generate_settlement_schedule",
)


def _calendar_versions(calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for cid, cal in sorted(calendars.items()):
        if isinstance(cal, CalendarDefinition):
            versions[cid] = cal.version
        elif hasattr(cal, "definition") and isinstance(cal.definition, CalendarDefinition):
            versions[cid] = cal.definition.version
    return versions


def generate_event_schedule(
    rules: Iterable[EventAnchorRule],
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    anchor_values: AnchorValues,
    calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
    conditional_branches: Iterable[ConditionalBranch] = (),
    branch_flags: Mapping[str, object] | None = None,
    window_rules: Iterable[WindowRule] = (),
    deadline_rules: Iterable[DeadlineRule] = (),
    start_date: date | None = None,
    end_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    ordering_policy: EventOrderingPolicy | None = None,
    metadata: LifecycleMetadata | None = None,
) -> LifecycleSchedule:
    """Resolve anchored event rules into a deterministically ordered :class:`LifecycleSchedule`.

    Supports multi-hop anchor chains (regardless of rule input order), omitted
    optional events, conditional branches, and partial generation over
    ``[start_date, end_date]``.
    """
    cal_map = calendars or {}
    active_rules = list(rules)
    active_rules.extend(evaluate_conditional_branches(conditional_branches, branch_flags))

    resolved_by_type: dict[LifecycleEventType, LifecycleEvent] = {}
    generated: list[LifecycleEvent] = []
    pending: list[EventAnchorRule] = list(active_rules)

    # Multi-pass resolution so dependent anchor rules resolve regardless of declaration order
    while pending:
        progressed = False
        next_pending: list[EventAnchorRule] = []
        for rule in pending:
            base_date, _ = lookup_base_anchor_date(
                rule,
                anchor_values,
                resolved_by_type=resolved_by_type,
            )
            if base_date is None:
                next_pending.append(rule)
                continue
            cal = cal_map.get(rule.calendar_id) if rule.calendar_id else None
            scheduled_date, anchor_event = resolve_anchor_date(
                rule,
                anchor_values,
                resolved_by_type=resolved_by_type,
                calendar=cal,
            )
            # Only create causal predecessor dependency when the event is anchored forward (>= 0 offset)
            deps = (
                (anchor_event.event_id,)
                if (rule.depends_on_anchor and anchor_event is not None and rule.offset >= 0)
                else ()
            )
            ev = create_scheduled_event(
                instrument_id=instrument_id,
                event_type=rule.event_type,
                scheduled_at=scheduled_date,
                effective_at=scheduled_date,
                status=LifecycleEventStatus.SCHEDULED,
                trigger_type=(
                    LifecycleTriggerType.RELATIVE if anchor_event is not None else LifecycleTriggerType.DATE_BASED
                ),
                calendar_id=rule.calendar_id,
                rule_id=rule.rule_id,
                specification_version=specification_version,
                dependencies=deps,
                sequence_number=rule.sequence_number,
                metadata=metadata,
            ).to_lifecycle_event()
            generated.append(ev)
            resolved_by_type[rule.event_type] = ev
            progressed = True

        if not progressed:
            required_missing = [r for r in next_pending if not r.optional]
            if required_missing:
                missing_desc = ", ".join(
                    f"{r.rule_id} (anchor={r.anchor.value})" for r in required_missing
                )
                raise LookupError(f"Unable to resolve required schedule rules: {missing_desc}")
            break
        pending = next_pending

    ordered = order_events(generated, policy=ordering_policy)
    windows = build_schedule_windows(ordered, window_rules)
    deadlines = build_schedule_deadlines(ordered, deadline_rules, calendars=cal_map)
    completeness = (
        LifecycleCompleteness.PARTIAL
        if (start_date is not None or end_date is not None)
        else LifecycleCompleteness.COMPLETE
    )
    schedule = LifecycleSchedule(
        schedule_id=schedule_id,
        lifecycle_id=LifecycleId(lifecycle_id),
        instrument_id=InstrumentId(instrument_id),
        events=ordered,
        windows=windows,
        deadlines=deadlines,
        as_of=as_of,  # type: ignore[arg-type]
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        calendar_versions=_calendar_versions(cal_map),
        completeness=completeness,
        metadata=metadata,
    )
    return filter_schedule_by_range(schedule, start_date=start_date, end_date=end_date)


def generate_lifecycle(
    template: ScheduleTemplate,
    *,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    anchor_values: AnchorValues,
    calendars: Mapping[str, CalendarDefinition | BusinessDayCalendar] | None = None,
    branch_flags: Mapping[str, object] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    specification_version: SpecificationVersion | str | None = None,
    initial_state: CalendarLifecycleState | str = CalendarLifecycleState.ANNOUNCED,
    ordering_policy: EventOrderingPolicy | None = None,
    metadata: LifecycleMetadata | None = None,
) -> InstrumentLifecycle:
    """Generate a validated :class:`InstrumentLifecycle` from a :class:`ScheduleTemplate`."""
    schedule = generate_event_schedule(
        template.rules,
        schedule_id=f"SCHED:{lifecycle_id}",
        lifecycle_id=lifecycle_id,
        instrument_id=instrument_id,
        anchor_values=anchor_values,
        calendars=calendars,
        conditional_branches=template.conditional_branches,
        branch_flags=branch_flags,
        window_rules=template.window_rules,
        deadline_rules=template.deadline_rules,
        start_date=start_date,
        end_date=end_date,
        as_of=as_of,
        specification_version=specification_version,
        ordering_policy=ordering_policy,
        metadata=metadata,
    )
    lifecycle = InstrumentLifecycle(
        lifecycle_id=LifecycleId(lifecycle_id),
        instrument_id=InstrumentId(instrument_id),
        specification_version=SpecificationVersion(specification_version) if specification_version else None,
        initial_state=initial_state,
        events=schedule.events,
        metadata=metadata,
    )
    lifecycle.validate()
    return lifecycle


def generate_listing_schedule(
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    listing_date: date,
    contract_month: YearMonth,
    trading_calendar: CalendarDefinition | BusinessDayCalendar,
    last_trade_offset_business_days: int = -2,
    expiry_offset_from_last_trade: int = 0,
    first_trade_offset_business_days: int = 0,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LifecycleSchedule:
    """Generate listing, first-trade, last-trade, and expiry schedule events via Core Calendar."""
    cal_id = getattr(trading_calendar, "calendar_id", "TRADING_CAL")
    rules = (
        EventAnchorRule(
            rule_id="LISTING.LIST",
            event_type=LifecycleEventType.LISTING,
            anchor=ScheduleAnchorType.LISTING_DATE,
            offset=0,
            calendar_id=cal_id,
        ),
        EventAnchorRule(
            rule_id="LISTING.FIRST_TRADE",
            event_type=LifecycleEventType.FIRST_TRADE,
            anchor=ScheduleAnchorType.LISTING_DATE,
            offset=first_trade_offset_business_days,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
            calendar_id=cal_id,
        ),
        EventAnchorRule(
            rule_id="LISTING.LAST_TRADE",
            event_type=LifecycleEventType.LAST_TRADE,
            anchor=ScheduleAnchorType.CONTRACT_MONTH,
            offset=last_trade_offset_business_days,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
            calendar_id=cal_id,
        ),
        EventAnchorRule(
            rule_id="LISTING.EXPIRY",
            event_type=LifecycleEventType.EXPIRY,
            anchor=ScheduleAnchorType.LAST_TRADING_DATE,
            offset=expiry_offset_from_last_trade,
            offset_unit=OffsetUnit.BUSINESS_DAYS,
            calendar_id=cal_id,
        ),
    )
    return generate_event_schedule(
        rules,
        schedule_id=schedule_id,
        lifecycle_id=lifecycle_id,
        instrument_id=instrument_id,
        anchor_values=AnchorValues(listing_date=listing_date, contract_month=contract_month),
        calendars={cal_id: trading_calendar},
        start_date=start_date,
        end_date=end_date,
    )


def generate_delivery_schedule(
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    delivery_start: date,
    delivery_end: date,
    delivery_calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    first_notice_offset_business_days: int | None = None,
    nomination_offset_business_days: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LifecycleSchedule:
    """Generate delivery start/end and optional first-notice / nomination schedule events."""
    if delivery_end < delivery_start:
        raise ValueError("delivery_end cannot precede delivery_start")
    cal_id = getattr(delivery_calendar, "calendar_id", "DELIVERY_CAL") if delivery_calendar else None
    calendars = {cal_id: delivery_calendar} if (cal_id and delivery_calendar is not None) else {}
    rules: list[EventAnchorRule] = []
    if first_notice_offset_business_days is not None:
        rules.append(
            EventAnchorRule(
                rule_id="DEL.FIRST_NOTICE",
                event_type=LifecycleEventType.FIRST_NOTICE,
                anchor=ScheduleAnchorType.DELIVERY_START,
                offset=first_notice_offset_business_days,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
    if nomination_offset_business_days is not None:
        rules.append(
            EventAnchorRule(
                rule_id="DEL.NOMINATION_DEADLINE",
                event_type=LifecycleEventType.NOMINATION_DEADLINE,
                anchor=ScheduleAnchorType.DELIVERY_START,
                offset=nomination_offset_business_days,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
    rules.extend(
        (
            EventAnchorRule(
                rule_id="DEL.START",
                event_type=LifecycleEventType.DELIVERY_START,
                anchor=ScheduleAnchorType.DELIVERY_START,
                offset=0,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
            ),
            EventAnchorRule(
                rule_id="DEL.END",
                event_type=LifecycleEventType.DELIVERY_END,
                anchor=ScheduleAnchorType.DELIVERY_END,
                offset=0,
                offset_unit=OffsetUnit.CALENDAR_DAYS,
            ),
        )
    )
    return generate_event_schedule(
        rules,
        schedule_id=schedule_id,
        lifecycle_id=lifecycle_id,
        instrument_id=instrument_id,
        anchor_values=AnchorValues(delivery_start=delivery_start, delivery_end=delivery_end),
        calendars=calendars,
        start_date=start_date,
        end_date=end_date,
    )


def generate_fixing_schedule(
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    fixing_start: date,
    fixing_end: date,
    fixing_calendar: CalendarDefinition | BusinessDayCalendar,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LifecycleSchedule:
    """Generate business-day benchmark fixing schedule over ``[fixing_start, fixing_end]`` via Core Calendar."""
    if fixing_end < fixing_start:
        raise ValueError("fixing_end cannot precede fixing_start")
    cal_id = getattr(fixing_calendar, "calendar_id", "FIXING_CAL")
    from datetime import timedelta

    fixing_dates = business_date_range(DateRange(fixing_start, fixing_end + timedelta(days=1)), calendar=fixing_calendar)
    events: list[LifecycleEvent] = []
    for idx, dt in enumerate(fixing_dates):
        if idx == 0:
            ev_type = LifecycleEventType.FIRST_FIXING
        elif idx == len(fixing_dates) - 1:
            ev_type = LifecycleEventType.LAST_FIXING
        else:
            ev_type = LifecycleEventType.FIXING
        events.append(
            create_scheduled_event(
                instrument_id=instrument_id,
                event_type=ev_type,
                scheduled_at=dt,
                effective_at=dt,
                calendar_id=cal_id,
                rule_id="FIXING.SCHEDULE",
                sequence_number=idx,
            ).to_lifecycle_event()
        )
    sched = LifecycleSchedule(
        schedule_id=schedule_id,
        lifecycle_id=LifecycleId(lifecycle_id),
        instrument_id=InstrumentId(instrument_id),
        events=order_events(events),
        calendar_versions=_calendar_versions({cal_id: fixing_calendar}),
        completeness=(
            LifecycleCompleteness.PARTIAL
            if (start_date is not None or end_date is not None)
            else LifecycleCompleteness.COMPLETE
        ),
    )
    return filter_schedule_by_range(sched, start_date=start_date, end_date=end_date)


def generate_settlement_schedule(
    *,
    schedule_id: str,
    lifecycle_id: LifecycleId | str,
    instrument_id: InstrumentId | str,
    anchor_date: date,
    anchor_type: ScheduleAnchorType = ScheduleAnchorType.DELIVERY_END,
    settlement_calendar: CalendarDefinition | BusinessDayCalendar,
    invoice_offset_business_days: int | None = 2,
    payment_offset_business_days: int = 5,
    include_final_settlement: bool = True,
    start_date: date | None = None,
    end_date: date | None = None,
) -> LifecycleSchedule:
    """Generate final settlement, invoice, and payment-due schedule events via Core Calendar."""
    cal_id = getattr(settlement_calendar, "calendar_id", "SETTLEMENT_CAL")
    anchor_kwargs = {anchor_type.value: anchor_date}
    anchors = AnchorValues(**anchor_kwargs)
    rules: list[EventAnchorRule] = []
    if include_final_settlement:
        rules.append(
            EventAnchorRule(
                rule_id="SET.FINAL_SETTLEMENT",
                event_type=LifecycleEventType.FINAL_SETTLEMENT,
                anchor=anchor_type,
                offset=0,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
    if invoice_offset_business_days is not None:
        rules.append(
            EventAnchorRule(
                rule_id="SET.FINAL_INVOICE",
                event_type=LifecycleEventType.FINAL_INVOICE,
                anchor=anchor_type,
                offset=invoice_offset_business_days,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
        rules.append(
            EventAnchorRule(
                rule_id="SET.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=ScheduleAnchorType.INVOICE_DATE,
                offset=payment_offset_business_days,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
    else:
        rules.append(
            EventAnchorRule(
                rule_id="SET.PAYMENT_DUE",
                event_type=LifecycleEventType.PAYMENT_DUE,
                anchor=anchor_type,
                offset=payment_offset_business_days,
                offset_unit=OffsetUnit.BUSINESS_DAYS,
                calendar_id=cal_id,
            )
        )
    return generate_event_schedule(
        rules,
        schedule_id=schedule_id,
        lifecycle_id=lifecycle_id,
        instrument_id=instrument_id,
        anchor_values=anchors,
        calendars={cal_id: settlement_calendar},
        start_date=start_date,
        end_date=end_date,
    )
