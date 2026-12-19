"""Nominated and confirmed flexible physical supply quantity payoff (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("NominatedQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class NominatedQuantityPayoff(BaseQuantityPayoff):
    """Quantity determined by contractual nominations with optional operator confirmation and min/max bounds."""

    nominated_quantity_key: str
    confirmed_quantity_key: str | None = None
    require_confirmation: bool = False
    min_nomination: Decimal | None = None
    max_nomination: Decimal | None = None
    reject_out_of_bounds: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "nominated_quantity_key", _text(self.nominated_quantity_key, "nominated_quantity_key"))
        if self.confirmed_quantity_key is not None:
            object.__setattr__(
                self, "confirmed_quantity_key", _text(self.confirmed_quantity_key, "confirmed_quantity_key")
            )
        if self.require_confirmation and self.confirmed_quantity_key is None:
            raise ValueError("require_confirmation=True requires confirmed_quantity_key")
        lo = _exact_decimal(self.min_nomination, "min_nomination") if self.min_nomination is not None else None
        hi = _exact_decimal(self.max_nomination, "max_nomination") if self.max_nomination is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("min_nomination cannot exceed max_nomination")
        object.__setattr__(self, "min_nomination", lo)
        object.__setattr__(self, "max_nomination", hi)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:nomination",
                dependency_kind="nomination",
                target_reference=self.nominated_quantity_key,
            )
        ]
        if self.confirmed_quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:confirmation",
                    dependency_kind="nomination_confirmation",
                    target_reference=self.confirmed_quantity_key,
                )
            )
        return tuple(deps)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        nom, ok_n = resolve_linear_input(context, self.nominated_quantity_key)
        conf: Decimal | None = None
        ok_c = False
        if self.confirmed_quantity_key is not None:
            conf, ok_c = resolve_linear_input(context, self.confirmed_quantity_key)

        if self.require_confirmation:
            if not ok_c or conf is None:
                return QuantityEvaluation(
                    is_complete=False,
                    is_partial=(ok_n and nom is not None),
                    unit=self.quantity_unit,
                    basis=QuantityBasis.NOMINATED,
                    unresolved=(self.confirmed_quantity_key or "confirmed_quantity",),
                    diagnostics=("confirmation_pending=True",),
                )
            chosen = conf
            src = "confirmed"
        else:
            if ok_c and conf is not None:
                chosen = conf
                src = "confirmed"
            elif ok_n and nom is not None:
                chosen = nom
                src = "nominated"
            else:
                return QuantityEvaluation(
                    is_complete=False,
                    unit=self.quantity_unit,
                    basis=QuantityBasis.NOMINATED,
                    unresolved=(self.nominated_quantity_key,),
                )

        if self.min_nomination is not None and chosen < self.min_nomination:
            if self.reject_out_of_bounds:
                raise ValueError(f"Nomination {chosen} below min_nomination {self.min_nomination}")
            chosen = self.min_nomination
        if self.max_nomination is not None and chosen > self.max_nomination:
            if self.reject_out_of_bounds:
                raise ValueError(f"Nomination {chosen} exceeds max_nomination {self.max_nomination}")
            chosen = self.max_nomination

        return QuantityEvaluation(
            is_complete=True,
            quantity=chosen,
            unit=self.quantity_unit,
            basis=QuantityBasis.NOMINATED,
            diagnostics=(f"nomination_source={src}",),
        )
