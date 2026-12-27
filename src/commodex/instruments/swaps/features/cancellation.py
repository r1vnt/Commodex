"""Cancellation: an accepted ``cancel`` election ends the swap from its exercise date.

Periods that start on or after the exercise date are cancelled: they are
never fixed, determined or paid. A period that is already running on the
exercise date completes on its terms, so the swap's new termination date is
the latest end of any leg's period that started before the exercise date.
Periods that have ended are unaffected. A cancellation carries no payment
of its own unless the terms state a fee, which is a separate cash flow
(:mod:`..settlement.fees`).
"""

from __future__ import annotations

from datetime import date

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError
from .elections import _day

__all__ = ["cancelled_termination", "exercise_date"]


def exercise_date(election) -> date:
    """The date an accepted cancellation takes effect."""
    chosen = _day(election.details.get("exercise_date"))
    if chosen is None:
        raise InvalidSwapFeatureError(f"The cancellation under {election.feature_id} states no exercise_date")
    return chosen if type(chosen) is date else chosen.date()


def cancelled_termination(instrument, feature, election, *, calendar=None) -> date:
    """The swap's termination date after cancelling under ``feature`` on the election's exercise date."""
    if feature.kind is not FeatureKind.CANCELLABLE:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not a cancellation")
    day = exercise_date(election)
    ends = [p.accrual_end for leg in instrument.legs for p in instrument.periods(leg.leg_id, calendar=calendar)
            if p.accrual_start < day]
    if not ends:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: cancelling on {day} would cancel every period; the "
                                      "swap would never start")
    return min(max(ends), instrument.termination_date)
