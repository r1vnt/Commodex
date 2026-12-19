"""Return-weighted commodity basket ``B = sum(w_i * (S_i / S_{i,0} - 1))`` or gross ratio (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..linear.base import resolve_linear_input
from .base import (
    BaseBasketPayoff,
    BasketConstituent,
    BasketLevelEvaluation,
    BasketWeightBasis,
)

__all__ = ("ReturnWeightedBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class ReturnWeightedBasketPayoff(BaseBasketPayoff):
    """Normalised return basket ``B = sum(w_i * (S_i / S_{i,0}))`` (gross) or ``sum(w_i * (S_i / S_{i,0} - 1))`` (net)."""

    constituents: tuple[BasketConstituent, ...]
    weight_basis: BasketWeightBasis = BasketWeightBasis.NORMALISED_RETURN
    net_return: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "weight_basis", BasketWeightBasis.NORMALISED_RETURN)
        cs = tuple(self.constituents)
        if not cs:
            raise ValueError("ReturnWeightedBasketPayoff requires at least one constituent")
        for c in cs:
            if c.initial_price is None and c.initial_price_key is None:
                raise ValueError(
                    f"ReturnWeightedBasketPayoff constituent {c.constituent_id!r} requires initial_price or initial_price_key"
                )
        object.__setattr__(self, "constituents", cs)
        super().__post_init__()

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        return self.constituents

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        contribs: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        total = Decimal("0")

        for c in self.constituents:
            price, weight, miss = self._resolve_constituent_price_and_weight(c, context)
            init_p, ok_i = resolve_linear_input(
                context, c.initial_price_key, static_value=c.initial_price, is_parameter=True
            )
            if miss or price is None or weight is None or not ok_i or init_p is None:
                unresolved.extend(miss)
                if not ok_i or init_p is None:
                    unresolved.append(c.initial_price_key or f"{c.constituent_id}:initial_price")
                continue
            if init_p <= Decimal("0"):
                raise ValueError(f"initial_price for {c.constituent_id!r} must be > 0 (got {init_p})")
            perf = (price / init_p - Decimal("1")) if self.net_return else (price / init_p)
            val = weight * perf
            contribs.append((c.constituent_id, val))
            total += val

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

        return BasketLevelEvaluation(
            is_complete=True,
            basket_value=total,
            constituent_contributions=tuple(contribs),
            weight_basis=self.weight_basis,
            currency=self.currency,
        )
