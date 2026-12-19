"""Geometric commodity basket ``B_G = exp(sum(w_i * ln(S_i)) / sum(w_i))`` over positive prices (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..primitives.types import PrimitiveDomainError
from .base import (
    BaseBasketPayoff,
    BasketConstituent,
    BasketLevelEvaluation,
)

__all__ = ("GeometricBasketPayoff",)


@dataclass(frozen=True, kw_only=True)
class GeometricBasketPayoff(BaseBasketPayoff):
    """Weighted geometric basket requiring strictly positive constituent prices."""

    constituents: tuple[BasketConstituent, ...]

    def __post_init__(self) -> None:
        cs = tuple(self.constituents)
        if not cs:
            raise ValueError("GeometricBasketPayoff requires at least one BasketConstituent")
        object.__setattr__(self, "constituents", cs)
        super().__post_init__()

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        return self.constituents

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        contribs: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        log_sum = Decimal("0")
        w_sum = Decimal("0")

        for c in self.constituents:
            price, weight, miss = self._resolve_constituent_price_and_weight(c, context)
            if miss or price is None or weight is None:
                unresolved.extend(miss)
                continue
            if price <= Decimal("0"):
                raise PrimitiveDomainError(
                    f"GeometricBasketPayoff requires strictly positive prices ({c.constituent_id}={price})"
                )
            if weight < Decimal("0"):
                raise ValueError(f"GeometricBasketPayoff weight must be >= 0 ({c.constituent_id}={weight})")
            term = weight * price.ln()
            contribs.append((c.constituent_id, term))
            log_sum += term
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

        if w_sum <= Decimal("0"):
            raise PrimitiveDomainError("GeometricBasketPayoff total weight must be strictly positive")

        level = (log_sum / w_sum).exp()
        return BasketLevelEvaluation(
            is_complete=True,
            basket_value=level,
            constituent_contributions=tuple(contribs),
            weight_basis=self.weight_basis,
            currency=self.currency,
        )
