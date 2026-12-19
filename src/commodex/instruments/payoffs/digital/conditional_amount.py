"""Conditional-amount digital payoff for weather derivatives, production guarantees, and parametric protection (Section 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import _extract_mode, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff
from .threshold import (
    CompositeThresholdCondition,
    ThresholdCondition,
    TriggerStatus,
    evaluate_composite_threshold,
    evaluate_threshold,
)

__all__ = ("ConditionalAmountPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConditionalAmountPayoff(BaseDigitalPayoff):
    """Parametric conditional payout ``1_A * clamp(base_amount + rate * (metric - baseline), floor, cap)``."""

    trigger: ThresholdCondition | CompositeThresholdCondition
    base_amount: Decimal = Decimal("0")
    variable_metric_key: str | None = None
    variable_baseline: Decimal = Decimal("0")
    variable_rate: Decimal = Decimal("0")
    min_payout: Decimal = Decimal("0")
    max_payout: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.trigger, (ThresholdCondition, CompositeThresholdCondition)):
            raise TypeError("trigger must be a ThresholdCondition or CompositeThresholdCondition")
        object.__setattr__(self, "base_amount", _exact_decimal(self.base_amount, "base_amount"))
        if self.variable_metric_key is not None:
            object.__setattr__(self, "variable_metric_key", _text(self.variable_metric_key, "variable_metric_key"))
        object.__setattr__(self, "variable_baseline", _exact_decimal(self.variable_baseline, "variable_baseline"))
        object.__setattr__(self, "variable_rate", _exact_decimal(self.variable_rate, "variable_rate"))
        mn = _exact_decimal(self.min_payout, "min_payout")
        mx = _exact_decimal(self.max_payout, "max_payout") if self.max_payout is not None else None
        if mx is not None and mx < mn:
            raise ValueError(f"max_payout ({mx}) cannot be less than min_payout ({mn})")
        object.__setattr__(self, "min_payout", mn)
        object.__setattr__(self, "max_payout", mx)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        conds = (
            self.trigger.conditions
            if isinstance(self.trigger, CompositeThresholdCondition)
            else (self.trigger,)
        )
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:trigger:{idx}",
                dependency_kind="observable",
                target_reference=c.observable_key,
            )
            for idx, c in enumerate(conds)
        ]
        if self.variable_metric_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:metric",
                    dependency_kind="observable",
                    target_reference=self.variable_metric_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        ev = (
            evaluate_composite_threshold(self.trigger, context)
            if isinstance(self.trigger, CompositeThresholdCondition)
            else evaluate_threshold(self.trigger, context)
        )
        if ev.status is not TriggerStatus.TRIGGERED:
            return self._build_cash_digital_result(
                trigger_status=ev.status,
                payout_amount=Decimal("0") if ev.status is TriggerStatus.NOT_TRIGGERED else None,
                mode=mode,
                unresolved=ev.unresolved_keys,
                context=context,
            )

        amount = self.base_amount
        if self.variable_metric_key is not None:
            metric, ok_m = resolve_linear_input(context, self.variable_metric_key)
            if not ok_m or metric is None:
                return self._build_cash_digital_result(
                    trigger_status=TriggerStatus.TRIGGERED,
                    payout_amount=None,
                    mode=mode,
                    unresolved=(self.variable_metric_key,),
                    context=context,
                )
            amount = amount + self.variable_rate * (metric - self.variable_baseline)

        if amount < self.min_payout:
            amount = self.min_payout
        if self.max_payout is not None and amount > self.max_payout:
            amount = self.max_payout

        return self._build_cash_digital_result(
            trigger_status=TriggerStatus.TRIGGERED,
            payout_amount=amount,
            mode=mode,
            context=context,
        )
