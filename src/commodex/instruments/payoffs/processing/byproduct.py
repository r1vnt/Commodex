"""Byproduct credit or disposal-cost streams (e.g. sulphur, slag, glycerine, distillers grains) (Section 22.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..primitives.types import _exact_decimal
from .base import ProcessStreamSpec

__all__ = (
    "ByproductSpec",
    "evaluate_byproducts",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ByproductSpec:
    """Secondary byproduct generating either positive credit revenue or net disposal/handling cost."""

    stream: ProcessStreamSpec
    disposal_cost_per_unit: Decimal = Decimal("0")  # Deducted per byproduct unit

    def __post_init__(self) -> None:
        if not isinstance(self.stream, ProcessStreamSpec):
            raise TypeError("stream must be a ProcessStreamSpec")
        dc = _exact_decimal(self.disposal_cost_per_unit, "disposal_cost_per_unit")
        if dc < Decimal("0"):
            raise ValueError("disposal_cost_per_unit must be >= 0")
        object.__setattr__(self, "disposal_cost_per_unit", dc)


def evaluate_byproducts(
    run_quantity: Decimal,
    byproducts: Sequence[ByproductSpec],
    context: Any,
    *,
    yield_multiplier: Decimal = Decimal("1"),
) -> tuple[Decimal | None, tuple[tuple[str, Decimal], ...], tuple[str, ...]]:
    total = Decimal("0")
    breakdown: list[tuple[str, Decimal]] = []
    missing: list[str] = []
    for bp in byproducts:
        px, miss = bp.stream.resolve_price(context)
        if miss or px is None:
            missing.extend(miss)
            continue
        qty = run_quantity * bp.stream.ratio_per_run_unit * yield_multiplier
        net_val = qty * (px - bp.disposal_cost_per_unit)
        breakdown.append((bp.stream.stream_id, net_val))
        total += net_val
    if missing:
        return None, tuple(breakdown), tuple(dict.fromkeys(missing))
    return total, tuple(breakdown), ()
