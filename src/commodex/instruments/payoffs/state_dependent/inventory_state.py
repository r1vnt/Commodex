"""Storage inventory state and transition ``I_{t+1} = I_t + eta_in * q_in - q_out / eta_out - L_t`` (Section 31.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..primitives.types import _exact_decimal

__all__ = (
    "InventoryState",
    "apply_inventory_step",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryState:
    """Immutable physical/storage inventory state with explicit working capacity bounds."""

    inventory_level: Decimal
    unit: str
    min_inventory: Decimal = Decimal("0")
    max_inventory: Decimal | None = None
    injection_efficiency: Decimal = Decimal("1")
    withdrawal_efficiency: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        lvl = _exact_decimal(self.inventory_level, "inventory_level")
        mn = _exact_decimal(self.min_inventory, "min_inventory")
        mx = _exact_decimal(self.max_inventory, "max_inventory") if self.max_inventory is not None else None
        ein = _exact_decimal(self.injection_efficiency, "injection_efficiency")
        eout = _exact_decimal(self.withdrawal_efficiency, "withdrawal_efficiency")
        if mx is not None and mn > mx:
            raise ValueError(f"min_inventory ({mn}) > max_inventory ({mx})")
        if lvl < mn or (mx is not None and lvl > mx):
            raise ValueError(f"inventory_level ({lvl}) out of bounds [{mn}, {mx}]")
        if ein <= Decimal("0") or ein > Decimal("1"):
            raise ValueError("injection_efficiency must lie in (0, 1]")
        if eout <= Decimal("0") or eout > Decimal("1"):
            raise ValueError("withdrawal_efficiency must lie in (0, 1]")
        object.__setattr__(self, "inventory_level", lvl)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "min_inventory", mn)
        object.__setattr__(self, "max_inventory", mx)
        object.__setattr__(self, "injection_efficiency", ein)
        object.__setattr__(self, "withdrawal_efficiency", eout)


def apply_inventory_step(
    state: InventoryState,
    *,
    injected: Decimal = Decimal("0"),
    withdrawn: Decimal = Decimal("0"),
    losses: Decimal = Decimal("0"),
) -> InventoryState:
    """Pure storage inventory transition enforcing ``[min_inventory, max_inventory]``."""
    q_in = _exact_decimal(injected, "injected")
    q_out = _exact_decimal(withdrawn, "withdrawn")
    loss = _exact_decimal(losses, "losses")
    if q_in < Decimal("0") or q_out < Decimal("0") or loss < Decimal("0"):
        raise ValueError("injected, withdrawn, and losses must be >= 0")
    next_level = (
        state.inventory_level
        + state.injection_efficiency * q_in
        - (q_out / state.withdrawal_efficiency)
        - loss
    )
    return InventoryState(
        inventory_level=next_level,
        unit=state.unit,
        min_inventory=state.min_inventory,
        max_inventory=state.max_inventory,
        injection_efficiency=state.injection_efficiency,
        withdrawal_efficiency=state.withdrawal_efficiency,
    )
