"""Rate quoting-unit normalisation, Core day-count accrual, and compounding helpers (Section 12)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ....core.conventions.day_count import DayCountConvention, year_fraction
from ....core.conventions.day_count.registry import DEFAULT_REGISTRY
from .types import CompoundingConvention, RateObservation, RateQuotingUnit

__all__ = (
    "to_decimal_rate",
    "to_percent_rate",
    "to_basis_points",
    "resolve_rate_day_count",
    "rate_year_fraction",
    "simple_accrual_factor",
    "compounded_accrual_factor",
)

_PCT = Decimal("100")
_BPS = Decimal("10000")
_ONE = Decimal("1")

_PERIODS_PER_YEAR: dict[CompoundingConvention, int] = {
    CompoundingConvention.ANNUAL: 1,
    CompoundingConvention.SEMI_ANNUAL: 2,
    CompoundingConvention.QUARTERLY: 4,
    CompoundingConvention.MONTHLY: 12,
}


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def to_decimal_rate(value: Decimal | int | str, unit: RateQuotingUnit | str = RateQuotingUnit.DECIMAL) -> Decimal:
    """Convert a quoted rate value into an exact decimal annualised rate."""
    d = _dec(value, "value")
    q = RateQuotingUnit(str(unit).strip().lower())
    if q is RateQuotingUnit.DECIMAL:
        return d
    if q is RateQuotingUnit.PERCENT:
        return d / _PCT
    return d / _BPS


def to_percent_rate(decimal_rate: Decimal | int | str) -> Decimal:
    """Convert an exact decimal rate into percentage points (``0.05 -> 5``)."""
    return _dec(decimal_rate, "decimal_rate") * _PCT


def to_basis_points(decimal_rate: Decimal | int | str) -> Decimal:
    """Convert an exact decimal rate into basis points (``0.0025 -> 25``)."""
    return _dec(decimal_rate, "decimal_rate") * _BPS


def resolve_rate_day_count(convention: DayCountConvention | str) -> DayCountConvention:
    """Resolve a day-count identifier against Core Conventions ``DEFAULT_REGISTRY``."""
    if isinstance(convention, DayCountConvention):
        return convention
    return DEFAULT_REGISTRY.get(convention)


def rate_year_fraction(
    start_date: date,
    end_date: date,
    day_count_convention: DayCountConvention | str,
) -> Decimal:
    """Delegate exact year-fraction computation to Core Conventions day-count infrastructure."""
    dc = resolve_rate_day_count(day_count_convention)
    return year_fraction(start_date, end_date, dc)


def simple_accrual_factor(
    observation: RateObservation,
    *,
    start_date: date,
    end_date: date,
) -> Decimal:
    """Compute exact simple accrual factor ``1 + r * alpha(start_date, end_date)``."""
    if not isinstance(observation, RateObservation):
        raise TypeError("observation must be a RateObservation")
    alpha = rate_year_fraction(start_date, end_date, observation.day_count_convention)
    return _ONE + observation.as_decimal_rate * alpha


def compounded_accrual_factor(
    observation: RateObservation,
    *,
    start_date: date,
    end_date: date,
    daily_observations: tuple[RateObservation, ...] = (),
) -> Decimal:
    """Compute exact accrual factor according to ``observation.compounding`` (simple, periodic, or daily compounded)."""
    if not isinstance(observation, RateObservation):
        raise TypeError("observation must be a RateObservation")
    comp = observation.compounding
    if comp is CompoundingConvention.SIMPLE:
        return simple_accrual_factor(observation, start_date=start_date, end_date=end_date)

    if comp is CompoundingConvention.DAILY_COMPOUNDED:
        if not daily_observations:
            raise ValueError("DAILY_COMPOUNDED accrual requires daily_observations sequence")
        ordered = sorted(daily_observations, key=lambda o: o.reference_date)
        dc = resolve_rate_day_count(observation.day_count_convention)
        factor = _ONE
        for idx, obs in enumerate(ordered):
            seg_start = obs.reference_date
            seg_end = ordered[idx + 1].reference_date if idx + 1 < len(ordered) else end_date
            if seg_end < seg_start:
                raise ValueError("Daily observation dates must precede end_date")
            alpha = year_fraction(seg_start, seg_end, dc)
            factor *= _ONE + obs.as_decimal_rate * alpha
        return factor

    if comp in _PERIODS_PER_YEAR:
        m = Decimal(_PERIODS_PER_YEAR[comp])
        alpha = rate_year_fraction(start_date, end_date, observation.day_count_convention)
        exponent = m * alpha
        base = _ONE + (observation.as_decimal_rate / m)
        if base <= 0:
            raise ValueError("Compounding base (1 + r/m) must be positive")
        return base**exponent

    if comp is CompoundingConvention.CONTINUOUS:
        alpha = rate_year_fraction(start_date, end_date, observation.day_count_convention)
        return (observation.as_decimal_rate * alpha).exp()

    raise ValueError(f"Compounding convention {comp.value!r} requires a custom accrual handler")
