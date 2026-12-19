"""Commodity price ratio payoff ``R = (a * P_1) / (b * P_2)`` (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseRatioPayoff

__all__ = ("PriceRatioPayoff",)


@dataclass(frozen=True, kw_only=True)
class PriceRatioPayoff(BaseRatioPayoff):
    """Ratio of two commodity price observables (e.g. gold/silver, oil/gas, Brent/WTI).

    Requires explicit currencies on both legs (either directly or via ``LegNormalisationSpec``)
    and enforces currency compatibility unless ``allow_cross_currency_ratio=True``.
    """

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.numerator.effective_currency is None:
            raise ValueError(
                f"PriceRatioPayoff numerator leg {self.numerator.leg_id!r} requires an explicit currency "
                "(or normalisation.target_currency)"
            )
        if self.denominator.effective_currency is None:
            raise ValueError(
                f"PriceRatioPayoff denominator leg {self.denominator.leg_id!r} requires an explicit currency "
                "(or normalisation.target_currency)"
            )
