"""Multi-tranche, multi-location, multi-period delivery schedule plans."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from ....core.calendar.types import DateRange, DeliveryPeriod
from ...specifications.identifiers import InstrumentId, _text
from ..types import TemporalPoint, _temporal_point
from .types import TrancheId, convert_delivery_quantity

__all__ = (
    "ScheduledTranche",
    "DeliverySchedulePlan",
    "create_delivery_schedule_plan",
)


@dataclass(frozen=True, slots=True)
class ScheduledTranche:
    """Individual scheduled physical delivery tranche (location, period, and quantity)."""

    tranche_id: TrancheId
    scheduled_at: TemporalPoint
    quantity: Decimal
    quantity_unit: str
    delivery_location: str
    delivery_period: DateRange | DeliveryPeriod | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tranche_id", TrancheId(self.tranche_id))
        st = _temporal_point(self.scheduled_at, "scheduled_at")
        if st is None:
            raise ValueError("scheduled_at is required")
        object.__setattr__(self, "scheduled_at", st)
        qty = Decimal(self.quantity) if isinstance(self.quantity, int) else self.quantity
        if not isinstance(qty, Decimal) or not qty.is_finite() or qty <= 0:
            raise ValueError("tranche quantity must be a positive finite Decimal")
        object.__setattr__(self, "quantity", qty)
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "delivery_location", _text(self.delivery_location, "delivery_location"))


@dataclass(frozen=True, slots=True)
class DeliverySchedulePlan:
    """Structured multi-tranche delivery plan across locations and delivery periods."""

    plan_id: str
    instrument_id: InstrumentId
    quantity_unit: str
    tranches: tuple[ScheduledTranche, ...] = ()

    @property
    def total_scheduled_quantity(self) -> Decimal:
        total = Decimal("0")
        for tr in self.tranches:
            total += convert_delivery_quantity(tr.quantity, tr.quantity_unit, self.quantity_unit)
        return total

    @property
    def locations(self) -> tuple[str, ...]:
        return tuple(sorted({tr.delivery_location for tr in self.tranches}))


def create_delivery_schedule_plan(
    *,
    plan_id: str,
    instrument_id: InstrumentId | str,
    quantity_unit: str,
    tranches: Iterable[ScheduledTranche],
) -> DeliverySchedulePlan:
    tr_tuple = tuple(tranches)
    ids = [t.tranche_id for t in tr_tuple]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate tranche_id in delivery schedule plan")
    return DeliverySchedulePlan(
        plan_id=_text(plan_id, "plan_id"),
        instrument_id=InstrumentId(instrument_id),
        quantity_unit=_text(quantity_unit, "quantity_unit"),
        tranches=tr_tuple,
    )
