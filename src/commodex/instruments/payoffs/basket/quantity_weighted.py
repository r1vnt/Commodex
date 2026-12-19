"""Physical quantity-weighted commodity basket ``B = sum(Q_i * S_i)`` (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .arithmetic import ArithmeticBasketPayoff
from .base import BasketWeightBasis

__all__ = ("QuantityWeightedBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class QuantityWeightedBasketPayoff(ArithmeticBasketPayoff):
    """Basket whose constituent weights represent explicit physical quantities ``Q_i``."""

    weight_basis: BasketWeightBasis = BasketWeightBasis.PHYSICAL_QUANTITY
    normalise_weights: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "weight_basis", BasketWeightBasis.PHYSICAL_QUANTITY)
        super().__post_init__()
