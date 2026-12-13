"""Simple, non-compounding accruals over half-open civil-date periods.

Rates are amounts per unit per basis period (0.05 for five percent).
Amounts and quantities must already be in compatible units. No currency
rounding, discounting, capitalisation or price modelling is performed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction

from ..protocols import DayCountConventionProtocol
from ..types import ConventionContext
from .actual import actual_days, year_fraction
from .actual_actual import actual_actual_afb, actual_actual_isda, actual_actual_year
from .no_leap import no_leap_days
from .thirty_360 import (
    thirty_360_isda, thirty_360_nasd, thirty_360_psa, thirty_e_360,
    thirty_e_365, thirty_e_plus_360, thirty_u_360, thirty_u_360_eom,
)

__all__ = [
    "AccrualBasis",
    "AccrualPeriod",
    "accrual_fraction",
    "simple_accrual",
    "accrued_interest",
    "accrued_financing_costs",
    "accrued_storage_costs",
    "accrued_lease_charges",
    "accrued_capacity_charges",
    "partial_period_accrual",
    "multi_period_accrual",
    "piecewise_accrual",
]

_Number = Decimal | Fraction | int | float
AccrualBasis = str | _Number | Callable[[date, date], _Number] | DayCountConventionProtocol

_FIXED = {
    "ACT/360": 360, "ACT/364": 364, "ACT/365F": 365, "ACT/365 FIXED": 365,
    "ACT/365.25": Fraction(1461, 4),
}
_RULES = {
    "ACT/ACT ISDA": actual_actual_isda,
    "ACT/ACT AFB": actual_actual_afb,
    "ACT/ACT YEAR": actual_actual_year,
    "30/360 ISDA": thirty_360_isda,
    "30/360 NASD": thirty_360_nasd,
    "30/360 PSA": thirty_360_psa,
    "30U/360": thirty_u_360,
    "30U/360 EOM": thirty_u_360_eom,
    "30E/360": thirty_e_360,
    "30E+/360": thirty_e_plus_360,
    "30E/365": thirty_e_365,
}


def _number(value: _Number, name: str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, Fraction)):
        raise TypeError(f"{name} must be numeric")
    if isinstance(value, float):
        value = Decimal(str(value))
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{name} must be finite")
    return Fraction(value)


def _decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / value.denominator


def _fraction(
    start: date, end: date, basis: AccrualBasis, context: ConventionContext | None
) -> Fraction:
    days = actual_days(start, end)
    if days < 0:
        raise ValueError("Accrual end precedes start")
    if context is not None and not isinstance(context, ConventionContext):
        raise TypeError("Expected ConventionContext")
    if isinstance(basis, str):
        name = basis.strip().upper()
        if name in _FIXED:
            return Fraction(days) / _FIXED[name]
        if name in ("NL/360", "NL/365"):
            return Fraction(no_leap_days(start, end), int(name[-3:]))
        if name in _RULES:
            value = _RULES[name](start, end)
        else:
            value = year_fraction(start, end, name)
    elif isinstance(basis, DayCountConventionProtocol):
        value = basis.year_fraction(start, end, context=context)
    elif callable(basis):
        value = basis(start, end)
    else:
        divisor = _number(basis, "basis")
        if divisor <= 0:
            raise ValueError("Accrual basis must be positive")
        return Fraction(days) / divisor
    result = _number(value, "accrual fraction")
    if result < 0 or (not days and result):
        raise ValueError("Invalid accrual fraction for the supplied dates")
    return result


def accrual_fraction(
    start: date, end: date, basis: AccrualBasis, *, context: ConventionContext | None = None
) -> Decimal:
    """Use an ACT/N divisor, named rule, two-date callable or convention object.

    Bind schedule-dependent inputs with functools.partial, e.g. an ICMA
    reference coupon or the next coupon for ACT/365L.
    """
    return _decimal(_fraction(start, end, basis, context))


def simple_accrual(principal: _Number, rate: _Number, fraction: _Number) -> Decimal:
    """Apply an already measured exposure, including operating hours or months."""
    alpha = _number(fraction, "fraction")
    if alpha < 0:
        raise ValueError("Accrual fraction cannot be negative")
    return _decimal(_number(principal, "principal") * _number(rate, "rate") * alpha)


def accrued_interest(
    principal: _Number, rate: _Number, start: date, end: date, *,
    basis: AccrualBasis, context: ConventionContext | None = None,
) -> Decimal:
    """Simple interest on a signed balance at a signed rate."""
    return simple_accrual(principal, rate, _fraction(start, end, basis, context))


def accrued_financing_costs(
    principal: _Number, rate: _Number, start: date, end: date, *, basis: AccrualBasis,
    context: ConventionContext | None = None,
) -> Decimal:
    return accrued_interest(principal, rate, start, end, basis=basis, context=context)


def accrued_storage_costs(
    quantity: _Number, rate: _Number, start: date, end: date, *, basis: AccrualBasis,
    context: ConventionContext | None = None,
) -> Decimal:
    """Stored quantity times a per-unit rate times the charging fraction."""
    return accrued_interest(quantity, rate, start, end, basis=basis, context=context)


def accrued_lease_charges(
    quantity: _Number, rate: _Number, start: date, end: date, *, basis: AccrualBasis,
    context: ConventionContext | None = None,
) -> Decimal:
    """Use quantity one for a flat lease rate."""
    return accrued_interest(quantity, rate, start, end, basis=basis, context=context)


def accrued_capacity_charges(
    capacity: _Number, rate: _Number, start: date, end: date, *, basis: AccrualBasis,
    context: ConventionContext | None = None,
) -> Decimal:
    """Charge contracted capacity at the rate quoted per capacity unit."""
    return accrued_interest(capacity, rate, start, end, basis=basis, context=context)


@dataclass(frozen=True, slots=True)
class AccrualPeriod:
    """A single constant balance and rate over [start, end)."""

    start: date
    end: date
    principal: _Number
    rate: _Number
    basis: AccrualBasis
    context: ConventionContext | None = None

    def __post_init__(self) -> None:
        if actual_days(self.start, self.end) <= 0:
            raise ValueError("Accrual period must have positive length")
        _number(self.principal, "principal")
        _number(self.rate, "rate")

    def _amount(self, start: date, end: date) -> Fraction:
        if start >= end:
            return Fraction()
        alpha = _fraction(start, end, self.basis, self.context)
        return _number(self.principal, "principal") * _number(self.rate, "rate") * alpha


def partial_period_accrual(
    period: AccrualPeriod, *, start: date | None = None, end: date | None = None
) -> Decimal:
    """Recalculate the fraction on the intersection with the requested window."""
    return multi_period_accrual((period,), start=start, end=end)


def multi_period_accrual(
    periods: Iterable[AccrualPeriod], *, start: date | None = None, end: date | None = None
) -> Decimal:
    """Sum independent scheduled charges. Gaps contribute zero. Overlaps are invalid."""
    if any(d is not None and type(d) is not date for d in (start, end)):
        raise TypeError("Accrual bounds must be civil dates")
    if start is not None and end is not None and end < start:
        raise ValueError("Accrual end precedes start")
    total = Fraction()
    previous = None
    for period in periods:
        if not isinstance(period, AccrualPeriod):
            raise TypeError("Expected AccrualPeriod records")
        if previous is not None and period.start < previous:
            raise ValueError("Accrual periods must be ordered and non-overlapping")
        previous = period.end
        total += period._amount(max(start or period.start, period.start),
                                min(end or period.end, period.end))
    return _decimal(total)


def piecewise_accrual(
    periods: Iterable[AccrualPeriod], *, start: date | None = None, end: date | None = None
) -> Decimal:
    """Accrue a contiguous rate/principal schedule, requiring complete coverage."""
    schedule = tuple(periods)
    if not schedule:
        raise ValueError("A piecewise schedule requires at least one period")
    if not all(isinstance(p, AccrualPeriod) for p in schedule):
        raise TypeError("Expected AccrualPeriod records")
    if any(a.end != b.start for a, b in zip(schedule, schedule[1:])):
        raise ValueError("Piecewise periods must be contiguous and ordered")
    if any(d is not None and type(d) is not date for d in (start, end)):
        raise TypeError("Accrual bounds must be civil dates")
    if any(d is not None and not schedule[0].start <= d <= schedule[-1].end
           for d in (start, end)):
        raise ValueError("Requested window extends beyond the rate schedule")
    return multi_period_accrual(schedule, start=start, end=end)
