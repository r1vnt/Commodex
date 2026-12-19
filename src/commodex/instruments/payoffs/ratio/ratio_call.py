"""Ratio call option payoff ``Pi = M * max(R - K, 0)`` (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..vanilla.intrinsic import call_intrinsic_per_unit
from .base import BaseRatioPayoff
from .denominator_policy import DenominatorPolicy, evaluate_ratio_quotient

__all__ = (
    "evaluate_ratio_call",
    "RatioCallPayoff",
)


def evaluate_ratio_call(
    numerator: Decimal,
    denominator: Decimal,
    strike: Decimal,
    monetary_multiplier: Decimal = Decimal("1"),
    *,
    numerator_coeff: Decimal = Decimal("1"),
    denominator_coeff: Decimal = Decimal("1"),
    policy: DenominatorPolicy | None = None,
) -> Decimal | None:
    """Compute scalar ratio call ``M * max((a * S_1)/(b * S_2) - K, 0)`` under ``policy``."""
    k = _exact_decimal(strike, "strike")
    m = _exact_decimal(monetary_multiplier, "monetary_multiplier")
    if m < Decimal("0"):
        raise ValueError(f"monetary_multiplier must be >= 0 (got {m})")
    de = evaluate_ratio_quotient(
        numerator,
        denominator,
        numerator_coeff=numerator_coeff,
        denominator_coeff=denominator_coeff,
        policy=policy,
    )
    if not de.is_valid or de.ratio_value is None:
        return None
    return m * call_intrinsic_per_unit(de.ratio_value, k)


@dataclass(frozen=True, kw_only=True)
class RatioCallPayoff(BaseRatioPayoff):
    """Ratio call option ``Pi = M * max(R - K, 0)`` with separate monetary multiplier ``M``."""

    mode: SpreadPayoffMode = SpreadPayoffMode.CALL

    def __post_init__(self) -> None:
        if self.mode is not SpreadPayoffMode.CALL:
            raise ValueError("RatioCallPayoff requires mode=SpreadPayoffMode.CALL")
        super().__post_init__()
