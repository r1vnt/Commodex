"""Resolved delivery requirements and lifecycle schedule of one forward (or one leg)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...lifecycle.types import LifecycleEvent
from ..references import GradeReference, LocationReference
from .diagnostics import ComponentStatus, Requirement


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryAllocation:
    """Unsigned contractual quantity falling in one delivery month."""

    month: str
    start: date
    end: date
    quantity: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardDeliveryResult:
    """The forward's original delivery requirement, with provider-reported outcomes alongside.

    ``signed_quantity`` is positive when the selected side receives the
    commodity. Cash-settled forwards are ``NOT_APPLICABLE``. ``actuals``
    holds what the delivery, nomination and measurement providers reported;
    it never changes the requirement.
    """

    status: ComponentStatus
    physical: bool
    delivery_start: date | None = None
    delivery_end: date | None = None
    delivery_date: date | None = None
    location: LocationReference | None = None
    grade: GradeReference | None = None
    signed_quantity: Decimal | None = None
    schedule: tuple[DeliveryAllocation, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    actuals: object = None

    @property
    def outstanding_quantity(self) -> Decimal | None:
        """Contracted delivery not yet confirmed as delivered, when both are known."""
        if self.signed_quantity is None or self.actuals is None or self.actuals.delivered is None:
            return None
        return max(abs(self.signed_quantity) - self.actuals.delivered, Decimal(0))


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleResult:
    """Dated forward lifecycle events: those that have happened and those still expected."""

    status: ComponentStatus
    events: tuple[LifecycleEvent, ...] = ()

    def _with(self, statuses) -> tuple[LifecycleEvent, ...]:
        return tuple(e for e in self.events if str(e.status) in statuses)

    @property
    def occurred(self) -> tuple[LifecycleEvent, ...]:
        return self._with({"occurred", "completed"})

    @property
    def expected(self) -> tuple[LifecycleEvent, ...]:
        return self._with({"scheduled", "projected", "pending", "due"})


__all__ = ["DeliveryAllocation", "ForwardDeliveryResult", "LifecycleResult"]
