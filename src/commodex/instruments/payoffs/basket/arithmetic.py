"""Arithmetic commodity basket ``B = sum(w_i * S_i)`` (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .base import (
    BaseBasketPayoff,
    BasketConstituent,
    BasketLevelEvaluation,
)

__all__ = ("ArithmeticBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class ArithmeticBasketPayoff(BaseBasketPayoff):
    """Arithmetic weighted basket ``B = sum_i w_i * S_i`` (optionally normalised by ``sum(w_i)``)."""

    constituents: tuple[BasketConstituent, ...]
    normalise_weights: bool = False

    def __post_init__(self) -> None:
        cs = tuple(self.constituents)
        if not cs:
            raise ValueError("ArithmeticBasketPayoff requires at least one BasketConstituent")
        for c in cs:
            if not isinstance(c, BasketConstituent):
                raise TypeError("All constituents must be BasketConstituent instances")
        object.__setattr__(self, "constituents", cs)
        super().__post_init__()

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        return self.constituents

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        contribs: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        total = Decimal("0")
        w_sum = Decimal("0")

        for c in self.constituents:
            price, weight, miss = self._resolve_constituent_price_and_weight(c, context)
            if miss or price is None or weight is None:
                unresolved.extend(miss)
                continue
            val = weight * price
            contribs.append((c.constituent_id, val))
            total += val
            w_sum += weight

        if unresolved:
            return BasketLevelEvaluation(
                is_complete=False,
                basket_value=None,
                constituent_contributions=tuple(contribs),
                weight_basis=self.weight_basis,
                currency=self.currency,
                unresolved=tuple(dict.fromkeys(unresolved)),
                is_partial=(len(contribs) > 0),
            )

        if self.normalise_weights:
            if w_sum == Decimal("0"):
                raise ValueError("Basket weight sum cannot be zero when normalise_weights=True")
            total = total / w_sum

        return BasketLevelEvaluation(
            is_complete=True,
            basket_value=total,
            constituent_contributions=tuple(contribs),
            weight_basis=self.weight_basis,
            currency=self.currency,
        )
