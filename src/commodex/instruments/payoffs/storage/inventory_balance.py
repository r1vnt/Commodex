"""Inventory balance transition ``I_{t+1} = I_t + eta_in * q_in - q_out / eta_out - L_t`` (Section 21.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..primitives.types import _exact_decimal
from .efficiency import StorageEfficiencySpec
from .fuel_use import FuelUseOutcome, FuelUseSpec, compute_fuel_use
from .inventory import StorageInventoryState
from .losses import StandingLossSpec, compute_standing_loss

__all__ = (
    "InventoryStepResult",
    "step_inventory_balance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryStepResult:
    """Result of applying one storage period's inventory balance equation and checking bounds."""

    inventory_before: Decimal
    inventory_after: Decimal
    injected_gross: Decimal
    injected_net: Decimal  # eta_in * q_in
    withdrawn_gross: Decimal
    withdrawn_inventory_draw: Decimal  # q_out / eta_out
    standing_loss: Decimal
    fuel_outcome: FuelUseOutcome
    is_within_bounds: bool
    under_min_breach: Decimal = Decimal("0")
    over_max_breach: Decimal = Decimal("0")
    violations: tuple[str, ...] = ()
    next_state: StorageInventoryState = StorageInventoryState()


def step_inventory_balance(
    state: StorageInventoryState,
    *,
    q_in: Decimal,
    q_out: Decimal,
    min_inventory: Decimal = Decimal("0"),
    max_inventory: Decimal,
    efficiency: StorageEfficiencySpec | None = None,
    loss_spec: StandingLossSpec | None = None,
    fuel_spec: FuelUseSpec | None = None,
    fuel_price_override: Decimal | None = None,
) -> InventoryStepResult:
    """Apply ``I_{t+1} = I_t + eta_in * q_in - q_out / eta_out - L_t - fuel_inv`` and verify ``I_min <= I_{t+1} <= I_max``."""
    qi = _exact_decimal(q_in, "q_in")
    qo = _exact_decimal(q_out, "q_out")
    if qi < Decimal("0") or qo < Decimal("0"):
        raise ValueError("Injection and withdrawal quantities must be >= 0")

    imin = _exact_decimal(min_inventory, "min_inventory")
    imax = _exact_decimal(max_inventory, "max_inventory")
    if imin < Decimal("0") or imax < imin:
        raise ValueError(f"Invalid inventory bounds [{imin}, {imax}]")

    eff = efficiency if efficiency is not None else StorageEfficiencySpec()
    loss = compute_standing_loss(state.inventory_level, loss_spec)
    fuel_out = compute_fuel_use(qi, qo, fuel_spec, fuel_price_override=fuel_price_override)

    in_net = eff.injection_efficiency * qi
    out_draw = qo / eff.withdrawal_efficiency
    next_inv = state.inventory_level + in_net - out_draw - loss - fuel_out.inventory_deduction

    violations: list[str] = []
    under_breach = Decimal("0")
    over_breach = Decimal("0")
    if next_inv < imin:
        under_breach = imin - next_inv
        violations.append(f"BELOW_MIN_INVENTORY: I_next={next_inv} < {imin}")
    if next_inv > imax:
        over_breach = next_inv - imax
        violations.append(f"ABOVE_MAX_INVENTORY: I_next={next_inv} > {imax}")

    next_state = StorageInventoryState(
        state_id=f"{state.state_id}:step_{state.step_index + 1}",
        as_of=state.as_of,
        step_index=state.step_index + 1,
        inventory_level=next_inv,
        cumulative_injected=state.cumulative_injected + qi,
        cumulative_withdrawn=state.cumulative_withdrawn + qo,
        cumulative_losses=state.cumulative_losses + loss,
        cumulative_fuel_in_kind=state.cumulative_fuel_in_kind + fuel_out.inventory_deduction,
    )
    return InventoryStepResult(
        inventory_before=state.inventory_level,
        inventory_after=next_inv,
        injected_gross=qi,
        injected_net=in_net,
        withdrawn_gross=qo,
        withdrawn_inventory_draw=out_draw,
        standing_loss=loss,
        fuel_outcome=fuel_out,
        is_within_bounds=(len(violations) == 0),
        under_min_breach=under_breach,
        over_max_breach=over_breach,
        violations=tuple(violations),
        next_state=next_state,
    )
