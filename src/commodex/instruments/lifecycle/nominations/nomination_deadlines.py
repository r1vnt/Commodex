"""Nomination and renomination cutoff deadline resolution (Section 11.1).

Delegates business-day shifting to Core Calendar when a calendar is supplied,
and preserves date-only vs. timestamp precision without fabricating midnight.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ....core.calendar.business_days import BusinessDayCalendar, offset_business_days
from ....core.calendar.types import CalendarDefinition, UTCTimestamp
from ....core.conventions.delivery import DeliveryNominationConvention
from ...specifications.identifiers import InstrumentId
from ..enums import CutoffType, LifecycleEventStatus, LifecycleEventType, LifecycleTriggerType
from ..types import LifecycleDeadline, LifecycleEvent, TemporalPoint, _temporal_point, _validate_timezone
from .nomination_windows import NominationWindowSpec, _window_deadline

__all__ = (
    "resolve_nomination_deadline",
    "resolve_renomination_deadline",
    "is_nomination_deadline_passed",
    "schedule_nomination_deadline_event",
)


def _combine_local_cutoff(target_date: date, cutoff_time: time, timezone: str) -> UTCTimestamp:
    tz = _validate_timezone(timezone)
    assert tz is not None
    local_dt = datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        cutoff_time.hour,
        cutoff_time.minute,
        cutoff_time.second,
        cutoff_time.microsecond,
        tzinfo=ZoneInfo(tz),
    )
    return UTCTimestamp(local_dt)


def resolve_nomination_deadline(
    spec_or_convention: NominationWindowSpec | DeliveryNominationConvention,
    *,
    delivery_start_date: date | None = None,
    calendar: CalendarDefinition | BusinessDayCalendar | None = None,
    deadline_id: str | None = None,
    grace_period: timedelta | None = None,
) -> LifecycleDeadline:
    """Resolve the nomination cutoff :class:`LifecycleDeadline` from a window spec or Core convention.

    When given a :class:`DeliveryNominationConvention`, ``delivery_start_date``
    is shifted backward by ``notice_days`` using ``calendar`` (business days)
    or calendar days if no calendar is provided.
    """
    if isinstance(spec_or_convention, NominationWindowSpec):
        return _window_deadline(spec_or_convention)

    if not isinstance(spec_or_convention, DeliveryNominationConvention):
        raise TypeError(
            "spec_or_convention must be a NominationWindowSpec or DeliveryNominationConvention"
        )
    if delivery_start_date is None or type(delivery_start_date) is not date:
        raise TypeError(
            "delivery_start_date must be an exact date when resolving from DeliveryNominationConvention"
        )

    conv = spec_or_convention
    if conv.notice_days == 0:
        cutoff_day = delivery_start_date
    elif calendar is not None:
        cutoff_day = offset_business_days(delivery_start_date, -conv.notice_days, calendar)
    else:
        cutoff_day = delivery_start_date - timedelta(days=conv.notice_days)

    if conv.cutoff_time is not None:
        if conv.timezone is None:
            raise ValueError("DeliveryNominationConvention.cutoff_time requires an explicit timezone")
        deadline_pt: TemporalPoint = _combine_local_cutoff(
            cutoff_day, conv.cutoff_time, conv.timezone
        )
        cutoff_type = CutoffType.FIXED_LOCAL_TIME
    else:
        deadline_pt = cutoff_day
        cutoff_type = CutoffType.DATE_ONLY

    return LifecycleDeadline(
        deadline_id=deadline_id or f"DL:NOM:{cutoff_day.isoformat()}",
        deadline_at=deadline_pt,
        cutoff_type=cutoff_type,
        timezone=conv.timezone,
        calendar_id=conv.calendar_id,
        grace_period=grace_period,
        description=conv.description or "Contractual initial nomination deadline",
    )


def resolve_renomination_deadline(
    convention: DeliveryNominationConvention,
    *,
    delivery_start_at: datetime | UTCTimestamp,
    deadline_id: str | None = None,
    grace_period: timedelta | None = None,
) -> LifecycleDeadline:
    """Resolve the intraday/lead-time renomination cutoff from a Core nomination convention."""
    if not isinstance(convention, DeliveryNominationConvention):
        raise TypeError("convention must be a DeliveryNominationConvention")
    if not convention.allow_renomination:
        raise ValueError("Renomination is not permitted by the supplied DeliveryNominationConvention")
    if convention.renomination_notice_hours is None:
        raise ValueError(
            "DeliveryNominationConvention.renomination_notice_hours is required to resolve renomination deadline"
        )
    start_ts = _temporal_point(delivery_start_at, "delivery_start_at")
    if not isinstance(start_ts, UTCTimestamp):
        raise TypeError("delivery_start_at must be a timezone-aware datetime or UTCTimestamp")

    cutoff_ts = UTCTimestamp(start_ts.value - timedelta(hours=convention.renomination_notice_hours))
    return LifecycleDeadline(
        deadline_id=deadline_id or f"DL:RENOM:{cutoff_ts.isoformat()}",
        deadline_at=cutoff_ts,
        cutoff_type=CutoffType.RELATIVE_TIMESTAMP,
        timezone=convention.timezone,
        calendar_id=convention.calendar_id,
        grace_period=grace_period,
        description=convention.description or "Contractual renomination lead-time cutoff",
    )


def is_nomination_deadline_passed(
    deadline: LifecycleDeadline,
    reference_time: date | datetime | UTCTimestamp,
) -> bool:
    """Return True if ``reference_time`` is strictly past ``deadline`` (including any grace period)."""
    if not isinstance(deadline, LifecycleDeadline):
        raise TypeError("deadline must be a LifecycleDeadline")
    ref = _temporal_point(reference_time, "reference_time")
    assert ref is not None
    if type(ref) is type(deadline.deadline_at):
        return deadline.is_past(ref)
    ref_day = ref if type(ref) is date else ref.value.date()
    dl_day = (
        deadline.deadline_at
        if type(deadline.deadline_at) is date
        else deadline.deadline_at.value.date()
    )
    return ref_day > dl_day


def schedule_nomination_deadline_event(
    instrument_id: InstrumentId | str,
    deadline: LifecycleDeadline,
    *,
    event_id: str | None = None,
) -> LifecycleEvent:
    """Create a scheduled ``NOMINATION_DEADLINE`` lifecycle event for ``deadline``."""
    if not isinstance(deadline, LifecycleDeadline):
        raise TypeError("deadline must be a LifecycleDeadline")
    inst = InstrumentId(instrument_id)
    return LifecycleEvent(
        event_id=event_id or f"EVT:NOM_DL:{deadline.deadline_id}",
        instrument_id=inst,
        event_type=LifecycleEventType.NOMINATION_DEADLINE,
        status=LifecycleEventStatus.SCHEDULED,
        scheduled_at=deadline.deadline_at,
        calendar_id=deadline.calendar_id,
        payload={
            "trigger_type": (
                LifecycleTriggerType.DATE_BASED
                if type(deadline.deadline_at) is date
                else LifecycleTriggerType.TIME_BASED
            ).value,
            "deadline_id": deadline.deadline_id,
            "cutoff_type": deadline.cutoff_type.value,
            "timezone": deadline.timezone,
        },
    )
