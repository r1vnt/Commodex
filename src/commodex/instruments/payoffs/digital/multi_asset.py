"""Multi-asset digital payoff combining independent observable triggers via AND/OR logic (Section 10.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..linear.base import _extract_mode
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, DigitalPayoutSpec
from .threshold import (
    CompositeThresholdCondition,
    TriggerStatus,
    evaluate_composite_threshold,
)

__all__ = ("MultiAssetDigitalPayoff",)


@dataclass(frozen=True, kw_only=True)
class MultiAssetDigitalPayoff(BaseDigitalPayoff):
    """Multi-trigger digital across independent observables (e.g. price + temperature/rainfall/production)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.CONTINGENT,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    trigger: CompositeThresholdCondition
    payout: DigitalPayoutSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.trigger, CompositeThresholdCondition):
            raise TypeError("trigger must be a CompositeThresholdCondition")
        if not isinstance(self.payout, DigitalPayoutSpec):
            raise TypeError("payout must be a DigitalPayoutSpec")

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.observable_key for c in self.trigger.conditions))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:cond:{idx}",
                dependency_kind="observable",
                target_reference=c.observable_key,
            )
            for idx, c in enumerate(self.trigger.conditions)
        ]
        if self.payout.amount_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:payout",
                    dependency_kind="parameter",
                    target_reference=self.payout.amount_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        ev = evaluate_composite_threshold(self.trigger, context)
        if ev.status is TriggerStatus.TRIGGERED:
            amt, ok = self.payout.resolve(context)
            return self._build_cash_digital_result(
                trigger_status=TriggerStatus.TRIGGERED,
                payout_amount=amt if ok else None,
                mode=mode,
                unresolved=() if ok else (self.payout.amount_reference or "payout_amount",),
                extra_diagnostics=(f"combinator={self.trigger.combinator.value}",),
                context=context,
            )
        return self._build_cash_digital_result(
            trigger_status=ev.status,
            payout_amount=Decimal("0") if ev.status is TriggerStatus.NOT_TRIGGERED else None,
            mode=mode,
            unresolved=ev.unresolved_keys,
            extra_diagnostics=(f"combinator={self.trigger.combinator.value}",),
            context=context,
        )
