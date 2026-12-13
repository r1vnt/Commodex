"""Allocate by Core convention against externally resolved milestone dates."""

from dataclasses import replace

from ....core.conventions.payment.instalments import (
    InstalmentMilestone, InstalmentScheduleConvention, allocate_instalment_amounts,
)
from .types import PaymentKind, PaymentSchedule


def schedule_instalments(state, obligation, convention, *, due_dates, **rounding):
    """Split an unscheduled obligation atomically, preserving Core rounding residuals."""
    if any(obligation.obligation_id in (item.obligation_id, item.parent_obligation_id)
           for item in state.schedules):
        raise ValueError("Cannot also schedule the original obligation")
    allocations = allocate_instalment_amounts(obligation.amount, convention, **rounding)
    if sum(amount for _, amount in allocations) != obligation.amount:
        raise ValueError("Instalments must cover the full obligation at the selected precision")
    if set(due_dates) != {key for key, _ in allocations}:
        raise ValueError("Supply exactly one due date for each instalment")
    schedules = tuple(PaymentSchedule(
        replace(obligation, obligation_id=f"{obligation.obligation_id}:{key}",
                due_date=due_dates[key], amount=amount),
        kind=PaymentKind.INSTALMENT, parent_obligation_id=obligation.obligation_id,
    ) for key, amount in allocations)
    return replace(state, schedules=state.schedules + schedules)
