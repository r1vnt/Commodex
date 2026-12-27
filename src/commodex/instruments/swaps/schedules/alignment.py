"""Matching legs with different frequencies.

A quarterly fixed leg can face three monthly floating periods. Each leg still
calculates on its own schedule; this module only reports how the schedules
line up:

* :func:`payment_groups`: which leg periods share a payment date and
  currency, so netting can group them;
* :func:`period_coverage`: which periods of one leg fall inside each period
  of another, so a reviewer can see that both legs cover the same days.

Nothing here averages, splits or combines amounts, and no period is changed
to make the schedules match.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..exceptions import InvalidSwapScheduleError
from ..identifiers import LegId, PeriodId

__all__ = ["AlignmentReport", "PaymentGroup", "PeriodCoverage", "align_legs", "payment_groups", "period_coverage"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentGroup:
    """Leg periods paid on one date in one currency."""

    payment_date: date
    currency: str
    members: tuple[tuple[LegId, PeriodId], ...]

    @property
    def legs(self) -> tuple[LegId, ...]:
        return tuple(dict.fromkeys(leg for leg, _ in self.members))


@dataclass(frozen=True, slots=True, kw_only=True)
class PeriodCoverage:
    """The periods of ``other_leg`` inside one period of ``leg``."""

    leg: LegId
    period_id: PeriodId
    start: date
    end: date
    other_leg: LegId
    contained: tuple[PeriodId, ...]  # wholly inside
    overlapping: tuple[PeriodId, ...]  # crossing a boundary

    @property
    def exact(self) -> bool:
        """True when the other leg's periods tile this period with none crossing its edges."""
        return bool(self.contained) and not self.overlapping


@dataclass(frozen=True, slots=True, kw_only=True)
class AlignmentReport:
    """How every leg's payment dates line up."""

    groups: tuple[PaymentGroup, ...]
    unshared: tuple[PaymentGroup, ...]  # dates on which only one leg pays

    @property
    def aligned(self) -> bool:
        return not self.unshared


def payment_groups(instrument, *, calendar=None) -> tuple[PaymentGroup, ...]:
    """Every payment date and currency, with the leg periods paid then, in date order."""
    grouped: dict[tuple[date, str], list[tuple[LegId, PeriodId]]] = {}
    for leg in instrument.legs:
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            grouped.setdefault((period.payment_date, str(leg.payment_currency)), []).append(
                (leg.leg_id, period.period_id))
    return tuple(PaymentGroup(payment_date=day, currency=currency, members=tuple(members))
                 for (day, currency), members in sorted(grouped.items()))


def period_coverage(instrument, leg_id: str, other_leg_id: str, *, calendar=None) -> tuple[PeriodCoverage, ...]:
    """For each period of ``leg_id``, the periods of ``other_leg_id`` inside it or crossing its edges."""
    if leg_id == other_leg_id:
        raise InvalidSwapScheduleError("Coverage compares two different legs")
    mine = instrument.periods(leg_id, calendar=calendar)
    others = instrument.periods(other_leg_id, calendar=calendar)
    result = []
    for period in mine:
        start, end = period.accrual_start, period.accrual_end
        contained = tuple(o.period_id for o in others if start <= o.accrual_start and o.accrual_end <= end)
        overlapping = tuple(o.period_id for o in others
                            if o.accrual_start <= end and o.accrual_end >= start
                            and not (start <= o.accrual_start and o.accrual_end <= end))
        result.append(PeriodCoverage(leg=LegId(leg_id), period_id=period.period_id, start=start, end=end,
                                     other_leg=LegId(other_leg_id), contained=contained, overlapping=overlapping))
    return tuple(result)


def align_legs(instrument, *, calendar=None) -> AlignmentReport:
    """The payment groups, and the dates on which only one leg pays."""
    groups = payment_groups(instrument, calendar=calendar)
    return AlignmentReport(groups=groups, unshared=tuple(g for g in groups if len(g.legs) == 1))
