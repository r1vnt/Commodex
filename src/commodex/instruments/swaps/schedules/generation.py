"""Building a leg's periods from its start, end, frequency and roll convention.

``generate_schedule`` turns a :class:`~..types.LegSchedule` into
:class:`~.periods.SchedulePeriod` records:

1. **Boundaries** from the frequency: the shared engine's regular frequencies
   (with the leg's roll day or end-of-month rule, stub rule and any explicit
   regular-period dates), custom dates, or a :class:`~.periods.SeasonCycle`.
2. **Calculation dates**: unadjusted unless the leg's ``accrual_adjustment``
   says otherwise.
3. **Pricing window and fixing dates**, from the leg's price rule, with the
   fixing days counted on the fixing calendar (weekdays when none is given).
4. **Determination, payment and notice dates**, each from its own rule.
5. **Delivery window and hours** when the leg has a day boundary.

Each leg is generated alone. Matching legs of different frequencies is
``alignment.py``'s job, and it never changes a period.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from itertools import pairwise

from ....core.calendar import business_days as bd
from ....core.calendar.enums import BusinessDayConvention
from ....core.conventions import day_count as dc
from ...cashflows.schedules.payment_dates import adjust_payment_date
from ..exceptions import InvalidSwapScheduleError
from .payment import notice_date, payment_dates
from .periods import SchedulePeriod, SeasonCycle, calendar_identity
from .stubs import Boundary, regular_boundaries

__all__ = ["fixing_dates", "generate_schedule", "season_boundaries"]

_ONE_DAY = timedelta(days=1)

PricingWindow = Callable[[date, date], tuple[date | None, date | None]]
Determination = Callable[[date, date, date | None], date]


def season_boundaries(cycle: SeasonCycle, start: date, end: date) -> list[Boundary]:
    """Seasonal periods of ``[start, end)``; a part-season at either end is a stub."""
    cuts = cycle.boundaries(start, end)
    points = [start, *(d for d, _ in cuts), end]
    starts_on_season = any(start == s.start_in(start.year) for s in cycle.seasons)
    ends_on_season = any(end == s.start_in(end.year) for s in cycle.seasons)
    result = []
    for index, (first, following) in enumerate(pairwise(points)):
        front = index == 0 and not starts_on_season
        back = index == len(points) - 2 and not ends_on_season and not front
        result.append(Boundary(first, following, front or back, "front" if front else "back" if back else None,
                               cycle.season_of(first)))
    return result


def fixing_dates(start: date, end: date, calendar=None) -> tuple[date, ...]:
    """The fixing days in ``[start, end]``: business days of ``calendar`` (weekdays when None)."""
    days = (end - start).days + 1
    return tuple(d for d in (start + timedelta(days=i) for i in range(days)) if bd.is_business_day(d, calendar))


def _boundaries(schedule, effective: date, end: date) -> list[Boundary]:
    if isinstance(schedule.frequency, SeasonCycle):
        if schedule.first_regular_start is not None or schedule.last_regular_end is not None:
            raise InvalidSwapScheduleError("Seasonal periods follow the seasons; regular-period dates do not apply")
        return season_boundaries(schedule.frequency, effective, end)
    return regular_boundaries(effective, end, schedule.frequency, schedule.stub_rule,
                              first_regular_start=schedule.first_regular_start,
                              last_regular_end=schedule.last_regular_end)


def generate_schedule(schedule, effective: date, termination: date, *, calendar=None, fixing_calendar=None,
                      pricing_window: PricingWindow | None = None, determination: Determination | None = None,
                      day_count_convention: str | None = None) -> tuple[SchedulePeriod, ...]:
    """The periods of ``schedule`` from ``effective`` to ``termination`` (both inclusive).

    ``calendar`` sets the payment and notice business days, ``fixing_calendar``
    the fixing days. ``pricing_window(start, end)`` gives a period's pricing
    window (None, None for an unpriced period); ``determination(start, end,
    pricing_end)`` its determination date (default: the later of the pricing
    end and the period start). ``day_count_convention`` adds year fractions.
    """
    if termination < effective:
        raise InvalidSwapScheduleError("A schedule ends on or after it starts")
    adjust = schedule.accrual_adjustment is not BusinessDayConvention.UNADJUSTED
    periods = []
    for index, boundary in enumerate(_boundaries(schedule, effective, termination + _ONE_DAY)):
        start, end_exclusive = boundary.start, boundary.end
        if adjust:
            start = adjust_payment_date(start, convention=schedule.accrual_adjustment, calendar=calendar)
            end_exclusive = adjust_payment_date(end_exclusive, convention=schedule.accrual_adjustment,
                                                calendar=calendar)
        end = end_exclusive - _ONE_DAY
        pricing_start, pricing_end = pricing_window(start, end) if pricing_window else (None, None)
        fixings = fixing_dates(pricing_start, pricing_end, fixing_calendar) if pricing_start else ()
        determined = (determination(start, end, pricing_end) if determination
                      else max(d for d in (start, pricing_end) if d is not None))
        unadjusted, adjusted = payment_dates(schedule.payment_lag, start, end, in_advance=schedule.in_advance,
                                             calendar=calendar)
        notice = notice_date(schedule.notice, end, adjusted, calendar=calendar) if schedule.notice else None
        boundary_rule = schedule.day_boundary
        delivery = boundary_rule.window(start, end) if boundary_rule else (None, None)
        periods.append(SchedulePeriod(
            index=index, calculation_start=start, calculation_end=end, payment_date=adjusted,
            unadjusted_payment_date=unadjusted, determination_date=determined, pricing_start=pricing_start,
            pricing_end=pricing_end, fixing_dates=fixings, notice_date=notice, is_stub=boundary.is_stub,
            stub_position=boundary.stub_position, label=boundary.label, delivery_start=delivery[0],
            delivery_end=delivery[1], delivery_hours=boundary_rule.hours(start, end) if boundary_rule else None,
            year_fraction=dc.year_fraction(start, end_exclusive, day_count_convention)
            if day_count_convention else None,
            fixing_calendar=calendar_identity(fixing_calendar) if pricing_start else None))
    return tuple(periods)
