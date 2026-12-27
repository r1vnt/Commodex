"""Builders for scheduled volumes: per-period, amortising or accreting, and seasonal.

Each builder writes out one explicit :class:`~..types.ScheduledVolume` per
period of the leg's schedule, so the volume of every period can be read and
audited on the rule itself. They need the leg's schedule and dates because a
schedule is keyed by period start.

* :func:`per_period_quantity`: a stated quantity (or rate) for each period.
* :func:`amortising_quantity`: a declining reserve hedge or a growing
  production profile, changing by a fixed amount or a percentage each period,
  never below a stated floor.
* :func:`seasonal_quantity`: a volume or daily rate by season (from the
  schedule's :class:`~..schedules.periods.SeasonCycle`) or by calendar month.

A seasonal *rate* (10,000 MMBtu a day in winter) stays a rate, so each
period's total follows its own day count.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from ..enums import QuantityKind
from ..exceptions import InvalidSwapQuantityError
from ..types import LegQuantityRule, LegSchedule, ScheduledVolume, _decimal

__all__ = ["amortising_quantity", "per_period_quantity", "period_starts", "seasonal_quantity"]


def period_starts(schedule: LegSchedule, effective: date, termination: date) -> tuple[date, ...]:
    """The start of each period of ``schedule`` from ``effective`` to ``termination`` (inclusive)."""
    return tuple(p.calculation_start for p in schedule.periods(effective, termination))


def _rule(unit: str, volumes: list[ScheduledVolume], rate_basis, notional: bool) -> LegQuantityRule:
    if notional:
        if rate_basis is not None:
            raise InvalidSwapQuantityError("A notional schedule holds amounts, not rates")
        return LegQuantityRule(kind=QuantityKind.NOTIONAL, unit=unit, schedule=tuple(volumes))
    return LegQuantityRule(kind=QuantityKind.SCHEDULED, unit=unit, schedule=tuple(volumes),
                           rate_basis=rate_basis)


def _volume(start: date, value, rated: bool) -> ScheduledVolume:
    return ScheduledVolume(period_start=start, rate=value) if rated else ScheduledVolume(period_start=start,
                                                                                         quantity=value)


def per_period_quantity(schedule: LegSchedule, effective: date, termination: date, *, unit: str,
                        values: Mapping[date, object], rate_basis=None, notional: bool = False) -> LegQuantityRule:
    """A stated value for each period start; ``rate_basis`` makes the values rates."""
    starts = period_starts(schedule, effective, termination)
    missing = [s for s in starts if s not in values]
    extra = sorted(set(values) - set(starts))
    if missing or extra:
        raise InvalidSwapQuantityError(
            "Give exactly one value per period"
            + (f"; missing {', '.join(map(str, missing))}" if missing else "")
            + (f"; not a period start: {', '.join(map(str, extra))}" if extra else ""))
    return _rule(unit, [_volume(s, values[s], rate_basis is not None) for s in starts], rate_basis, notional)


def amortising_quantity(schedule: LegSchedule, effective: date, termination: date, *, unit: str, initial,
                        step=None, percent=None, floor=0, places: int | None = None, rate_basis=None,
                        notional: bool = False) -> LegQuantityRule:
    """A volume that changes each period from ``initial``.

    ``step`` is added each period (negative to amortise, positive to accrete);
    ``percent`` multiplies by ``1 + percent`` each period (``-0.05`` declines
    5%). Give one. The volume never falls below ``floor``. ``places`` rounds
    each period's value (half-even); None keeps it exact.
    """
    if (step is None) == (percent is None):
        raise InvalidSwapQuantityError("An amortising volume changes by a step or by a percent; give one")
    value = _decimal(initial, "initial", InvalidSwapQuantityError)
    floor = _decimal(floor, "floor", InvalidSwapQuantityError)
    change = _decimal(step if step is not None else percent, "step" if step is not None else "percent",
                      InvalidSwapQuantityError)
    if percent is not None and change <= -1:
        raise InvalidSwapQuantityError("A percentage change above -100% keeps the volume positive")
    if value < floor or floor < 0:
        raise InvalidSwapQuantityError("The initial volume is at or above the floor, and the floor is not negative")
    volumes = []
    for index, start in enumerate(period_starts(schedule, effective, termination)):
        if index:
            value = value + change if step is not None else value * (1 + change)
        current = max(value, floor)
        if places is not None:
            current = current.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
        volumes.append(_volume(start, current, rate_basis is not None))
    return _rule(unit, volumes, rate_basis, notional)


def seasonal_quantity(schedule: LegSchedule, effective: date, termination: date, *, unit: str,
                      by_season: Mapping[str, object] | None = None, by_month: Mapping[int, object] | None = None,
                      rate_basis=None) -> LegQuantityRule:
    """A volume (or, with ``rate_basis``, a rate) by season name or by calendar month.

    ``by_season`` needs a seasonal schedule and a value for every season it
    produces. ``by_month`` needs periods that each fall within one month, so a
    quarterly period never silently takes its first month's value.
    """
    if (by_season is None) == (by_month is None):
        raise InvalidSwapQuantityError("Give the seasonal values by_season or by_month")
    periods = schedule.periods(effective, termination)
    volumes = []
    for period in periods:
        if by_season is not None:
            if period.label is None:
                raise InvalidSwapQuantityError("Values by season need a seasonal schedule")
            if period.label not in by_season:
                raise InvalidSwapQuantityError(f"No value for season {period.label}")
            value = by_season[period.label]
        else:
            start, end = period.calculation_start, period.calculation_end
            if (start.year, start.month) != (end.year, end.month):
                raise InvalidSwapQuantityError(
                    f"The period {start} to {end} spans months; values by month need monthly or shorter periods")
            if start.month not in by_month:
                raise InvalidSwapQuantityError(f"No value for month {start.month}")
            value = by_month[start.month]
        volumes.append(_volume(period.calculation_start, value, rate_basis is not None))
    return _rule(unit, volumes, rate_basis, notional=False)
