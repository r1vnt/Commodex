"""Cash-or-nothing digital payoff ``Pi = C * 1_{condition}`` with fixed or variable payout (Section 10.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import BoundaryTreatment
from ..linear.base import _extract_mode
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseDigitalPayoff, DigitalPayoutSpec
from .threshold import (
    MonitoringStyle,
    ThresholdCondition,
    ThresholdDirection,
    TriggerStatus,
    evaluate_threshold,
)

__all__ = (
    "CashOrNothingPayoff",
    "evaluate_cash_or_nothing",
)


@dataclass(frozen=True, kw_only=True)
class CashOrNothingPayoff(BaseDigitalPayoff):
    """Cash-or-nothing digital payoff ``Pi = C * 1_{S_T > K}`` (configurable threshold & payout)."""

    condition: ThresholdCondition
    payout: DigitalPayoutSpec

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.condition, ThresholdCondition):
            raise TypeError("condition must be a ThresholdCondition")
        if not isinstance(self.payout, DigitalPayoutSpec):
            raise TypeError("payout must be a DigitalPayoutSpec")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:trigger",
                dependency_kind="observable",
                target_reference=self.condition.observable_key,
            )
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
        ev = evaluate_threshold(self.condition, context)
        if ev.status is TriggerStatus.UNCONFIRMED:
            return self._build_cash_digital_result(
                trigger_status=ev.status,
                payout_amount=None,
                mode=mode,
                unresolved=ev.unresolved_keys,
                context=context,
            )
        if ev.status is TriggerStatus.NOT_TRIGGERED:
            return self._build_cash_digital_result(
                trigger_status=ev.status,
                payout_amount=Decimal("0"),
                mode=mode,
                context=context,
            )
        amt, ok_a = self.payout.resolve(context)
        return self._build_cash_digital_result(
            trigger_status=ev.status,
            payout_amount=amt if ok_a else None,
            mode=mode,
            unresolved=() if ok_a else (self.payout.amount_reference or "payout_amount",),
            context=context,
        )


def evaluate_cash_or_nothing(
    *,
    settlement_price: Decimal | int | str,
    strike_price: Decimal | int | str,
    payout_amount: Decimal | int | str,
    currency: str,
    direction: ThresholdDirection = ThresholdDirection.ABOVE,
    boundary: BoundaryTreatment = BoundaryTreatment.STRICT,
    payoff_id: str = "cash_or_nothing",
    **kwargs: Any,
) -> PayoffResult:
    """Convenience helper evaluating ``Pi = C * 1_{S_T op K}``."""
    p = CashOrNothingPayoff(
        payoff_id=payoff_id,
        currency=currency,
        condition=ThresholdCondition(
            observable_key="S",
            level=_exact_decimal(strike_price, "strike_price"),
            direction=direction,
            boundary=boundary,
            monitoring=MonitoringStyle.TERMINAL,
        ),
        payout=DigitalPayoutSpec(amount=_exact_decimal(payout_amount, "payout_amount")),
        **kwargs,
    )
    return p.evaluate({"S": _exact_decimal(settlement_price, "settlement_price")})
