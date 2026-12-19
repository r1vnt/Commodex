"""Custom arbitrary multi-leg payoff strategy composition (Section 29).

Allows users to combine arbitrary PayoffProtocol legs (options, linear legs, spreads, fixed
premium legs, etc.) while preserving each leg's identity, lifecycle, and settlement structure.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..linear.base import LinearDirection
from ..linear.fixed import FixedPayoff
from ..primitives.types import _exact_decimal
from .base import BaseStrategyPayoff, StrategyLeg

__all__ = ("CustomStrategyPayoff",)


@dataclass(frozen=True, kw_only=True)
class CustomStrategyPayoff(BaseStrategyPayoff):
    """User-defined multi-leg strategy with optional explicit net premium leg."""

    net_premium: Decimal = Decimal("0")  # positive = received, negative = paid
    description: str | None = None

    def __post_init__(self) -> None:
        prem = _exact_decimal(self.net_premium, "net_premium")
        object.__setattr__(self, "net_premium", prem)
        if self.description is not None and not isinstance(self.description, str):
            raise TypeError("description must be a str or None")

        if prem != Decimal("0"):
            existing_ids = {leg.leg_id for leg in self.legs}
            if "net_premium" not in existing_ids:
                prem_leg = StrategyLeg(
                    leg_id="net_premium",
                    role="net_premium_received" if prem > Decimal("0") else "net_premium_paid",
                    payoff=FixedPayoff(
                        payoff_id=f"{self.payoff_id}:net_premium",
                        currency=self.currency,
                        amount=abs(prem),
                        direction=LinearDirection.RECEIVE if prem > Decimal("0") else LinearDirection.PAY,
                    ),
                )
                object.__setattr__(self, "legs", tuple(self.legs) + (prem_leg,))
        super().__post_init__()
