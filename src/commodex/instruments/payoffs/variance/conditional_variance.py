"""Conditional variance swap dividing squared corridor returns by eligible observation count (Section 17.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .corridor_variance import CorridorDenominatorMode, CorridorVarianceSwapPayoff

__all__ = ("ConditionalVarianceSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConditionalVarianceSwapPayoff(CorridorVarianceSwapPayoff):
    """Conditional variance swap: ``RV_cond = (A / n_elig) * sum_{i: S_i in [L, U]} r_i^2``."""

    denominator_mode: CorridorDenominatorMode = CorridorDenominatorMode.ELIGIBLE_OBSERVATIONS

    def __post_init__(self) -> None:
        if self.denominator_mode is not CorridorDenominatorMode.ELIGIBLE_OBSERVATIONS:
            raise ValueError(
                "ConditionalVarianceSwapPayoff requires denominator_mode=ELIGIBLE_OBSERVATIONS"
            )
        super().__post_init__()
