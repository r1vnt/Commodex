"""Dynamic-weight basket payoff resolving weights from contractual context (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass

from .arithmetic import ArithmeticBasketPayoff
from .base import BasketWeightBasis

__all__ = ("DynamicWeightBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class DynamicWeightBasketPayoff(ArithmeticBasketPayoff):
    """Basket whose constituent weights are dynamically resolved via ``weight_reference``."""

    weight_basis: BasketWeightBasis = BasketWeightBasis.DIMENSIONLESS_ALLOCATION
    normalise_weights: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        for c in self.constituents:
            if c.weight_reference is None:
                raise ValueError(
                    f"DynamicWeightBasketPayoff constituent {c.constituent_id!r} requires weight_reference"
                )
