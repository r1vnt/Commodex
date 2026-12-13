"""Consolidated lifecycle eligibility queries across trading, notices, nominations, delivery, fixing, and exercise."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId
from ..delivery.delivery_windows import DeliveryWindowSpec, is_within_delivery_window
from ..exercise.eligibility import is_exercise_eligible
from ..exercise.types import ExerciseState
from ..fixing.pricing_windows import PricingWindowSpec, is_within_pricing_window
from ..nominations.nomination_windows import NominationWindowSpec, is_nomination_window_open
from ..notices.notice_windows import NoticeWindowSpec, is_notice_window_open
from ..trading.trading_status import (
    TradingLifecycleRecord,
    evaluate_trading_permissions,
)
from ..types import TemporalPoint, _temporal_point

__all__ = (
    "InstrumentEligibilitySnapshot",
    "query_instrument_eligibility",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentEligibilitySnapshot:
    """Point-in-time operational eligibility across all lifecycle domains."""

    instrument_id: InstrumentId
    as_of: TemporalPoint
    can_trade: bool | None = None
    can_open_position: bool | None = None
    can_close_position: bool | None = None
    can_submit_notice: bool | None = None
    can_nominate: bool | None = None
    can_exercise: bool | None = None
    within_delivery_window: bool | None = None
    within_pricing_window: bool | None = None


def query_instrument_eligibility(
    *,
    instrument_id: InstrumentId | str,
    as_of: date | datetime | UTCTimestamp,
    trading_record: TradingLifecycleRecord | None = None,
    notice_window: NoticeWindowSpec | None = None,
    nomination_window: NominationWindowSpec | None = None,
    exercise_state: ExerciseState | None = None,
    delivery_window: DeliveryWindowSpec | None = None,
    pricing_window: PricingWindowSpec | None = None,
) -> InstrumentEligibilitySnapshot:
    """Query operational eligibility across whichever lifecycle components are supplied."""
    inst = InstrumentId(instrument_id)
    ref = _temporal_point(as_of, "as_of")
    assert ref is not None

    t_trade: bool | None = None
    t_open: bool | None = None
    t_close: bool | None = None
    if trading_record is not None:
        perms = evaluate_trading_permissions(trading_record, as_of=ref)
        t_trade = perms.can_trade
        t_open = perms.can_open
        t_close = perms.can_close

    c_notice = is_notice_window_open(notice_window, ref) if notice_window is not None else None
    c_nom = (
        is_nomination_window_open(nomination_window, ref)
        if nomination_window is not None
        else None
    )
    c_ex = (
        is_exercise_eligible(exercise_state, exercise_at=ref)
        if exercise_state is not None
        else None
    )
    c_del = (
        is_within_delivery_window(delivery_window, ref)
        if delivery_window is not None
        else None
    )
    c_px = (
        is_within_pricing_window(pricing_window, ref)
        if pricing_window is not None
        else None
    )

    return InstrumentEligibilitySnapshot(
        instrument_id=inst,
        as_of=ref,
        can_trade=t_trade,
        can_open_position=t_open,
        can_close_position=t_close,
        can_submit_notice=c_notice,
        can_nominate=c_nom,
        can_exercise=c_ex,
        within_delivery_window=c_del,
        within_pricing_window=c_px,
    )
