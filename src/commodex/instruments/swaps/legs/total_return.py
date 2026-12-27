"""Total-return legs: the change in an index or contract level, on a notional or a number of units.

Each period runs from the previous level to the level on the period's last
fixing day. The first period starts from the agreed ``initial_level``; later
periods start from the level on the last fixing day before the period.

* Notional (a money notional, ``QuantityKind.NOTIONAL``): amount = N x (L1 / L0 - 1) x multiplier.
* Units (any non-notional quantity): amount = units x (L1 - L0) x multiplier.

A falling index gives a negative amount, which the receiver pays.
"""

from __future__ import annotations

from ....core.calendar import business_days as bd
from ..enums import AmountStatus, LegKind
from .base import (
    LegInputs,
    LegPeriodAmount,
    Observation,
    calendar_identity,
    expected_fixing_dates,
    finish,
    period_quantity,
)

__all__ = ["evaluate_total_return", "total_return_rule"]

def total_return_rule(*, currency: str, index, initial_level, multiplier=1, unit: str | None = None):
    from ..types import LegPriceRule

    return LegPriceRule(kind=LegKind.TOTAL_RETURN, price_currency=currency, price_unit=unit, benchmarks=(index,),
                        initial_level=initial_level, multiplier=multiplier)


def _level(benchmark_id: str, day, inputs: LegInputs, start, end) -> Observation:
    """The index level on one fixing ``day`` (None when no fixing day falls in the window)."""
    stamp = calendar_identity(inputs.fixing_calendar)
    if day is None:
        return Observation(benchmark_id=benchmark_id, window_start=start, window_end=end, value=None,
                           status=AmountStatus.UNRESOLVED, method="level", fixing_calendar=stamp)
    value = inputs.series(benchmark_id).get(day)
    return Observation(benchmark_id=benchmark_id, window_start=start, window_end=end, value=value,
                       status=AmountStatus.RESOLVED if value is not None else AmountStatus.UNRESOLVED,
                       method="level", expected=(day,), used=(day,) if value is not None else (),
                       missing=() if value is not None else (day,), fixing_calendar=stamp)


def evaluate_total_return(leg, period, inputs: LegInputs, *, fx=None) -> LegPeriodAmount:
    rule = leg.price_rule
    benchmark_id = rule.benchmarks[0].benchmark_id
    days = expected_fixing_dates(period.accrual_start, period.accrual_end, inputs.fixing_calendar)
    end = _level(benchmark_id, days[-1] if days else None, inputs, period.accrual_start, period.accrual_end)
    observations = [end]
    if period.index == 0:
        start_level = rule.initial_level
    else:
        previous = bd.add_business_days(period.accrual_start, -1, inputs.fixing_calendar)
        start = _level(benchmark_id, previous, inputs, previous, previous)
        observations.insert(0, start)
        start_level = start.value
    missing = [k for o in observations for k in o.requirement_keys]
    quantity, quantity_missing = period_quantity(leg, period, inputs)
    notional = leg.quantity_rule.monetary
    change = amount = None
    if start_level is not None and end.value is not None and quantity is not None:
        if notional:
            change = end.value / start_level - 1
        else:
            change = end.value - start_level
        amount = quantity * change * rule.multiplier
    status = AmountStatus.RESOLVED if amount is not None else AmountStatus.UNRESOLVED
    return finish(leg, period, price=change, quantity=quantity, price_amount=amount, status=status, inputs=inputs,
                  fx=fx, observations=observations, missing=[*missing, *quantity_missing],
                  components={"start_level": start_level, "end_level": end.value,
                              "basis": "notional" if notional else "units", "multiplier": rule.multiplier})
