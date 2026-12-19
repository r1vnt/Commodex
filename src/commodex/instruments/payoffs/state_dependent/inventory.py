"""Inventory-dependent commodity payoffs (tiered storage fees, cushion thresholds, inventory-scaled payouts) (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from ..vanilla.base import OptionPositionSide
from .base import BaseStateDependentPayoff, extract_payoff_state

__all__ = (
    "InventoryTierRule",
    "InventoryDependentPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryTierRule:
    """Rate or fixed charge applicable when ``min_inventory <= inventory_level <= max_inventory``."""

    tier_id: str
    min_inventory: Decimal | None = None
    max_inventory: Decimal | None = None
    unit_rate: Decimal = Decimal("0")
    fixed_amount: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        object.__setattr__(self, "tier_id", _text(self.tier_id, "tier_id"))
        lo = _exact_decimal(self.min_inventory, "min_inventory") if self.min_inventory is not None else None
        hi = _exact_decimal(self.max_inventory, "max_inventory") if self.max_inventory is not None else None
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"InventoryTierRule {self.tier_id!r} min_inventory ({lo}) > max_inventory ({hi})")
        object.__setattr__(self, "min_inventory", lo)
        object.__setattr__(self, "max_inventory", hi)
        object.__setattr__(self, "unit_rate", _exact_decimal(self.unit_rate, "unit_rate"))
        object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))

    def matches(self, inventory: Decimal) -> bool:
        if self.min_inventory is not None and inventory < self.min_inventory:
            return False
        if self.max_inventory is not None and inventory > self.max_inventory:
            return False
        return True


@dataclass(frozen=True, kw_only=True)
class InventoryDependentPayoff(BaseStateDependentPayoff):
    """Evaluates contractual charges or payoffs determined by ``PayoffState.inventory_level``."""

    tiers: tuple[InventoryTierRule, ...]
    inventory_unit: str = "MWh"
    price_key: str | None = None
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ts = tuple(self.tiers)
        if not ts:
            raise ValueError("InventoryDependentPayoff requires at least one InventoryTierRule")
        for t in ts:
            if not isinstance(t, InventoryTierRule):
                raise TypeError("All tiers must be InventoryTierRule instances")
        object.__setattr__(self, "tiers", ts)
        object.__setattr__(self, "inventory_unit", _text(self.inventory_unit, "inventory_unit"))
        if self.price_key is not None:
            object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.price_key,) if self.price_key is not None else ()

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        state = extract_payoff_state(context)
        if state is None or state.inventory_level is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=("contractual_state.inventory_level",),
            )

        inv = state.inventory_level
        matched_tier = next((t for t in self.tiers if t.matches(inv)), None)
        if matched_tier is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.INVALID,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                diagnostics=(f"no_matching_tier_for_inventory={format(inv.normalize(), 'f')}",),
            )

        scale_factor = Decimal("1")
        if self.price_key is not None:
            px, ok_p = resolve_linear_input(context, self.price_key)
            if not ok_p or px is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.price_key,),
                    diagnostics=(f"matched_tier={matched_tier.tier_id}",),
                )
            scale_factor = px

        gross = matched_tier.fixed_amount + inv * matched_tier.unit_rate * scale_factor
        signed = apply_rounding(gross * self.position_side.sign, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=inv,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"state_id={state.state_id}",
                f"inventory_level={format(inv.normalize(), 'f')}",
                f"inventory_unit={self.inventory_unit}",
                f"matched_tier={matched_tier.tier_id}",
            ),
        )
