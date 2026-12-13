"""Annual observation frequencies and opt-in volatility scaling.

A frequency describes sampling only. It does not establish independence,
constant variance or any particular volatility model.
"""

from collections.abc import Callable
from decimal import Decimal
from enum import StrEnum

from .accrual import _decimal, _number, _Number

__all__ = [
    "AnnualisationBasis",
    "annualisation_factor",
    "square_root_of_time_factor",
    "annualise_volatility",
]


class AnnualisationBasis(StrEnum):
    TRADING_252 = "252"
    BUSINESS_260 = "260"
    DAYS_360 = "360"
    DAYS_365 = "365"
    DAYS_366 = "366"
    WEEKLY = "52"
    MONTHLY = "12"
    ACTUAL_ELIGIBLE = "actual_eligible"
    CUSTOM = "custom"


def annualisation_factor(
    basis: AnnualisationBasis | str | _Number,
    *,
    eligible_periods: int | None = None,
    frequency: _Number | None = None,
) -> Decimal:
    """Return N, the number of sampling periods per reference year.

    For actual eligibility supply a full year's count, for example
    trading_exposure.trading_dates or count_assessment_days(assessments).
    No extrapolation from a partial year is performed. A positive numeric
    basis is shorthand for CUSTOM with that frequency.
    """
    if isinstance(basis, str):
        choice = AnnualisationBasis(basis)
    else:
        if frequency is not None:
            raise ValueError("Supply the numeric frequency only once")
        choice = AnnualisationBasis.CUSTOM
        frequency = basis

    if choice == AnnualisationBasis.ACTUAL_ELIGIBLE:
        if frequency is not None:
            raise ValueError("Actual eligibility cannot specify a custom frequency")
        if eligible_periods is None:
            raise ValueError("Actual eligibility requires eligible_periods")
        if type(eligible_periods) is not int:
            raise TypeError("eligible_periods must be an integer")
        if eligible_periods <= 0:
            raise ValueError("eligible_periods must be positive")
        return Decimal(eligible_periods)

    if eligible_periods is not None:
        raise ValueError("eligible_periods requires the actual_eligible basis")
    if choice == AnnualisationBasis.CUSTOM:
        if frequency is None:
            raise ValueError("A custom basis requires frequency")
        value = _number(frequency, "frequency")
        if value <= 0:
            raise ValueError("frequency must be positive")
        return _decimal(value)
    if frequency is not None:
        raise ValueError("A fixed basis cannot override frequency")
    return Decimal(choice.value)


def square_root_of_time_factor(periods_per_year: _Number) -> Decimal:
    """Return sqrt(N) for a model assuming uncorrelated equal-variance returns.

    Serial dependence, seasonality and jumps may warrant a different model.
    """
    return annualisation_factor(periods_per_year).sqrt()


def annualise_volatility(
    period_volatility: _Number,
    periods_per_year: _Number,
    *,
    scaling: Callable[[Decimal], _Number],
) -> Decimal:
    """Multiply a period volatility by an explicitly chosen model's scale.

    Pass scaling=square_root_of_time_factor to opt into square-root scaling.
    A custom callable receives N and returns a nonnegative multiplier.
    """
    sigma = _number(period_volatility, "period_volatility")
    if sigma < 0:
        raise ValueError("Volatility cannot be negative")
    if not callable(scaling):
        raise TypeError("scaling must be callable")
    count = annualisation_factor(periods_per_year)
    multiplier = _number(scaling(count), "volatility multiplier")
    if multiplier < 0:
        raise ValueError("Volatility multiplier cannot be negative")
    return _decimal(sigma * multiplier)
