"""Equal-weighted commodity basket ``B = (1/n) * sum(S_i)`` (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal

from .arithmetic import ArithmeticBasketPayoff
from .base import BasketConstituent, BasketWeightBasis

__all__ = ("EqualWeightedBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class EqualWeightedBasketPayoff(ArithmeticBasketPayoff):
    """Equal-weighted basket assigning ``w_i = 1 / n`` to every constituent."""

    weight_basis: BasketWeightBasis = BasketWeightBasis.EQUAL
    normalise_weights: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "weight_basis", BasketWeightBasis.EQUAL)
        object.__setattr__(self, "normalise_weights", True)
        cs = tuple(replace(c, weight=Decimal("1"), weight_reference=None) for c in self.constituents)
        object.__setattr__(self, "constituents", cs)
        super().__post_init__()
