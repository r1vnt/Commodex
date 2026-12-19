"""Capped vanilla put option payoff ``Q * min(max(K - S_T, 0), cap_per_unit)`` (Section 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .intrinsic import put_intrinsic_per_unit
from .put import PutPayoff

__all__ = ("CappedPutPayoff",)


@dataclass(frozen=True, kw_only=True)
class CappedPutPayoff(PutPayoff):
    """Capped put payoff bounded by either ``floor_price`` (``K_floor < K``) or explicit ``max_payoff_per_unit``."""

    floor_price: Decimal | None = None
    max_payoff_per_unit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        fp = _exact_decimal(self.floor_price, "floor_price") if self.floor_price is not None else None
        mp = _exact_decimal(self.max_payoff_per_unit, "max_payoff_per_unit") if self.max_payoff_per_unit is not None else None
        if fp is None and mp is None:
            raise ValueError("CappedPutPayoff requires either floor_price or max_payoff_per_unit")
        if mp is not None and mp < Decimal("0"):
            raise ValueError(f"max_payoff_per_unit must be >= 0 (got {mp})")
        if fp is not None and self.strike_price is not None and fp > self.strike_price:
            raise ValueError(f"floor_price ({fp}) cannot exceed strike_price ({self.strike_price})")
        object.__setattr__(self, "floor_price", fp)
        object.__setattr__(self, "max_payoff_per_unit", mp)

    def _compute_per_unit(self, s_eff: Decimal, k_eff: Decimal) -> Decimal:
        intr = put_intrinsic_per_unit(s_eff, k_eff)
        cap_pu = self.max_payoff_per_unit
        if self.floor_price is not None:
            derived = k_eff - self.floor_price
            if derived < Decimal("0"):
                raise ValueError(f"floor_price ({self.floor_price}) exceeds resolved strike ({k_eff})")
            cap_pu = derived if cap_pu is None else min(cap_pu, derived)
        assert cap_pu is not None
        return intr if intr <= cap_pu else cap_pu
