"""Capped (and optionally floored) volatility swap payoff (Section 17.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .volatility_swap import VolatilitySwapPayoff

__all__ = ("CappedVolatilitySwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class CappedVolatilitySwapPayoff(VolatilitySwapPayoff):
    """Volatility swap with realised volatility capped at ``volatility_cap`` (in ``quote_basis`` units)."""

    volatility_cap: Decimal
    volatility_floor: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        vc = _exact_decimal(self.volatility_cap, "volatility_cap")
        if vc < Decimal("0"):
            raise ValueError(f"volatility_cap must be >= 0 (got {vc})")
        object.__setattr__(self, "volatility_cap", vc)
        vf = _exact_decimal(self.volatility_floor, "volatility_floor") if self.volatility_floor is not None else None
        if vf is not None:
            if vf < Decimal("0"):
                raise ValueError(f"volatility_floor must be >= 0 (got {vf})")
            if vf > vc:
                raise ValueError(f"volatility_floor ({vf}) cannot exceed volatility_cap ({vc})")
        object.__setattr__(self, "volatility_floor", vf)

    def _adjust_quoted_vol(self, quoted_vol: Decimal) -> tuple[Decimal, tuple[str, ...]]:
        out = quoted_vol
        diags: list[str] = []
        if self.volatility_floor is not None and out < self.volatility_floor:
            out = self.volatility_floor
            diags.append("volatility_floor_applied=True")
        if out > self.volatility_cap:
            out = self.volatility_cap
            diags.append("volatility_cap_applied=True")
        return out, tuple(diags)
