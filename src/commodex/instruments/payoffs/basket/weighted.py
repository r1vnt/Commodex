"""General weighted basket payoff with explicit weight basis (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .arithmetic import ArithmeticBasketPayoff

__all__ = ("WeightedBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class WeightedBasketPayoff(ArithmeticBasketPayoff):
    """Explicitly weighted arithmetic basket ``B = sum(w_i * S_i)``."""
