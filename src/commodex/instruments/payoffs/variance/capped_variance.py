"""Capped (and optionally floored) variance swap payoff (Section 17.1 & 17.5)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .variance_swap import VarianceSwapPayoff

__all__ = ("CappedVarianceSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class CappedVarianceSwapPayoff(VarianceSwapPayoff):
    """Variance swap where realised variance is capped at ``variance_cap`` (in ``quote_basis`` units)."""

    variance_cap: Decimal
    variance_floor: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        vc = _exact_decimal(self.variance_cap, "variance_cap")
        if vc < Decimal("0"):
            raise ValueError(f"variance_cap must be >= 0 (got {vc})")
        object.__setattr__(self, "variance_cap", vc)
        vf = _exact_decimal(self.variance_floor, "variance_floor") if self.variance_floor is not None else None
        if vf is not None:
            if vf < Decimal("0"):
                raise ValueError(f"variance_floor must be >= 0 (got {vf})")
            if vf > vc:
                raise ValueError(f"variance_floor ({vf}) cannot exceed variance_cap ({vc})")
        object.__setattr__(self, "variance_floor", vf)

    def _adjust_quoted_rv(self, quoted_rv: Decimal) -> tuple[Decimal, tuple[str, ...]]:
        out = quoted_rv
        diags: list[str] = []
        if self.variance_floor is not None and out < self.variance_floor:
            out = self.variance_floor
            diags.append("variance_floor_applied=True")
        if out > self.variance_cap:
            out = self.variance_cap
            diags.append("variance_cap_applied=True")
        return out, tuple(diags)
