"""Financing legs: interest accrued on a notional amount.

amount = notional x (multiplier x rate + spread) x year fraction

The rate is fixed (one rate or a schedule), or a rate benchmark: observed at
the period's reset (its first fixing day, unless ``fixing_day`` says
otherwise), averaged over the period, or compounded daily in arrears. The year
fraction comes from the shared day-count engine through the leg's schedule.
Rates are decimals: 5% is 0.05.

Compounding in arrears applies each fixing for the calendar days until the
next fixing day (so a Friday rate covers the weekend):

    rate = (prod(1 + r_i x n_i / B) - 1) x B / N

with B the day-count basis (360 or 365) and N the period's calendar days.
Every fixing day must be fixed for the rate to be final; with some missing,
the rate compounded over the fixed days is provisional.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ..enums import AmountStatus, LegKind
from ..exceptions import InvalidSwapPriceRuleError
from ..types import LegPriceRule
from .base import (
    LegInputs,
    LegPeriodAmount,
    Observation,
    calendar_identity,
    expected_fixing_dates,
    finish,
    observe,
    period_quantity,
)
from .fixed import base_fixed_price

__all__ = ["compound_in_arrears", "evaluate_financing", "financing_rule"]


def financing_rule(*, currency: str, day_count_convention: str, rate=None, schedule=None, benchmark=None,
                   spread=0, multiplier=1, averaging=None, compounding: bool = False,
                   fixing_day: str | None = None) -> LegPriceRule:
    """A financing rule: a fixed ``rate`` or ``schedule``, or a rate ``benchmark`` plus ``spread``."""
    return LegPriceRule(kind=LegKind.FINANCING, price_currency=currency, fixed_price=rate, fixed_schedule=schedule,
                        benchmarks=(benchmark,) if benchmark is not None else (), differential=spread,
                        multiplier=multiplier, averaging=averaging, day_count_convention=day_count_convention,
                        compounding=compounding, fixing_day=fixing_day)


_BASES = {"ACT/360": 360, "ACT/365": 365, "ACT/365F": 365, "ACT/365.FIXED": 365, "ACT/365 FIXED": 365}


def _basis(day_count: str) -> int:
    basis = _BASES.get(str(day_count).upper())
    if basis is None:
        raise InvalidSwapPriceRuleError(f"Compounding in arrears needs an ACT/360 or ACT/365 basis, not {day_count}")
    return basis


def compound_in_arrears(benchmark_id: str, start: date, end: date, inputs: LegInputs, *, basis: int) -> Observation:
    """The rate compounded daily over ``[start, end]``; see the module notes."""
    days = expected_fixing_dates(start, end, inputs.fixing_calendar)
    series = inputs.series(benchmark_id)
    stamp = calendar_identity(inputs.fixing_calendar)
    used = [d for d in days if d in series]
    missing = tuple(d for d in days if d not in series)
    if not used:
        return Observation(benchmark_id=benchmark_id, window_start=start, window_end=end, value=None,
                           status=AmountStatus.UNRESOLVED, method="compounded_in_arrears", expected=days,
                           missing=missing, fixing_calendar=stamp)
    factor, covered = Decimal(1), 0
    for index, day in enumerate(days):
        following = days[index + 1] if index + 1 < len(days) else end + timedelta(days=1)
        weight = (following - day).days
        if day in series:
            factor *= 1 + series[day] * weight / basis
            covered += weight
    rate = (factor - 1) * basis / covered
    return Observation(benchmark_id=benchmark_id, window_start=start, window_end=end, value=rate,
                       status=AmountStatus.PROVISIONAL if missing else AmountStatus.RESOLVED,
                       method="compounded_in_arrears", expected=days, used=tuple(used), missing=missing,
                       fixing_calendar=stamp)


def evaluate_financing(leg, period, inputs: LegInputs, *, fx=None) -> LegPeriodAmount:
    rule = leg.price_rule
    observations = []
    if rule.observed:
        benchmark, start, end = rule.benchmark_windows(period.accrual_start, period.accrual_end)[0]
        if rule.compounding:
            observation = compound_in_arrears(benchmark.benchmark_id, start, end, inputs,
                                              basis=_basis(rule.day_count_convention))
        else:
            observation = observe(benchmark.benchmark_id, start, end, inputs, averaging=rule.averaging,
                                  single=rule.single_fixing_day)
        observations.append(observation)
        base, status = observation.value, observation.status
    else:
        base, status = base_fixed_price(rule, period.accrual_start), AmountStatus.RESOLVED
    rate = None if base is None else leg.rounding.round_price(rule.multiplier * base + rule.differential)
    notional, quantity_missing = period_quantity(leg, period, inputs)
    if notional is None or rate is None:
        status = AmountStatus.UNRESOLVED
    amount = notional * rate * period.year_fraction if status is not AmountStatus.UNRESOLVED else None
    return finish(leg, period, price=rate, quantity=notional, price_amount=amount, status=status, inputs=inputs,
                  fx=fx, observations=observations,
                  missing=[*(k for o in observations for k in o.requirement_keys), *quantity_missing],
                  components={"base_rate": base, "spread": rule.differential, "multiplier": rule.multiplier,
                              "year_fraction": period.year_fraction,
                              "day_count": rule.day_count_convention})
