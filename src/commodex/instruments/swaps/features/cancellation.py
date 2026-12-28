"""Cancellation: an accepted ``cancel`` election ends the swap from its exercise date.

Periods that start on or after the exercise date are cancelled: they are
never fixed, determined or paid. Periods that have ended are unaffected.

An exercise date normally falls on a period start of every leg. When one
falls inside a period, the feature must say what happens to it with
``running_period``: ``"complete"`` (it runs to its end, and the swap ends at
the latest end of any period that started before the exercise date) or
``"stub"`` (it is cut short: the swap ends the day before the exercise date,
and that period's quantity and pricing cover only its days). This is checked
when the swap is built, so it is never decided at exercise. A cancellation carries no payment
of its own unless the terms state a fee, which is a separate cash flow
(:mod:`..settlement.fees`).
"""

from __future__ import annotations

from datetime import date, timedelta

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError
from .elections import _day

__all__ = ["RUNNING_PERIOD", "cancelled_termination", "check_exercise_dates", "exercise_date", "stub_schedules"]

RUNNING_PERIOD = ("complete", "stub")


def exercise_date(election) -> date:
    """The date an accepted cancellation takes effect."""
    chosen = _day(election.details.get("exercise_date"))
    if chosen is None:
        raise InvalidSwapFeatureError(f"The cancellation under {election.feature_id} states no exercise_date")
    return chosen if type(chosen) is date else chosen.date()


def _inside(instrument, day: date, *, calendar=None) -> list[str]:
    """The periods (leg/period ids) running across ``day``: started before it, ending on or after it."""
    return [f"{leg.leg_id}/{p.period_id}" for leg in instrument.legs
            for p in instrument.periods(leg.leg_id, calendar=calendar) if p.accrual_start < day <= p.accrual_end]


def check_exercise_dates(instrument, feature, *, calendar=None) -> None:
    """An exercise date inside a period needs a ``running_period`` rule."""
    rule = feature.terms.get("running_period")
    if rule is not None and rule not in RUNNING_PERIOD:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: running_period is one of {', '.join(RUNNING_PERIOD)}, "
                                      f"not {rule!r}")
    if rule is not None:
        return
    for value in feature.terms.get("exercise_dates") or ():
        day = _day(value)
        day = day if type(day) is date else day.date()
        if inside := _inside(instrument, day, calendar=calendar):
            raise InvalidSwapFeatureError(
                f"{feature.feature_id}: the exercise date {day} falls inside {', '.join(inside)}; state "
                "running_period 'complete' or 'stub'")


def cancelled_termination(instrument, feature, election, *, calendar=None) -> date:
    """The swap's termination date after cancelling under ``feature`` on the election's exercise date."""
    if feature.kind is not FeatureKind.CANCELLABLE:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not a cancellation")
    day = exercise_date(election)
    if day <= instrument.effective_date:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: cancelling on {day} would cancel every period; the "
                                      "swap would never start")
    inside = _inside(instrument, day, calendar=calendar)
    rule = feature.terms.get("running_period")
    if inside and rule is None:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: {day} falls inside {', '.join(inside)} and the terms "
                                      "state no running_period")
    if not inside or rule == "stub":
        return min(day - timedelta(days=1), instrument.termination_date)
    ends = [p.accrual_end for leg in instrument.legs for p in instrument.periods(leg.leg_id, calendar=calendar)
            if p.accrual_start < day]
    return min(max(ends), instrument.termination_date)


def stub_schedules(instrument, day: date, *, calendar=None):
    """``instrument`` with each leg's regular periods anchored, so only the period running across ``day`` is cut.

    Without the anchor a schedule ending mid-period would be regenerated from
    its end and move earlier period boundaries; ``last_regular_end`` keeps
    every earlier period exactly as it was.
    """
    from dataclasses import replace

    legs = []
    for leg in instrument.legs:
        running = [p for p in instrument.periods(leg.leg_id, calendar=calendar) if p.accrual_start < day <= p.accrual_end]
        if running and running[0].accrual_start > instrument.effective_date:
            leg = replace(leg, schedule=replace(leg.schedule,
                                                last_regular_end=running[0].accrual_start))
        legs.append(leg)
    return replace(instrument, legs=tuple(legs))
