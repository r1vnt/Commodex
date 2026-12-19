"""Metered physical generation/delivery quantity payoff with loss/adjustment factor (Section 19.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..path_dependent.base import extract_numeric_path
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency
from .base import BaseQuantityPayoff, QuantityBasis, QuantityEvaluation

__all__ = ("MeteredQuantityPayoff",)


@dataclass(frozen=True, kw_only=True)
class MeteredQuantityPayoff(BaseQuantityPayoff):
    """Metered physical quantity (scalar meter reading or sum of interval meter readings) with loss factor."""

    metered_quantity_key: str | None = None
    metered_path_key: str | None = None
    expected_intervals: int | None = None
    adjustment_factor: Decimal = Decimal("1")  # e.g. 0.985 for 1.5% transmission/line loss

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.metered_quantity_key is not None:
            object.__setattr__(self, "metered_quantity_key", _text(self.metered_quantity_key, "metered_quantity_key"))
        if self.metered_path_key is not None:
            object.__setattr__(self, "metered_path_key", _text(self.metered_path_key, "metered_path_key"))
        if self.metered_quantity_key is None and self.metered_path_key is None:
            raise ValueError("MeteredQuantityPayoff requires metered_quantity_key or metered_path_key")
        af = _exact_decimal(self.adjustment_factor, "adjustment_factor")
        if af <= Decimal("0"):
            raise ValueError("adjustment_factor must be > 0")
        object.__setattr__(self, "adjustment_factor", af)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        target = self.metered_quantity_key or self.metered_path_key
        assert target is not None
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:meter",
                dependency_kind="metered_observable",
                target_reference=target,
            ),
        )

    def resolve_quantity(self, context: Any) -> QuantityEvaluation:
        if self.metered_path_key is not None:
            pe = extract_numeric_path(context, self.metered_path_key, expected_length=self.expected_intervals)
            if not pe.is_complete:
                return QuantityEvaluation(
                    is_complete=False,
                    is_partial=pe.is_partial,
                    unit=self.quantity_unit,
                    basis=QuantityBasis.METERED,
                    unresolved=(self.metered_path_key,),
                    diagnostics=(f"metered_intervals={len(pe.values)}",),
                )
            raw_total = sum(pe.values, Decimal("0"))
            adj_total = raw_total * self.adjustment_factor
            return QuantityEvaluation(
                is_complete=True,
                quantity=adj_total,
                unit=self.quantity_unit,
                basis=QuantityBasis.METERED,
                diagnostics=(
                    f"metered_intervals={len(pe.values)}",
                    f"raw_metered={format(raw_total.normalize(), 'f')}",
                    f"adjustment_factor={format(self.adjustment_factor.normalize(), 'f')}",
                ),
            )

        assert self.metered_quantity_key is not None
        raw, ok = resolve_linear_input(context, self.metered_quantity_key)
        if not ok or raw is None:
            return QuantityEvaluation(
                is_complete=False,
                unit=self.quantity_unit,
                basis=QuantityBasis.METERED,
                unresolved=(self.metered_quantity_key,),
            )
        return QuantityEvaluation(
            is_complete=True,
            quantity=raw * self.adjustment_factor,
            unit=self.quantity_unit,
            basis=QuantityBasis.METERED,
            diagnostics=(
                f"raw_metered={format(raw.normalize(), 'f')}",
                f"adjustment_factor={format(self.adjustment_factor.normalize(), 'f')}",
            ),
        )
