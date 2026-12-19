"""Terminal inventory obligations, residual inventory valuation, and shortfall/excess penalties (Section 21.2 & 21.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import resolve_linear_input
from ..primitives.types import _exact_decimal

__all__ = (
    "TerminalInventoryTreatment",
    "TerminalInventorySpec",
    "TerminalInventoryOutcome",
    "evaluate_terminal_inventory",
)


class TerminalInventoryTreatment(StrEnum):
    """Explicit contractual treatment of residual inventory ``I_T`` at storage expiry."""

    PHYSICAL_CARRYOVER = "physical_carryover"  # Residual inventory retained physically (no cash collapse)
    CASH_OUT_AT_PRICE = "cash_out_at_price"  # Residual inventory cash-settled at terminal price
    TARGET_BAND_STRICT = "target_band_strict"  # Must end within [target_min, target_max]
    TARGET_BAND_WITH_PENALTY = "target_band_with_penalty"  # Deviations from target band incur cash penalty


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalInventorySpec:
    """Contractual terminal inventory requirement and optional cash-out / penalty rules."""

    treatment: TerminalInventoryTreatment = TerminalInventoryTreatment.PHYSICAL_CARRYOVER
    target_min: Decimal = Decimal("0")
    target_max: Decimal | None = None
    terminal_price: Decimal | None = None
    terminal_price_key: str | None = None
    shortfall_penalty_rate: Decimal = Decimal("0")
    excess_penalty_rate: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        tr = (
            self.treatment
            if isinstance(self.treatment, TerminalInventoryTreatment)
            else TerminalInventoryTreatment(str(self.treatment))
        )
        object.__setattr__(self, "treatment", tr)
        lo = _exact_decimal(self.target_min, "target_min")
        if lo < Decimal("0"):
            raise ValueError("target_min must be >= 0")
        object.__setattr__(self, "target_min", lo)
        hi = _exact_decimal(self.target_max, "target_max") if self.target_max is not None else None
        if hi is not None and hi < lo:
            raise ValueError(f"target_max ({hi}) cannot be less than target_min ({lo})")
        object.__setattr__(self, "target_max", hi)
        if self.terminal_price is not None:
            object.__setattr__(self, "terminal_price", _exact_decimal(self.terminal_price, "terminal_price"))
        if self.terminal_price_key is not None:
            object.__setattr__(self, "terminal_price_key", _text(self.terminal_price_key, "terminal_price_key"))
        if tr is TerminalInventoryTreatment.CASH_OUT_AT_PRICE and (
            self.terminal_price is None and self.terminal_price_key is None
        ):
            raise ValueError("CASH_OUT_AT_PRICE requires terminal_price or terminal_price_key")
        sp = _exact_decimal(self.shortfall_penalty_rate, "shortfall_penalty_rate")
        ep = _exact_decimal(self.excess_penalty_rate, "excess_penalty_rate")
        if sp < Decimal("0") or ep < Decimal("0"):
            raise ValueError("Terminal penalty rates must be >= 0")
        object.__setattr__(self, "shortfall_penalty_rate", sp)
        object.__setattr__(self, "excess_penalty_rate", ep)


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalInventoryOutcome:
    """Explicit terminal inventory standing, residual cash-out value, and compliance status."""

    is_complete: bool
    is_compliant: bool
    terminal_inventory: Decimal
    shortfall_quantity: Decimal = Decimal("0")
    excess_quantity: Decimal = Decimal("0")
    terminal_cash_value: Decimal = Decimal("0")  # Signed cash impact (+ for cash-out value, - for penalty)
    residual_physical_inventory: Decimal = Decimal("0")  # Non-zero when retained physically
    violations: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


def evaluate_terminal_inventory(
    terminal_inventory: Decimal,
    spec: TerminalInventorySpec | None,
    context: Any = None,
) -> TerminalInventoryOutcome:
    """Evaluate terminal inventory ``I_T`` under ``spec`` without silently discarding residual physical volume."""
    inv = _exact_decimal(terminal_inventory, "terminal_inventory")
    if spec is None or spec.treatment is TerminalInventoryTreatment.PHYSICAL_CARRYOVER:
        return TerminalInventoryOutcome(
            is_complete=True,
            is_compliant=True,
            terminal_inventory=inv,
            residual_physical_inventory=inv,
        )

    shortfall = max(spec.target_min - inv, Decimal("0"))
    excess = max(inv - spec.target_max, Decimal("0")) if spec.target_max is not None else Decimal("0")

    if spec.treatment is TerminalInventoryTreatment.CASH_OUT_AT_PRICE:
        px, ok = resolve_linear_input(
            context, spec.terminal_price_key, static_value=spec.terminal_price, is_parameter=True
        )
        if not ok or px is None:
            return TerminalInventoryOutcome(
                is_complete=False,
                is_compliant=True,
                terminal_inventory=inv,
                unresolved=(spec.terminal_price_key or "terminal_price",),
            )
        cash_val = inv * px - shortfall * spec.shortfall_penalty_rate - excess * spec.excess_penalty_rate
        return TerminalInventoryOutcome(
            is_complete=True,
            is_compliant=(shortfall == Decimal("0") and excess == Decimal("0")),
            terminal_inventory=inv,
            shortfall_quantity=shortfall,
            excess_quantity=excess,
            terminal_cash_value=cash_val,
            residual_physical_inventory=Decimal("0"),
        )

    if spec.treatment is TerminalInventoryTreatment.TARGET_BAND_STRICT:
        violations: list[str] = []
        if shortfall > Decimal("0"):
            violations.append(f"TERMINAL_INVENTORY_SHORTFALL: I_T={inv} < {spec.target_min}")
        if excess > Decimal("0"):
            violations.append(f"TERMINAL_INVENTORY_EXCESS: I_T={inv} > {spec.target_max}")
        return TerminalInventoryOutcome(
            is_complete=True,
            is_compliant=(len(violations) == 0),
            terminal_inventory=inv,
            shortfall_quantity=shortfall,
            excess_quantity=excess,
            residual_physical_inventory=inv,
            violations=tuple(violations),
        )

    # TARGET_BAND_WITH_PENALTY
    pen = shortfall * spec.shortfall_penalty_rate + excess * spec.excess_penalty_rate
    return TerminalInventoryOutcome(
        is_complete=True,
        is_compliant=True,
        terminal_inventory=inv,
        shortfall_quantity=shortfall,
        excess_quantity=excess,
        terminal_cash_value=-pen,
        residual_physical_inventory=inv,
    )
