"""Exposure allocated to future delivery periods.

Each contract's quantity is allocated to calendar-month buckets: by a
supplied quantity schedule when one exists, otherwise in proportion to the
delivery days of the period in each month: calendar days, or the business
days of a supplied delivery calendar (exactly, without rounding). Cash-settled commitments are bucketed by their settlement period
and marked non-physical.

:func:`delivery_ladder` lays the buckets out as gross purchases, gross
sales and their difference per month, the contractual input to delivery
bucket, calendar spread and curve calculations, none of which are done
here.
"""

from __future__ import annotations

import calendar as _calendar
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

from ...base.enums import TradeDirection
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.scheduled import QuantitySchedule
from .common import (
    CalculationStatus,
    ForwardExposure,
    ForwardExposureType,
    base_fields,
    contract_legs,
    contracted,
)

__all__ = ["DeliveryBucket", "delivery_exposures", "delivery_ladder"]


def _months(start: date, end: date):
    day = start.replace(day=1)
    while day <= end:
        last = date(day.year, day.month, _calendar.monthrange(day.year, day.month)[1])
        yield max(day, start), min(last, end)
        day = last + timedelta(days=1)


def _days(first: date, last: date, calendar) -> int:
    if calendar is None:
        return (last - first).days + 1
    return sum(1 for n in range((last - first).days + 1) if calendar.is_business_day(first + timedelta(n)))


def delivery_exposures(items, *, schedules: Mapping[str, QuantitySchedule] | None = None,
                       calendar=None) -> tuple[ForwardExposure, ...]:
    """Monthly delivery exposure.

    ``schedules`` maps instrument ids to their quantity schedules. With a
    ``calendar`` (anything with ``is_business_day``), quantities are split by
    the delivery days it recognises instead of calendar days.
    """
    schedules = dict(schedules or {})
    result = []
    for leg_id, contract in contract_legs(items):
        fields = base_fields(contract, leg_id)
        start, end = fields["delivery_start"], fields["delivery_end"]
        quantity = contracted(contract)
        schedule = schedules.get(str(fields["instrument_id"]))
        if schedule is not None:
            for entry in schedule.entries:
                result.append(ForwardExposure(**{**fields, "delivery_start": entry.start,
                                                 "delivery_end": entry.end - timedelta(days=1)},
                                              exposure_type=ForwardExposureType.DELIVERY, quantity=entry.amount,
                                              calculation_status=CalculationStatus.DETERMINED,
                                              notes=(f"schedule entry {entry.label}",)))
            continue
        if start is None or end is None:
            raise ForwardValidationError(f"{fields['instrument_id']} has no delivery period to bucket")
        if quantity is None:
            result.append(ForwardExposure(**fields, exposure_type=ForwardExposureType.DELIVERY,
                                          calculation_status=CalculationStatus.UNDETERMINED,
                                          notes=("the contract does not fix a total quantity",)))
            continue
        months = [(first, last, _days(first, last, calendar)) for first, last in _months(start, end)]
        total_days = sum(days for _, _, days in months)
        if not total_days:
            raise ForwardValidationError(f"{fields['instrument_id']} has no delivery days in its period")
        for first, last, days in months:
            if not days:
                continue
            share = Fraction(days, total_days)
            result.append(ForwardExposure(**{**fields, "delivery_start": first, "delivery_end": last},
                                          exposure_type=ForwardExposureType.DELIVERY,
                                          quantity=QuantityAmount.from_fraction(quantity.exact * share, quantity.unit),
                                          calculation_status=CalculationStatus.DETERMINED))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class DeliveryBucket:
    month: str
    purchases: QuantityAmount
    sales: QuantityAmount
    physical_purchases: QuantityAmount
    physical_sales: QuantityAmount

    @property
    def net(self) -> QuantityAmount:
        """Purchases minus sales: a contractual difference, not a delta or a netting right."""
        return self.purchases - self.sales


def delivery_ladder(exposures: Iterable[ForwardExposure], *, unit: str) -> tuple[DeliveryBucket, ...]:
    """Gross purchases and sales per month in ``unit``; buckets in other units must be converted first."""
    rows: dict[str, list[Fraction]] = {}
    for item in exposures:
        if item.exposure_type is not ForwardExposureType.DELIVERY or item.quantity is None:
            continue
        if item.delivery_start is None:
            continue
        amount = item.quantity.exact if item.quantity.unit == unit else item.quantity.to(unit).exact
        month = f"{item.delivery_start.year:04d}-{item.delivery_start.month:02d}"
        row = rows.setdefault(month, [Fraction(0)] * 4)
        buy = item.direction is TradeDirection.BUY
        row[0 if buy else 1] += amount
        if item.physical:
            row[2 if buy else 3] += amount
    return tuple(DeliveryBucket(month, *(QuantityAmount.from_fraction(v, unit) for v in values))
                 for month, values in sorted(rows.items()))


