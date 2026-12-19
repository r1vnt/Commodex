"""Capped vanilla call option payoff ``Q * min(max(S_T - K, 0), cap_per_unit)`` (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .call import CallPayoff
from .intrinsic import call_intrinsic_per_unit

__all__ = ("CappedCallPayoff",)


@dataclass(frozen=True, kw_only=True)
class CappedCallPayoff(CallPayoff):
    """Capped call payoff bounded by either ``cap_price`` (``K_cap > K``) or explicit ``max_payoff_per_unit``."""

    cap_price: Decimal | None = None
    max_payoff_per_unit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        cp = _exact_decimal(self.cap_price, "cap_price") if self.cap_price is not None else None
        mp = _exact_decimal(self.max_payoff_per_unit, "max_payoff_per_unit") if self.max_payoff_per_unit is not None else None
        if cp is None and mp is None:
            raise ValueError("CappedCallPayoff requires either cap_price or max_payoff_per_unit")
        if mp is not None and mp < Decimal("0"):
            raise ValueError(f"max_payoff_per_unit must be >= 0 (got {mp})")
        if cp is not None and self.strike_price is not None and cp < self.strike_price:
            raise ValueError(f"cap_price ({cp}) cannot be less than strike_price ({self.strike_price})")
        object.__setattr__(self, "cap_price", cp)
        object.__setattr__(self, "max_payoff_per_unit", mp)

    def _compute_per_unit(self, s_eff: Decimal, k_eff: Decimal) -> Decimal:
        intr = call_intrinsic_per_unit(s_eff, k_eff)
        cap_pu = self.max_payoff_per_unit
        if self.cap_price is not None:
            derived = self.cap_price - k_eff
            if derived < Decimal("0"):
                raise ValueError(f"cap_price ({self.cap_price}) is below resolved strike ({k_eff})")
            cap_pu = derived if cap_pu is None else min(cap_pu, derived)
        assert cap_pu is not None
        return intr if intr <= cap_pu else cap_pu
