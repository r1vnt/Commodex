"""Return annualisation delegating period counts to Core Conventions day_count.annualisation (Section 15)."""

from __future__ import annotations

from decimal import Decimal

from ....core.conventions.day_count.annualisation import AnnualisationBasis, annualisation_factor

__all__ = (
    "AnnualisationBasis",
    "annualise_simple_return",
    "annualise_log_return",
    "annualise_price_difference",
)

_ONE = Decimal("1")


def _dec(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not {type(value).__name__})")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"{name} must be finite")
    return d


def annualise_simple_return(
    period_return: Decimal | int | str,
    *,
    periods_observed: int | Decimal,
    basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252,
    eligible_periods: int | None = None,
    compounded: bool = True,
) -> Decimal:
    """Annualise a simple return over ``periods_observed`` periods under Core ``annualisation_factor``."""
    r = _dec(period_return, "period_return")
    k = _dec(periods_observed, "periods_observed")
    if k <= 0:
        raise ValueError("periods_observed must be strictly positive")
    n = annualisation_factor(basis, eligible_periods=eligible_periods)
    if not compounded:
        return r * (n / k)
    base = _ONE + r
    if base <= 0:
        raise ValueError("Cannot compound-annualise a simple return <= -100%")
    return (base ** (n / k)) - _ONE


def annualise_log_return(
    log_return: Decimal | int | str,
    *,
    periods_observed: int | Decimal,
    basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252,
    eligible_periods: int | None = None,
) -> Decimal:
    """Linearly annualise an additive logarithmic return ``r_log * (N / k)``."""
    r = _dec(log_return, "log_return")
    k = _dec(periods_observed, "periods_observed")
    if k <= 0:
        raise ValueError("periods_observed must be strictly positive")
    n = annualisation_factor(basis, eligible_periods=eligible_periods)
    return r * (n / k)


def annualise_price_difference(
    price_diff: Decimal | int | str,
    *,
    periods_observed: int | Decimal,
    basis: AnnualisationBasis | str | int | Decimal = AnnualisationBasis.TRADING_252,
    eligible_periods: int | None = None,
) -> Decimal:
    """Linearly annualise an additive absolute price difference ``delta_P * (N / k)``."""
    dp = _dec(price_diff, "price_diff")
    k = _dec(periods_observed, "periods_observed")
    if k <= 0:
        raise ValueError("periods_observed must be strictly positive")
    n = annualisation_factor(basis, eligible_periods=eligible_periods)
    return dp * (n / k)
