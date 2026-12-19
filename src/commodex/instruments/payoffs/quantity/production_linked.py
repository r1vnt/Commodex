"""Production-linked quantity payoff (pay-as-produced PPAs, offtake, mining streams) (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("ProductionLinkedQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class ProductionLinkedQuantityPayoff(BaseQuantityPayoff):
    """Offtake / PPA / streaming quantity ``Q = share * (production + deemed_curtailment)`` with optional bounds."""

    production_key: str
    offtake_share: Decimal = Decimal("1")  # Contractual fraction in (0, 1]
    curtailment_key: str | None = None
    include_curtailment_as_deemed: bool = False
    min_quantity: Decimal | None = None
    max_quantity: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "production_key", _text(self.production_key, "production_key"))
        sh = _exact_decimal(self.offtake_share, "offtake_share")
        if sh <= Decimal("0") or sh > Decimal("1"):
            raise ValueError(f"offtake_share must lie in (0, 1] (got {sh})")
        object.__setattr__(self, "offtake_share", sh)
        if self.curtailment_key is not None:
            object.__setattr__(self, "curtailment_key", _text(self.curtailment_key, "curtailment_key"))
        lo = _exact_decimal(self.min_quantity, "min_quantity") if self.min_quantity is not None else None
        hi = _exact_decimal(self.max_quantity, "max_quantity") if self.max_quantity is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("min_quantity cannot exceed max_quantity")
        object.__setattr__(self, "min_quantity", lo)
        object.__setattr__(self, "max_quantity", hi)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:production",
                dependency_kind="production_observable",
                target_reference=self.production_key,
            )
        ]
        if self.curtailment_key is not None and self.include_curtailment_as_deemed:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:curtailment",
                    dependency_kind="curtailment_observable",
                    target_reference=self.curtailment_key,
                )
            )
        return tuple(deps)

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        prod, ok_p = resolve_linear_input(context, self.production_key)
        if not ok_p or prod is None:
            return QuantityEvaluation(
                is_complete=False,
                unit=self.quantity_unit,
                basis=QuantityBasis.PRODUCTION_LINKED,
                unresolved=(self.production_key,),
            )
        if prod < Decimal("0"):
            raise ValueError(f"Observed production cannot be negative (got {prod})")

        curt = Decimal("0")
        if self.include_curtailment_as_deemed and self.curtailment_key is not None:
            c_val, ok_c = resolve_linear_input(context, self.curtailment_key)
            if not ok_c or c_val is None:
                return QuantityEvaluation(
                    is_complete=False,
                    is_partial=True,
                    unit=self.quantity_unit,
                    basis=QuantityBasis.PRODUCTION_LINKED,
                    unresolved=(self.curtailment_key,),
                )
            if c_val < Decimal("0"):
                raise ValueError(f"Curtailment cannot be negative (got {c_val})")
            curt = c_val

        qty = (prod + curt) * self.offtake_share
        if self.min_quantity is not None and qty < self.min_quantity:
            qty = self.min_quantity
        if self.max_quantity is not None and qty > self.max_quantity:
            qty = self.max_quantity

        return QuantityEvaluation(
            is_complete=True,
            quantity=qty,
            unit=self.quantity_unit,
            basis=QuantityBasis.PRODUCTION_LINKED,
            diagnostics=(
                f"production={format(prod.normalize(), 'f')}",
                f"deemed_curtailment={format(curt.normalize(), 'f')}",
                f"offtake_share={format(self.offtake_share.normalize(), 'f')}",
            ),
        )
