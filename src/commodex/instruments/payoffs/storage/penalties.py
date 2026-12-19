"""Storage constraint-breach penalties (inventory bounds, rate limits, cycling) (Section 21)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal

__all__ = (
    "StoragePenaltySpec",
    "evaluate_storage_penalties",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StoragePenaltySpec:
    """Optional breach penalties when contractual storage flexibility permits overruns against a fee."""

    under_min_inventory_rate: Decimal = Decimal("0")
    over_max_inventory_rate: Decimal = Decimal("0")
    rate_breach_rate: Decimal = Decimal("0")
    penalty_cap: Decimal | None = None

    def __post_init__(self) -> None:
        for attr in ("under_min_inventory_rate", "over_max_inventory_rate", "rate_breach_rate"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0 (got {v})")
            object.__setattr__(self, attr, v)
        if self.penalty_cap is not None:
            pc = _exact_decimal(self.penalty_cap, "penalty_cap")
            if pc < Decimal("0"):
                raise ValueError("penalty_cap must be >= 0")
            object.__setattr__(self, "penalty_cap", pc)


def evaluate_storage_penalties(
    *,
    under_min_inventory: Decimal = Decimal("0"),
    over_max_inventory: Decimal = Decimal("0"),
    rate_breach: Decimal = Decimal("0"),
    spec: StoragePenaltySpec | None,
) -> Decimal:
    """Compute non-negative storage operational breach penalty magnitude."""
    if spec is None:
        return Decimal("0")
    total = (
        _exact_decimal(under_min_inventory, "under_min_inventory") * spec.under_min_inventory_rate
        + _exact_decimal(over_max_inventory, "over_max_inventory") * spec.over_max_inventory_rate
        + _exact_decimal(rate_breach, "rate_breach") * spec.rate_breach_rate
    )
    if spec.penalty_cap is not None and total > spec.penalty_cap:
        total = spec.penalty_cap
    return total
