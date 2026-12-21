"""Unit tests for commodex.instruments.lifecycle.enums."""

from __future__ import annotations

from datetime import date

from commodex.core.calendar.lifecycle.enums import ContractEventType
from commodex.instruments.lifecycle.enums import (
    CALENDAR_EVENT_TYPE_MAP,
    EVENT_TYPE_CATEGORY,
    LifecycleEventCategory,
    LifecycleEventStatus,
    LifecycleEventType,
    LifecycleTriggerType,
    events_in_category,
    from_calendar_event_type,
    to_calendar_event_type,
)
from commodex.instruments.lifecycle.types import LifecycleEvent, LifecycleTrigger


def test_all_event_types_categories_statuses_and_triggers() -> None:
    # Each lifecycle event belongs to one category.
    assert len(LifecycleEventCategory) == 20
    assert len(LifecycleEventType) == 77
    assert set(EVENT_TYPE_CATEGORY.keys()) == set(LifecycleEventType)
    assert set(EVENT_TYPE_CATEGORY.values()) == set(LifecycleEventCategory)

    # Verify CME / ICE distinct lifecycle milestones are independent enum members
    assert LifecycleEventType.FIRST_TRADE.category is LifecycleEventCategory.LISTING
    assert LifecycleEventType.LAST_TRADE.category is LifecycleEventCategory.TRADING
    assert LifecycleEventType.FIRST_POSITION.category is LifecycleEventCategory.POSITION_MANAGEMENT
    assert LifecycleEventType.LAST_HOLDING.category is LifecycleEventCategory.POSITION_MANAGEMENT
    assert LifecycleEventType.FIRST_NOTICE.category is LifecycleEventCategory.NOTICES
    assert LifecycleEventType.EXPIRY.category is LifecycleEventCategory.EXPIRY
    assert LifecycleEventType.FIRST_DELIVERY.category is LifecycleEventCategory.DELIVERY
    assert LifecycleEventType.FINAL_SETTLEMENT.category is LifecycleEventCategory.SETTLEMENT
    assert LifecycleEventType.TRUE_UP.category is LifecycleEventCategory.RECONCILIATION
    assert LifecycleEventType.ARCHIVAL.category is LifecycleEventCategory.COMPLETION

    assert len(events_in_category(LifecycleEventCategory.POSITION_MANAGEMENT)) == 4
    assert len(events_in_category(LifecycleEventCategory.DELIVERY)) == 5
    settlement = events_in_category(LifecycleEventCategory.SETTLEMENT)
    assert len(settlement) == 10
    assert {
        LifecycleEventType.REGISTRY_TRANSFER_INSTRUCTED,
        LifecycleEventType.REGISTRY_TRANSFER_PENDING,
        LifecycleEventType.REGISTRY_TRANSFER_CONFIRMED,
        LifecycleEventType.CERTIFICATE_RETIREMENT,
        LifecycleEventType.CERTIFICATE_CANCELLATION,
        LifecycleEventType.CERTIFICATE_SURRENDER,
    }.issubset(settlement)

    # All 14 lifecycle event statuses and terminal/active classification
    assert len(LifecycleEventStatus) == 14
    assert LifecycleEventStatus.SCHEDULED.is_active is True
    assert LifecycleEventStatus.SCHEDULED.is_terminal is False
    assert LifecycleEventStatus.COMPLETED.is_terminal is True
    assert LifecycleEventStatus.SUPERSEDED.is_terminal is True
    assert LifecycleEventStatus.DISPUTED.is_active is True

    # All 10 trigger types
    assert len(LifecycleTriggerType) == 10
    assert {t.name for t in LifecycleTriggerType} == {
        "DATE_BASED",
        "TIME_BASED",
        "RELATIVE",
        "CONDITIONAL",
        "EXTERNAL",
        "MANUAL",
        "RECURRING",
        "THRESHOLD",
        "OBSERVATION_BASED",
        "COMPOSITE",
    }


def test_calendar_bridge_and_types_coercion() -> None:
    assert to_calendar_event_type(LifecycleEventType.LAST_TRADE) is ContractEventType.LTD
    assert to_calendar_event_type(LifecycleEventType.FIRST_NOTICE) is ContractEventType.FND
    assert to_calendar_event_type(LifecycleEventType.FINAL_SETTLEMENT) is ContractEventType.FSD
    assert from_calendar_event_type(ContractEventType.EXP) is LifecycleEventType.EXPIRY
    assert from_calendar_event_type(ContractEventType.FDD) is LifecycleEventType.FIRST_DELIVERY
    assert to_calendar_event_type(LifecycleEventType.ARCHIVAL) is None
    assert len(CALENDAR_EVENT_TYPE_MAP) >= 35

    # LifecycleEvent and LifecycleTrigger coerce strings into LifecycleEventType / Status / TriggerType
    ev = LifecycleEvent(
        event_id="EVT.FND.1",
        instrument_id="COMMODEX:CL:2027M06",
        event_type="first_notice",
        status="scheduled",
        scheduled_at=date(2027, 5, 22),
    )
    assert ev.event_type is LifecycleEventType.FIRST_NOTICE
    assert ev.status is LifecycleEventStatus.SCHEDULED

    trig = LifecycleTrigger(
        trigger_id="TRG.1",
        trigger_kind="observation_based",
        event_type="fixing",
    )
    assert trig.trigger_kind is LifecycleTriggerType.OBSERVATION_BASED
    assert trig.event_type is LifecycleEventType.FIXING
