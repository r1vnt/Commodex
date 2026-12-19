"""Optional capacity exercise payoff requiring explicit election (Section 22.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import _extract_exercise_decision
from .base import BaseCapacityPayoff, CapacityRateSpec
from .reservation_fee import compute_reservation_fee

__all__ = ("CapacityOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class CapacityOptionPayoff(BaseCapacityPayoff):
    """Right to call/book up to ``max_option_capacity`` against explicit exercise decision and strike tariff."""

    max_option_capacity: Decimal
    strike_rate_spec: CapacityRateSpec
    billing_periods: Decimal = Decimal("1")
    elected_capacity_key: str = "elected_capacity"
    option_premium: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        mc = _exact_decimal(self.max_option_capacity, "max_option_capacity")
        if mc <= Decimal("0"):
            raise ValueError("max_option_capacity must be > 0")
        object.__setattr__(self, "max_option_capacity", mc)
        if not isinstance(self.strike_rate_spec, CapacityRateSpec):
            raise TypeError("strike_rate_spec must be a CapacityRateSpec")
        bp = _exact_decimal(self.billing_periods, "billing_periods")
        if bp < Decimal("0"):
            raise ValueError("billing_periods must be >= 0")
        object.__setattr__(self, "billing_periods", bp)
        object.__setattr__(self, "elected_capacity_key", _text(self.elected_capacity_key, "elected_capacity_key"))
        op = _exact_decimal(self.option_premium, "option_premium")
        if op < Decimal("0"):
            raise ValueError("option_premium must be >= 0")
        object.__setattr__(self, "option_premium", op)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:election",
                dependency_kind="exercise_decision",
                target_reference=self.elected_capacity_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        elected: Decimal | None = None
        dec = _extract_exercise_decision(context)
        if dec is not None:
            elected = Decimal("0") if not dec.exercised else (dec.exercise_quantity if dec.exercise_quantity is not None else self.max_option_capacity)
        else:
            eq, ok_eq = resolve_linear_input(context, self.elected_capacity_key)
            if ok_eq and eq is not None:
                elected = eq

        if elected is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.elected_capacity_key,),
            )
        if elected < Decimal("0") or elected > self.max_option_capacity:
            raise ValueError(f"Elected capacity {elected} outside [0, {self.max_option_capacity}]")

        fee, miss = compute_reservation_fee(elected, self.strike_rate_spec, billing_periods=self.billing_periods, context=context)
        if miss or fee is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )

        total_cash = apply_rounding(
            (fee + self.option_premium) * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=total_cash,
            quantity=elected * self.contract_multiplier,
            currency=self.currency,
            unit=self.capacity_unit,
            diagnostics=(
                f"exercised={elected > Decimal('0')}",
                f"elected_capacity={format(elected.normalize(), 'f')}",
            ),
        )
