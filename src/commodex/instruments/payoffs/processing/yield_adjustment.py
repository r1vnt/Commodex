"""Contractual yield adjustments (seasonal/feedstock/degradation yield scaling) (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "YieldAdjustmentSpec",
    "resolve_effective_yield",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class YieldAdjustmentSpec:
    """Adjusts baseline output yields via static multiplier/offset or observed assay/yield factor."""

    base_multiplier: Decimal = Decimal("1")
    yield_key: str | None = None
    yield_offset: Decimal = Decimal("0")
    min_yield: Decimal = Decimal("0")
    max_yield: Decimal | None = None

    def __post_init__(self) -> None:
        bm = _exact_decimal(self.base_multiplier, "base_multiplier")
        if bm < Decimal("0"):
            raise ValueError("base_multiplier must be >= 0")
        object.__setattr__(self, "base_multiplier", bm)
        if self.yield_key is not None:
            object.__setattr__(self, "yield_key", _text(self.yield_key, "yield_key"))
        object.__setattr__(self, "yield_offset", _exact_decimal(self.yield_offset, "yield_offset"))
        mn = _exact_decimal(self.min_yield, "min_yield")
        if mn < Decimal("0"):
            raise ValueError("min_yield must be >= 0")
        object.__setattr__(self, "min_yield", mn)
        if self.max_yield is not None:
            mx = _exact_decimal(self.max_yield, "max_yield")
            if mx < mn:
                raise ValueError("max_yield cannot be less than min_yield")
            object.__setattr__(self, "max_yield", mx)


def resolve_effective_yield(
    spec: YieldAdjustmentSpec | None,
    context: Any = None,
) -> tuple[Decimal | None, tuple[str, ...]]:
    if spec is None:
        return Decimal("1"), ()
    base, ok = resolve_linear_input(
        context,
        spec.yield_key,
        static_value=None if spec.yield_key is not None else spec.base_multiplier,
        is_parameter=True,
    )
    if not ok or base is None:
        return None, (spec.yield_key or "yield_multiplier",)
    y = base + spec.yield_offset
    if y < spec.min_yield:
        y = spec.min_yield
    if spec.max_yield is not None and y > spec.max_yield:
        y = spec.max_yield
    return y, ()
