"""Fixed storage capacity / reservation fee specification (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "FixedCapacityFeeSpec",
    "compute_fixed_capacity_fee",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixedCapacityFeeSpec:
    """Periodic or lump-sum fixed storage reservation charge."""

    reserved_capacity: Decimal = Decimal("0")
    fee_per_capacity_unit: Decimal = Decimal("0")
    flat_fee_per_period: Decimal = Decimal("0")
    lump_sum_fee: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        for attr in ("reserved_capacity", "fee_per_capacity_unit", "flat_fee_per_period", "lump_sum_fee"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)


def compute_fixed_capacity_fee(
    spec: FixedCapacityFeeSpec | None,
    *,
    period_count: int = 1,
) -> Decimal:
    """Compute total fixed capacity fee across ``period_count`` periods."""
    if spec is None:
        return Decimal("0")
    if isinstance(period_count, bool) or not isinstance(period_count, int) or period_count < 0:
        raise ValueError("period_count must be a non-negative int")
    per_period = spec.reserved_capacity * spec.fee_per_capacity_unit + spec.flat_fee_per_period
    return spec.lump_sum_fee + per_period * Decimal(period_count)
