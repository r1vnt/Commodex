"""Electricity delivery intervals.

Grid delivery uses the same requirement-versus-outcome ledger as pipelines,
with the grid delivery mechanism and settlement-period views. Requirements
come from the quantities package: a constant MW rate over a power delivery
schedule, or a shaped delivery (peak, off-peak, hourly shapes...). Hourly
and sub-hourly settlement periods are simply the schedule's resolution.
"""

from __future__ import annotations

from datetime import date, datetime

from ....core.conventions.delivery import (
    PhysicalDeliveryMechanism,
    SubstitutionConvention,
)
from ...lifecycle.nominations import QuantityStage
from ..quantities.fixed import FlowRate, QuantityAmount
from .pipeline import FlowDeliveryLedger, IntervalPosition, requirements_from

__all__ = ["by_delivery_day", "grid_ledger", "settlement_period_positions"]


def grid_ledger(obligation_id: str, source, *, location: str, rate: FlowRate | None = None,
                substitution: SubstitutionConvention | None = None) -> FlowDeliveryLedger:
    """A grid delivery ledger from a shaped delivery or a power delivery schedule plus a MW rate."""
    return FlowDeliveryLedger(obligation_id, requirements_from(source, location=location, rate=rate),
                              PhysicalDeliveryMechanism.GRID_DELIVERY, substitution)


def settlement_period_positions(ledger: FlowDeliveryLedger, *,
                                as_of: datetime | None = None) -> dict[datetime, IntervalPosition]:
    """Interval positions keyed by settlement-period start (UTC)."""
    return {p.requirement.interval.start.value: p for p in ledger.positions(as_of=as_of)}


def by_delivery_day(ledger: FlowDeliveryLedger, stage: QuantityStage | None = None, *,
                    as_of: datetime | None = None) -> dict[date, QuantityAmount]:
    """Daily totals of the requirement (``stage=None``) or of one reported stage."""
    days: dict[date, QuantityAmount] = {}
    for position in ledger.positions(as_of=as_of):
        amount = position.requirement.quantity if stage is None else position.stage(stage)
        if amount is None:
            continue
        day = position.requirement.interval.start.value.date()
        days[day] = days.get(day, QuantityAmount.zero(ledger.unit)) + amount
    return days
