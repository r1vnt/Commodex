"""Consume resolved Calendar delivery intervals. No market hours are inferred here."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..identifiers import _text
from .enums import QuantityProfileType
from .validation import number, unit_name


@dataclass(frozen=True, slots=True)
class QuantityProfile:
    """Rates or measured amounts aligned to Calendar's ordered delivery intervals.

    Use a profile ID to bind a particular resolved load product. Seasonal or
    custom periods can also be supplied as already restricted schedules.
    """

    kind: QuantityProfileType = QuantityProfileType.BASELOAD
    calendar_profile_id: str | None = None
    minimum: Decimal = Decimal(0)
    maximum: Decimal | None = None
    interval_amounts: bool = False

    def __post_init__(self):
        object.__setattr__(self, "kind", QuantityProfileType(self.kind))
        if self.calendar_profile_id is not None:
            object.__setattr__(self, "calendar_profile_id", _text(self.calendar_profile_id, "profile_id"))
        if type(self.interval_amounts) is not bool:
            raise TypeError("interval_amounts must be boolean")
        object.__setattr__(self, "minimum", number(self.minimum, "minimum", minimum=0))
        if self.maximum is not None:
            object.__setattr__(self, "maximum", number(self.maximum, "maximum", minimum=self.minimum))

    def check_schedule(self, schedule):
        parent = getattr(schedule, "period", schedule)
        clock = getattr(parent, "profile", None)
        profile = getattr(schedule, "delivery_profile", None) or getattr(clock, "delivery_profile", None)
        if self.calendar_profile_id is not None:
            ids = {getattr(p, "profile_id", None) for p in (profile, clock, schedule)}
            if self.calendar_profile_id not in ids:
                raise ValueError("Delivery profile ID does not match schedule")
        expected = {
            QuantityProfileType.PEAKLOAD: "peakload", QuantityProfileType.OFF_PEAK: "offpeak",
            QuantityProfileType.WEEKEND: "weekend",
        }.get(self.kind)
        if expected:
            actual = getattr(profile, "kind", None)
            product = str(getattr(schedule, "product", "")).lower()
            if expected not in (actual, product):
                raise ValueError(f"Supply a Calendar {expected} schedule")

    def check_value(self, value):
        value = number(value, "interval value", minimum=self.minimum)
        if self.maximum is not None and value > self.maximum:
            raise ValueError("Interval value exceeds contractual limit")
        return value


def _integrate_hours(weighted_hours, unit, output_unit):
    from ....core.units import Q_

    rate = Q_(weighted_hours, unit)
    if ("day", -1) in rate.to_tuple()[1]:
        # Cancel the native day denominator first. Converting an hour to a
        # recurring fraction of a day before multiplication loses precision.
        day = Q_(Decimal(1), "day")
        return (rate * day).to(output_unit) / day.to("hour").magnitude
    return (rate * Q_(1, "hour")).to(output_unit)


def calculate_profile_quantity(profile, schedule, values, *, unit, output_unit):
    """Integrate rates over eligible time, or sum actual per-interval quantities.

    Rate mappings may specify disjoint Calendar TimeInterval bands independent
    of slot boundaries. Measured amounts must match the original slots exactly.
    """
    from ....core.conventions.day_count.delivery import (
        _intervals, calculate_weighted_delivery_exposure,
    )
    from ....core.units import Q_

    profile.check_schedule(schedule)
    if isinstance(values, Mapping):
        if not profile.interval_amounts:
            bands = {key: profile.check_value(value) for key, value in values.items()}
            integrated = calculate_weighted_delivery_exposure(schedule, bands)
            return _integrate_hours(integrated, unit_name(unit), output_unit)
        slots = _intervals(schedule)
        if values.keys() != set(slots):
            raise ValueError("Measured quantities require exact delivery slots")
        values = tuple(values[slot] for slot in slots)
    amounts = tuple(profile.check_value(v) for v in values)
    if len(amounts) != len(_intervals(schedule)):
        raise ValueError("Supply exactly one value per eligible delivery interval")
    unit = unit_name(unit)
    if profile.interval_amounts:
        return Q_(sum(amounts, Decimal(0)), unit).to(output_unit)
    integrated = calculate_weighted_delivery_exposure(schedule, amounts)
    return _integrate_hours(integrated, unit, output_unit)
