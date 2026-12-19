"""Conditional basket rainbow payoff gating a basket payout on a rainbow trigger (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..basket.base import BaseBasketPayoff
from ..digital.threshold import ThresholdCondition, ThresholdDirection, TriggerStatus, evaluate_threshold_value
from ..enums import BoundaryTreatment, EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseRainbowPayoff
from .maximum import compute_rainbow_maximum
from .minimum import compute_rainbow_minimum

__all__ = (
    "RainbowConditionStatistic",
    "ConditionalBasketRainbowPayoff",
)


class RainbowConditionStatistic(StrEnum):
    """Rainbow extremum evaluated against the gating threshold."""

    WORST_OF = "worst_of"
    BEST_OF = "best_of"


@dataclass(frozen=True, kw_only=True)
class ConditionalBasketRainbowPayoff(BaseRainbowPayoff):
    """Evaluates ``basket_payoff`` when a rainbow condition is satisfied, else ``fallback_amount``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    basket_payoff: BaseBasketPayoff
    condition_statistic: RainbowConditionStatistic = RainbowConditionStatistic.WORST_OF
    condition_threshold: Decimal
    condition_direction: ThresholdDirection = ThresholdDirection.ABOVE
    condition_boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    fallback_amount: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.basket_payoff, BaseBasketPayoff):
            raise TypeError("basket_payoff must be a BaseBasketPayoff instance")
        if self.basket_payoff.currency != self.currency:
            raise ValueError(
                f"basket_payoff currency {self.basket_payoff.currency!r} does not match {self.currency!r}"
            )
        cs = (
            self.condition_statistic
            if isinstance(self.condition_statistic, RainbowConditionStatistic)
            else RainbowConditionStatistic(str(self.condition_statistic))
        )
        object.__setattr__(self, "condition_statistic", cs)
        object.__setattr__(self, "condition_threshold", _exact_decimal(self.condition_threshold, "condition_threshold"))
        cd = (
            self.condition_direction
            if isinstance(self.condition_direction, ThresholdDirection)
            else ThresholdDirection(str(self.condition_direction))
        )
        if cd not in (ThresholdDirection.ABOVE, ThresholdDirection.BELOW):
            raise ValueError("condition_direction must be ABOVE or BELOW")
        object.__setattr__(self, "condition_direction", cd)
        cb = (
            self.condition_boundary
            if isinstance(self.condition_boundary, BoundaryTreatment)
            else BoundaryTreatment(str(self.condition_boundary))
        )
        object.__setattr__(self, "condition_boundary", cb)
        object.__setattr__(self, "fallback_amount", _exact_decimal(self.fallback_amount, "fallback_amount"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        base_deps = list(super().get_dependencies())
        base_deps.append(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:basket",
                dependency_kind="payoff",
                target_reference=self.basket_payoff.payoff_id,
            )
        )
        base_deps.extend(self.basket_payoff.get_dependencies())
        return tuple(base_deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp = self.resolve_comparable_values(context)
        if not comp.is_complete:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if comp.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=comp.unresolved,
                diagnostics=(f"trigger_status={TriggerStatus.UNCONFIRMED.value}",),
            )

        if self.condition_statistic is RainbowConditionStatistic.WORST_OF:
            ref_id, stat_val = compute_rainbow_minimum(comp.values)
        else:
            ref_id, stat_val = compute_rainbow_maximum(comp.values)

        cond = ThresholdCondition(
            observable_key=ref_id,
            level=self.condition_threshold,
            direction=self.condition_direction,
            boundary=self.condition_boundary,
        )
        if not evaluate_threshold_value(stat_val, cond):
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=self.fallback_amount * self.position_side.sign,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"trigger_status={TriggerStatus.NOT_TRIGGERED.value}",
                    f"condition_statistic={self.condition_statistic.value}",
                    f"reference_asset={ref_id}",
                    f"statistic_value={format(stat_val.normalize(), 'f')}",
                ),
            )

        basket_res = self.basket_payoff.evaluate(context)
        if basket_res.status is not EvaluationStatus.COMPLETE or basket_res.value is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=basket_res.unresolved_requirements,
                component_results=(basket_res,),
                diagnostics=(
                    f"trigger_status={TriggerStatus.TRIGGERED.value}",
                    f"reference_asset={ref_id}",
                ),
            )

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=basket_res.value,
            quantity=basket_res.quantity,
            currency=self.currency,
            unit=self.currency,
            component_results=(basket_res,),
            diagnostics=(
                f"trigger_status={TriggerStatus.TRIGGERED.value}",
                f"condition_statistic={self.condition_statistic.value}",
                f"reference_asset={ref_id}",
                f"statistic_value={format(stat_val.normalize(), 'f')}",
            ),
        )
