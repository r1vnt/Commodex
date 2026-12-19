"""Physical quantity ratio payoff ``R = (a * Q_1) / (b * Q_2)`` (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import BaseRatioPayoff
from .denominator_policy import DenominatorPolicy

__all__ = ("QuantityRatioPayoff",)


@dataclass(frozen=True, kw_only=True)
class QuantityRatioPayoff(BaseRatioPayoff):
    """Ratio of two physical quantity observables (e.g. metered/contracted ratio, yield, load factor).

    Defaults to ``require_positive_denominator=True`` because physical denominator quantities
    (e.g. scheduled or contracted volume) are normally positive; callers may override
    ``denominator_policy`` explicitly where signed flows (e.g. net injections/withdrawals) occur.
    """

    denominator_policy: DenominatorPolicy = field(
        default_factory=lambda: DenominatorPolicy(require_positive_denominator=True)
    )
