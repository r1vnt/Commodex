"""Coproduct revenue streams (e.g. NGLs from gas processing, meal/oil, precious metals in smelting) (Section 22.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..primitives.types import _exact_decimal
from .base import ProcessStreamSpec

__all__ = (
    "CoproductSpec",
    "evaluate_coproducts",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CoproductSpec:
    """Joint commercial coproduct stream with optional contractual revenue-allocation share."""

    stream: ProcessStreamSpec
    revenue_share: Decimal = Decimal("1")  # Fraction of coproduct value credited to processor

    def __post_init__(self) -> None:
        if not isinstance(self.stream, ProcessStreamSpec):
            raise TypeError("stream must be a ProcessStreamSpec")
        sh = _exact_decimal(self.revenue_share, "revenue_share")
        if sh < Decimal("0") or sh > Decimal("1"):
            raise ValueError("revenue_share must lie in [0, 1]")
        object.__setattr__(self, "revenue_share", sh)


def evaluate_coproducts(
    run_quantity: Decimal,
    coproducts: Sequence[CoproductSpec],
    context: Any,
    *,
    yield_multiplier: Decimal = Decimal("1"),
) -> tuple[Decimal | None, tuple[tuple[str, Decimal], ...], tuple[str, ...]]:
    total = Decimal("0")
    breakdown: list[tuple[str, Decimal]] = []
    missing: list[str] = []
    for cp in coproducts:
        px, miss = cp.stream.resolve_price(context)
        if miss or px is None:
            missing.extend(miss)
            continue
        val = run_quantity * cp.stream.ratio_per_run_unit * yield_multiplier * px * cp.revenue_share
        breakdown.append((cp.stream.stream_id, val))
        total += val
    if missing:
        return None, tuple(breakdown), tuple(dict.fromkeys(missing))
    return total, tuple(breakdown), ()
