"""Multiple contractual deliveries, and revisions to the delivery schedule.

A :class:`DeliveryScheduleHistory` keeps every revision. Revisions take
effect at a stated time, so the schedule in force at any past date can be
reproduced. A revision may not change the total contracted quantity unless
it says so explicitly; quantity changes otherwise go through the quantities
amendment ledger.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ...lifecycle.delivery import (
    DeliverySchedulePlan,
    ScheduledTranche,
    create_delivery_schedule_plan,
)
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.scheduled import QuantitySchedule
from .physical import ForwardDeliveryObligation
from .windows import DeliveryWindow, WindowKind

__all__ = [
    "DeliveryScheduleHistory",
    "DeliveryScheduleRevision",
    "obligations_from_schedule",
]


@dataclass(frozen=True, slots=True)
class DeliveryScheduleRevision:
    revision: int
    obligations: tuple[ForwardDeliveryObligation, ...]
    effective_at: datetime
    reason: str = "original schedule"

    def __post_init__(self):
        obligations = tuple(self.obligations)
        if not obligations or not all(isinstance(o, ForwardDeliveryObligation) for o in obligations):
            raise ForwardValidationError("A schedule needs ForwardDeliveryObligation records")
        if len({o.obligation_id for o in obligations}) != len(obligations):
            raise ForwardValidationError("Obligation ids in a schedule must be unique")
        if len({o.quantity.unit for o in obligations}) != 1:
            raise ForwardValidationError("Scheduled deliveries must share one unit")
        if not isinstance(self.effective_at, datetime) or self.effective_at.tzinfo is None:
            raise ForwardValidationError("effective_at must be a timezone-aware datetime")
        object.__setattr__(self, "obligations", tuple(sorted(obligations, key=lambda o: o.window.start)))

    @property
    def total(self) -> QuantityAmount:
        total = QuantityAmount.zero(self.obligations[0].quantity.unit)
        for obligation in self.obligations:
            total = total + obligation.quantity
        return total

    def obligation(self, obligation_id: str) -> ForwardDeliveryObligation:
        for obligation in self.obligations:
            if obligation.obligation_id == obligation_id:
                return obligation
        raise ForwardValidationError(f"No obligation {obligation_id!r} in revision {self.revision}")

    def to_lifecycle_plan(self, *, plan_id: str) -> DeliverySchedulePlan:
        """The shared lifecycle schedule plan, one tranche per delivery."""
        tranches = tuple(ScheduledTranche(tranche_id=o.obligation_id, scheduled_at=o.window.start,
                                          quantity=o.quantity.magnitude, quantity_unit=o.quantity.unit,
                                          delivery_location=o.location) for o in self.obligations)
        return create_delivery_schedule_plan(plan_id=plan_id, instrument_id=self.obligations[0].instrument_id,
                                             quantity_unit=self.obligations[0].quantity.unit, tranches=tranches)


@dataclass(frozen=True, slots=True)
class DeliveryScheduleHistory:
    schedule_id: str
    revisions: tuple[DeliveryScheduleRevision, ...]

    def __post_init__(self):
        object.__setattr__(self, "schedule_id", _text(self.schedule_id, "schedule_id"))
        revisions = tuple(self.revisions)
        if not revisions:
            raise ForwardValidationError("A schedule history needs its original revision")
        object.__setattr__(self, "revisions", revisions)

    @classmethod
    def original(cls, schedule_id: str, obligations, *, effective_at: datetime) -> DeliveryScheduleHistory:
        return cls(schedule_id, (DeliveryScheduleRevision(0, tuple(obligations), effective_at),))

    @property
    def current(self) -> DeliveryScheduleRevision:
        return self.revisions[-1]

    def as_of(self, at: datetime) -> DeliveryScheduleRevision:
        """The revision in force at ``at``."""
        in_force = [r for r in self.revisions if r.effective_at <= at]
        if not in_force:
            raise ForwardValidationError("No schedule was in force at that time")
        return in_force[-1]

    def revise(self, obligations, *, effective_at: datetime, reason: str,
               quantity_change: bool = False) -> DeliveryScheduleHistory:
        revision = DeliveryScheduleRevision(self.current.revision + 1, tuple(obligations), effective_at,
                                            _text(reason, "reason"))
        if effective_at < self.current.effective_at:
            raise ForwardValidationError("A revision cannot take effect before the revision it replaces")
        if not quantity_change and revision.total != self.current.total:
            raise ForwardValidationError(
                "The revision changes the total contracted quantity; pass quantity_change=True to allow it")
        return replace(self, revisions=(*self.revisions, revision))

    def changes(self, revision: int) -> dict[str, str]:
        """How ``revision`` differs from the one before: obligation id -> added/removed/changed."""
        if revision <= 0:
            raise ForwardValidationError("The original schedule has no previous revision")
        before = {o.obligation_id: o for o in self.revisions[revision - 1].obligations}
        after = {o.obligation_id: o for o in self.revisions[revision].obligations}
        diff = {k: "removed" for k in before.keys() - after.keys()}
        diff.update({k: "added" for k in after.keys() - before.keys()})
        diff.update({k: "changed" for k in before.keys() & after.keys() if before[k] != after[k]})
        return dict(sorted(diff.items()))


def obligations_from_schedule(schedule: QuantitySchedule, *, instrument_id: str, location: str, prefix: str = "DEL",
                              timezone_name: str = "UTC", **obligation_terms) -> tuple[ForwardDeliveryObligation, ...]:
    """One delivery obligation per quantity schedule entry (month, season...)."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(timezone_name)
    obligations = []
    for entry in schedule.entries:
        window = DeliveryWindow(f"{prefix}-{entry.label}", datetime.combine(entry.start, datetime.min.time(), zone),
                                datetime.combine(entry.end, datetime.min.time(), zone),
                                WindowKind.DELIVERY, entry.label)
        obligations.append(ForwardDeliveryObligation(f"{prefix}-{entry.label}", instrument_id, entry.amount, window,
                                                     location, **obligation_terms))
    return tuple(obligations)
