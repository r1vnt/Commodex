"""Initiation: execution and the effective date, plus the scheduled pricing and maturity dates.

``initiation_events`` turns a forward definition into its opening events. The
dates come from the contract; nothing is inferred.
"""

from __future__ import annotations

from datetime import datetime

from ...lifecycle.enums import LifecycleEventStatus
from ..exceptions import ForwardValidationError
from .definitions import ForwardEventType, forward_event

__all__ = ["initiation_events", "scheduled_events"]


def initiation_events(instrument, *, trade_id: str, executed_at: datetime, recorded_at: datetime | None = None):
    """Execution (recorded as contract formation) and, when it differs, the effective date."""
    if not isinstance(executed_at, datetime) or executed_at.tzinfo is None:
        raise ForwardValidationError("executed_at must be a timezone-aware datetime")
    if executed_at.date() != instrument.trade_date:
        raise ForwardValidationError("Execution must fall on the trade date")
    key = str(instrument.instrument_id)
    events = [forward_event(ForwardEventType.EXECUTION, event_id=f"{key}:execution", instrument_id=key,
                            occurred_at=executed_at, recorded_at=recorded_at or executed_at,
                            payload={"trade_id": trade_id, "version": str(instrument.version)})]
    effective = instrument.effective_date
    if effective is not None and effective != instrument.trade_date:
        events.append(forward_event(ForwardEventType.EFFECTIVE_DATE, event_id=f"{key}:effective", instrument_id=key,
                                    status=LifecycleEventStatus.SCHEDULED, scheduled_at=effective,
                                    payload={"trade_id": trade_id}))
    return tuple(events)


def scheduled_events(instrument):
    """Fixing commencement and completion, price determination and maturity, as scheduled events."""
    key = str(instrument.instrument_id)
    periods = instrument.periods
    events = []
    fixings = sorted(periods.fixing_dates)
    pricing = periods.pricing
    start = fixings[0] if fixings else getattr(pricing, "start_date", None)
    end = fixings[-1] if fixings else getattr(pricing, "end_date", None)
    for kind, day, suffix in ((ForwardEventType.FIXING_COMMENCEMENT, start, "fixing-start"),
                              (ForwardEventType.FIXING_COMPLETION, end, "fixing-end"),
                              (ForwardEventType.PRICE_DETERMINATION, periods.final_price_determination, "pricing"),
                              (ForwardEventType.MATURITY, instrument.maturity_date, "maturity")):
        if day is not None:
            events.append(forward_event(kind, event_id=f"{key}:{suffix}", instrument_id=key,
                                        status=LifecycleEventStatus.SCHEDULED, scheduled_at=day))
    return tuple(events)
