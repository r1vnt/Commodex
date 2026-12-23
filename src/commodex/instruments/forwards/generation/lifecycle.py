"""Dated forward lifecycle events derived from a resolution.

Events use the section 12 forward event definitions on the shared lifecycle
event type. An event whose date has passed is ``OCCURRED`` only when the
resolution has evidence for it (the fixings were observed, the price was
determined); otherwise it stays ``PENDING``. Payments are never marked as
made here: only external payment records can show that.
"""

from __future__ import annotations

from datetime import date

from ...lifecycle.enums import LifecycleEventStatus as S
from ..lifecycle.definitions import ForwardEventType as E
from ..lifecycle.definitions import forward_event
from ..results.delivery_result import LifecycleResult
from ..results.diagnostics import ComponentStatus
from .obligations import obligation_prefix


def _status(day: date, today: date, evidenced: bool, *, due: bool = False) -> S:
    if day > today:
        return S.SCHEDULED
    if evidenced:
        return S.OCCURRED
    return S.DUE if due else S.PENDING


def generate_lifecycle(state) -> LifecycleResult:
    contract, periods, pricing = state.contract, state.periods, state.pricing
    today = state.cutoff.date()
    prefix = obligation_prefix(contract, state.leg_id)
    instrument_id = contract.instrument.instrument_id
    planned: list[tuple[E, date, S]] = [(E.EXECUTION, periods.trade_date, S.OCCURRED if periods.trade_date <= today
                                         else S.SCHEDULED)]
    if periods.fixing_dates:
        planned.append((E.FIXING_COMMENCEMENT, periods.pricing_start,
                        _status(periods.pricing_start, today, bool(pricing.observed_fixings))))
        planned.append((E.FIXING_COMPLETION, periods.pricing_end,
                        _status(periods.pricing_end, today, not pricing.pending_fixings)))
    determination = periods.final_price_determination or (periods.pricing_end if periods.fixing_dates else None)
    if determination is not None:
        planned.append((E.PRICE_DETERMINATION, determination,
                        _status(determination, today, pricing.status is ComponentStatus.RESOLVED)))
    payment_known = state.settlement.balance is not None
    for day in periods.payment_dates:
        planned.append((E.FINAL_PAYMENT, day, S.SCHEDULED if day > today else
                        (S.DUE if payment_known else S.PENDING)))
    if periods.maturity_date is not None:
        planned.append((E.MATURITY, periods.maturity_date,
                        S.OCCURRED if periods.maturity_date <= today else S.SCHEDULED))
    events = tuple(
        forward_event(kind, event_id=f"{prefix}:{kind.value}:{day.isoformat()}", instrument_id=instrument_id,
                      status=status, scheduled_at=day)
        for kind, day, status in sorted(planned, key=lambda item: item[1])
    )
    status = ComponentStatus.RESOLVED if periods.payment_dates else ComponentStatus.PARTIAL
    if state.determination is not None and state.determination.active is False:
        status = ComponentStatus.INACTIVE
    return LifecycleResult(status=status, events=events)


__all__ = ["generate_lifecycle"]
