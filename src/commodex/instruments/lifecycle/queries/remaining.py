"""Remaining lifecycle exposure queries delegating to Core Calendar, Units, and Conventions (Section 23.3)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ....core.calendar.types import DeliveryPeriod, TimeInterval, UTCTimestamp
from ....core.conventions.day_count import (
    count_delivery_days,
    count_delivery_hours,
)
from ..delivery.base import compute_delivery_progress
from ..delivery.types import DeliveryObligationState, convert_delivery_quantity
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..exercise.exercise_windows import ExerciseWindowSpec
from ..fixing.scheduled_fixing import get_remaining_fixings as _fixing_remaining
from ..fixing.types import FixingState, ScheduledFixingSlot
from ..notices.notice_submission import get_pending_notices
from ..notices.types import NoticeBook, NoticeRecord, NoticeType
from ..types import LifecycleEvent, LifecycleWindow, TemporalPoint, _temporal_point
from .events import (
    LifecycleEventSource,
    _compare_points,
    event_reference_point,
    extract_events,
)

__all__ = (
    "get_remaining_delivery_days",
    "get_remaining_delivery_hours",
    "get_remaining_gas_days",
    "get_remaining_fixings",
    "get_remaining_payments",
    "get_remaining_quantity",
    "get_remaining_exercise_windows",
    "get_outstanding_notices",
)

_PAYMENT_EVENT_TYPES: frozenset[str] = frozenset(
    {
        LifecycleEventType.PAYMENT_DUE.value,
        LifecycleEventType.PREMIUM_PAYMENT.value,
        LifecycleEventType.TRUE_UP.value,
        LifecycleEventType.PROVISIONAL_INVOICE.value,
        LifecycleEventType.FINAL_INVOICE.value,
    }
)
_FIXING_EVENT_TYPES: frozenset[str] = frozenset(
    {
        LifecycleEventType.FIRST_FIXING.value,
        LifecycleEventType.FIXING.value,
        LifecycleEventType.LAST_FIXING.value,
    }
)
_DONE_STATUSES: frozenset[str] = frozenset(
    {
        LifecycleEventStatus.OCCURRED.value,
        LifecycleEventStatus.COMPLETED.value,
        LifecycleEventStatus.CANCELLED.value,
        LifecycleEventStatus.SUPERSEDED.value,
        LifecycleEventStatus.NOT_APPLICABLE.value,
    }
)


def _remaining_window(
    period: DeliveryPeriod,
    as_of: date | datetime | UTCTimestamp,
) -> TimeInterval | None:
    full = period.to_utc_time_interval()
    if type(as_of) is date:
        tz = ZoneInfo(period.timezone)
        ref_utc = UTCTimestamp(datetime(as_of.year, as_of.month, as_of.day, 0, 0, tzinfo=tz))
    else:
        ref_utc = as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of)

    if ref_utc >= full.end:
        return None
    start = max(full.start, ref_utc)
    return TimeInterval(start=start, end=full.end)


def get_remaining_delivery_days(
    period: DeliveryPeriod,
    *,
    as_of: date | datetime | UTCTimestamp,
    interruptions: Iterable[TimeInterval] = (),
) -> int:
    """Count remaining physical delivery days from ``as_of`` via Core ``count_delivery_days``."""
    if not isinstance(period, DeliveryPeriod):
        raise TypeError("period must be a Core Calendar DeliveryPeriod")
    win = _remaining_window(period, as_of)
    if win is None:
        return 0
    return count_delivery_days(period, window=win, interruptions=tuple(interruptions))


def get_remaining_delivery_hours(
    period: DeliveryPeriod,
    *,
    as_of: date | datetime | UTCTimestamp,
    interruptions: Iterable[TimeInterval] = (),
) -> Decimal:
    """Count DST-aware remaining electricity/continuous delivery hours via Core ``count_delivery_hours``."""
    if not isinstance(period, DeliveryPeriod):
        raise TypeError("period must be a Core Calendar DeliveryPeriod")
    win = _remaining_window(period, as_of)
    if win is None:
        return Decimal("0")
    return count_delivery_hours(period, window=win, interruptions=tuple(interruptions))


def get_remaining_gas_days(
    period: DeliveryPeriod,
    *,
    as_of: date | datetime | UTCTimestamp,
    interruptions: Iterable[TimeInterval] = (),
) -> int:
    """Count remaining natural-gas delivery days from ``as_of`` via Core ``count_delivery_days``."""
    return get_remaining_delivery_days(period, as_of=as_of, interruptions=interruptions)


def get_remaining_fixings(
    source: FixingState | LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
    require_replacement_for_rejected: bool | None = None,
) -> tuple[ScheduledFixingSlot, ...] | tuple[LifecycleEvent, ...]:
    """Return remaining benchmark fixings from a :class:`FixingState` or lifecycle schedule."""
    if isinstance(source, FixingState):
        return _fixing_remaining(
            source, require_replacement_for_rejected=require_replacement_for_rejected
        )
    ref = _temporal_point(as_of, "as_of")
    out: list[LifecycleEvent] = []
    for ev in extract_events(source):
        if str(ev.event_type) not in _FIXING_EVENT_TYPES:
            continue
        if str(ev.status) in _DONE_STATUSES:
            continue
        if ref is not None:
            pt = event_reference_point(ev, prefer_occurred=False)
            if pt is not None and _compare_points(pt, ref) < 0:
                continue
        out.append(ev)
    return tuple(out)


def get_remaining_payments(
    source: LifecycleEventSource,
    *,
    as_of: date | datetime | UTCTimestamp | None = None,
) -> tuple[LifecycleEvent, ...]:
    """Return remaining uncompleted payment/invoice lifecycle events."""
    ref = _temporal_point(as_of, "as_of")
    out: list[LifecycleEvent] = []
    for ev in extract_events(source):
        if str(ev.event_type) not in _PAYMENT_EVENT_TYPES:
            continue
        if str(ev.status) in _DONE_STATUSES:
            continue
        if ref is not None:
            pt = event_reference_point(ev, prefer_occurred=False)
            if pt is not None and _compare_points(pt, ref) < 0:
                continue
        out.append(ev)
    return tuple(out)


def get_remaining_quantity(
    delivery_state: DeliveryObligationState,
    *,
    target_unit: str | None = None,
) -> Decimal:
    """Return outstanding physical delivery quantity (optionally converted via Core Units)."""
    if not isinstance(delivery_state, DeliveryObligationState):
        raise TypeError("delivery_state must be a DeliveryObligationState")
    outstanding = compute_delivery_progress(delivery_state).outstanding_quantity
    if target_unit is not None and target_unit != delivery_state.quantity_unit:
        return convert_delivery_quantity(outstanding, delivery_state.quantity_unit, target_unit)
    return outstanding


def get_remaining_exercise_windows(
    windows: Iterable[ExerciseWindowSpec | LifecycleWindow],
    *,
    as_of: date | datetime | UTCTimestamp,
) -> tuple[ExerciseWindowSpec | LifecycleWindow, ...]:
    """Return option exercise windows that remain open or upcoming as of ``as_of``."""
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None
    out: list[ExerciseWindowSpec | LifecycleWindow] = []
    for win in windows:
        if isinstance(win, ExerciseWindowSpec):
            end_pt: TemporalPoint = win.end_at
        elif isinstance(win, LifecycleWindow):
            end_pt = win.end
        else:
            raise TypeError(f"Expected ExerciseWindowSpec or LifecycleWindow, got {type(win).__name__}")
        if _compare_points(end_pt, ref) >= 0:
            out.append(win)
    return tuple(out)


def get_outstanding_notices(
    notices: NoticeBook | Iterable[NoticeRecord],
    *,
    notice_type: NoticeType | str | None = None,
) -> tuple[NoticeRecord, ...]:
    """Return pending/outstanding delivery or exercise notices via ``lifecycle.notices``."""
    if isinstance(notices, NoticeBook):
        return get_pending_notices(notices, notice_type=notice_type)
    items = tuple(notices)
    if not items:
        return ()
    by_inst: dict[str, list[NoticeRecord]] = {}
    for rec in items:
        by_inst.setdefault(str(rec.instrument_id), []).append(rec)
    out: list[NoticeRecord] = []
    for inst_id, recs in by_inst.items():
        book = NoticeBook(instrument_id=inst_id, history=tuple(recs))
        out.extend(get_pending_notices(book, notice_type=notice_type))
    return tuple(out)
